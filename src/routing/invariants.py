"""Authoritative routing invariant guard enforcing non-downgrade and safety rules."""

from src.routing.models import (
    HighRiskDowngradeError,
    MissingProviderCapabilityError,
    PolicyVersionMismatchError,
    ProviderHealth,
    ProviderUnavailableError,
    RiskLevel,
    RoutingDecision,
    RoutingInvariantViolationError,
    TaskCategory,
    UnsafeFallbackError,
    get_risk_level_for_category,
)
from src.routing.policy import RoutingPolicy


class RoutingInvariantGuard:
    """Authoritative guard that enforces all non-downgrade and safety invariants on model routing."""

    def validate_policy_version(self, policy: RoutingPolicy, expected_version: str | None) -> None:
        """Validates that requested/resumed execution matches authoritative policy version."""
        if expected_version is not None and expected_version != policy.version:
            raise PolicyVersionMismatchError(
                f"Routing policy version mismatch: execution requested '{expected_version}' but authoritative policy is '{policy.version}'."
            )

    def validate_provider_availability(
        self,
        provider: str,
        model: str,
        category: TaskCategory,
        risk_level: RiskLevel,
        provider_health: dict[str, ProviderHealth] | None = None,
    ) -> None:
        """Verifies provider health and fails closed if required provider is unavailable."""
        if not provider_health:
            return  # In-memory mock/default assume healthy unless explicitly checked

        health_key = f"{provider}:{model}"
        health = provider_health.get(health_key) or provider_health.get(provider)
        if health and not health.is_available:
            raise ProviderUnavailableError(
                f"Provider '{provider}' (model '{model}') is unavailable for {risk_level.value} category '{category.value}': {health.reason}"
            )

    def validate_decision(
        self,
        decision: RoutingDecision,
        policy: RoutingPolicy,
        provider_health: dict[str, ProviderHealth] | None = None,
    ) -> None:
        """Validates a proposed routing decision against policy rules and hard safety invariants."""
        # 1. Policy version binding check
        if decision.policy_version != policy.version:
            raise PolicyVersionMismatchError(
                f"Decision policy version '{decision.policy_version}' does not match policy '{policy.version}'."
            )

        # 2. Parse category and verify risk tier
        try:
            cat = TaskCategory(decision.category)
        except ValueError:
            cat = TaskCategory.UNKNOWN

        expected_risk = get_risk_level_for_category(cat)
        if decision.risk_level != expected_risk.value:
            raise RoutingInvariantViolationError(
                f"Risk level mismatch for category '{cat.value}': expected '{expected_risk.value}', got '{decision.risk_level}'."
            )

        rule = policy.get_rule(cat)

        # 3. Provider capability check
        if decision.selected_provider not in rule.allowed_providers:
            raise MissingProviderCapabilityError(
                f"Provider '{decision.selected_provider}' is not in allowed providers {rule.allowed_providers} for category '{cat.value}'."
            )

        # 4. HIGH_RISK Non-Downgrade Invariant Check
        if expected_risk == RiskLevel.HIGH_RISK:
            # High-risk tasks cannot use fallback or non-primary runtime
            if decision.is_fallback:
                raise HighRiskDowngradeError(
                    f"HIGH_RISK category '{cat.value}' cannot use fallback routing."
                )
            if decision.selected_provider != rule.primary_provider:
                raise HighRiskDowngradeError(
                    f"HIGH_RISK category '{cat.value}' must route to primary provider '{rule.primary_provider}', not '{decision.selected_provider}'."
                )
            if decision.selected_model != rule.primary_model:
                raise HighRiskDowngradeError(
                    f"HIGH_RISK category '{cat.value}' must route to primary model '{rule.primary_model}', not '{decision.selected_model}'."
                )

        # 5. Fallback validity check for medium / low risk
        if decision.is_fallback:
            if not rule.allow_downgrade:
                raise UnsafeFallbackError(
                    f"Fallback requested for category '{cat.value}' where allow_downgrade=False."
                )
            if rule.fallback_provider is None or decision.selected_provider != rule.fallback_provider:
                raise UnsafeFallbackError(
                    f"Unsafe fallback provider '{decision.selected_provider}' for category '{cat.value}'. Expected '{rule.fallback_provider}'."
                )
            if rule.fallback_model is None or decision.selected_model != rule.fallback_model:
                raise UnsafeFallbackError(
                    f"Unsafe fallback model '{decision.selected_model}' for category '{cat.value}'. Expected '{rule.fallback_model}'."
                )

        # 6. Provider availability check
        self.validate_provider_availability(
            provider=decision.selected_provider,
            model=decision.selected_model,
            category=cat,
            risk_level=expected_risk,
            provider_health=provider_health,
        )
