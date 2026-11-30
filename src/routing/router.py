"""Authoritative ModelRouter coordinating classification, policy lookup, and guard verification."""

from typing import TYPE_CHECKING, Any
from src.routing.classifier import DeterministicCategoryClassifier
from src.routing.invariants import RoutingInvariantGuard
from src.routing.models import (
    ProviderHealth,
    RiskLevel,
    RoutingDecision,
    TaskCategory,
    get_risk_level_for_category,
)
from src.routing.policy import RoutingPolicyRegistry
from src.tasks.models import Task

if TYPE_CHECKING:
    from src.persistence.repository import PersistenceRepository


class ModelRouter:
    """Authoritative routing authority ensuring deterministic category-based model selection."""

    def __init__(
        self,
        repository: "PersistenceRepository | None" = None,
        policy_registry: RoutingPolicyRegistry | None = None,
        classifier: DeterministicCategoryClassifier | None = None,
        invariant_guard: RoutingInvariantGuard | None = None,
    ) -> None:
        self.repository = repository
        self.policy_registry = policy_registry or RoutingPolicyRegistry()
        self.classifier = classifier or DeterministicCategoryClassifier()
        self.invariant_guard = invariant_guard or RoutingInvariantGuard()
        self._provider_health: dict[str, ProviderHealth] = {}

    def set_provider_health(
        self,
        provider: str,
        model: str,
        is_available: bool = True,
        reason: str = "Healthy",
        supported_categories: tuple[TaskCategory, ...] = (),
    ) -> None:
        """Sets the health/availability status of a provider model."""
        key = f"{provider}:{model}"
        self._provider_health[key] = ProviderHealth(
            provider=provider,
            model=model,
            is_available=is_available,
            reason=reason,
            supported_categories=supported_categories,
        )
        self._provider_health[provider] = self._provider_health[key]

    def route_task(
        self,
        task: Task,
        project_id: str | None = None,
        graph_version: int | None = None,
        run_id: str = "",
        policy_version: str | None = None,
        prefer_fallback: bool = False,
        metadata: dict[str, Any] | None = None,
        persist: bool = True,
    ) -> RoutingDecision:
        """Routes a task-scoped model invocation deterministically."""
        eff_project_id = project_id or task.project_id or "default"
        eff_graph_version = graph_version if graph_version is not None else getattr(task, "graph_version", 1)

        # 1. Retrieve policy and validate version binding
        policy = self.policy_registry.get_policy(policy_version)
        self.invariant_guard.validate_policy_version(policy, policy_version)

        # 2. Deterministic category classification
        category = self.classifier.classify_task(task)
        risk_level = get_risk_level_for_category(category)
        rule = policy.get_rule(category)

        # 3. Determine provider and model selection
        selected_provider = rule.primary_provider
        selected_model = rule.primary_model
        is_fallback = False
        reason = f"Routed {category.value} ({risk_level.value}) to primary provider {selected_provider} under policy {policy.version}"

        # Check if fallback is preferred or primary is unhealthy (for downgradable categories)
        primary_key = f"{rule.primary_provider}:{rule.primary_model}"
        primary_unhealthy = (
            primary_key in self._provider_health and not self._provider_health[primary_key].is_available
        )

        if (prefer_fallback or primary_unhealthy) and rule.allow_downgrade and rule.fallback_provider and rule.fallback_model:
            selected_provider = rule.fallback_provider
            selected_model = rule.fallback_model
            is_fallback = True
            reason = f"Fallback routed {category.value} ({risk_level.value}) to auxiliary provider {selected_provider} under policy {policy.version}"

        # 4. Construct proposed decision
        decision = RoutingDecision(
            project_id=eff_project_id,
            graph_version=eff_graph_version,
            task_id=task.id,
            run_id=run_id,
            category=category.value,
            risk_level=risk_level.value,
            selected_provider=selected_provider,
            selected_model=selected_model,
            policy_version=policy.version,
            decision_reason=reason,
            is_override=False,
            is_fallback=is_fallback,
            metadata=metadata,
        )

        # 5. Authoritative validation via RoutingInvariantGuard (Cannot be bypassed)
        self.invariant_guard.validate_decision(decision, policy, self._provider_health)

        # 6. Persist to audit ledger if repository is present and persist=True
        if self.repository is not None and persist:
            self.repository.create_routing_decision(decision)

        return decision

    def route_system_invocation(
        self,
        category: TaskCategory | str,
        project_id: str,
        graph_version: int,
        run_id: str,
        policy_version: str | None = None,
        task_id: str | None = None,
        prefer_fallback: bool = False,
        explicit_purpose: str | None = None,
        metadata: dict[str, Any] | None = None,
        persist: bool = True,
    ) -> RoutingDecision:
        """Routes a run-level or system-purpose model invocation."""
        # 1. Retrieve policy and validate version binding
        policy = self.policy_registry.get_policy(policy_version)
        self.invariant_guard.validate_policy_version(policy, policy_version)

        # 2. Resolve category
        if isinstance(category, str):
            try:
                cat_enum = TaskCategory(category)
            except ValueError:
                cat_enum = self.classifier.classify_task(None, explicit_purpose=category)
        else:
            cat_enum = category

        risk_level = get_risk_level_for_category(cat_enum)
        rule = policy.get_rule(cat_enum)

        # 3. Determine provider selection
        selected_provider = rule.primary_provider
        selected_model = rule.primary_model
        is_fallback = False
        reason = f"Routed system invocation {cat_enum.value} ({risk_level.value}) to primary provider {selected_provider} under policy {policy.version}"

        primary_key = f"{rule.primary_provider}:{rule.primary_model}"
        primary_unhealthy = (
            primary_key in self._provider_health and not self._provider_health[primary_key].is_available
        )

        if (prefer_fallback or primary_unhealthy) and rule.allow_downgrade and rule.fallback_provider and rule.fallback_model:
            selected_provider = rule.fallback_provider
            selected_model = rule.fallback_model
            is_fallback = True
            reason = f"Fallback routed system invocation {cat_enum.value} ({risk_level.value}) to auxiliary provider {selected_provider} under policy {policy.version}"

        # 4. Construct proposed decision
        decision = RoutingDecision(
            project_id=project_id,
            graph_version=graph_version,
            task_id=task_id,
            run_id=run_id,
            category=cat_enum.value,
            risk_level=risk_level.value,
            selected_provider=selected_provider,
            selected_model=selected_model,
            policy_version=policy.version,
            decision_reason=reason,
            is_override=False,
            is_fallback=is_fallback,
            metadata=metadata,
        )

        # 5. Authoritative validation
        self.invariant_guard.validate_decision(decision, policy, self._provider_health)

        # 6. Persist to audit ledger if persist=True
        if self.repository is not None and persist:
            self.repository.create_routing_decision(decision)

        return decision
