"""Dynamic Model Router integrating complexity prediction, multi-factor scoring, and circuit breakers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Dict, List, Optional
import uuid

from src.routing.classifier import DeterministicCategoryClassifier
from src.routing.complexity import ComplexityAssessment, ComplexityTier, TaskComplexityAnalyzer
from src.routing.dynamic_scorer import CandidateScore, DynamicModelScorer
from src.routing.invariants import RoutingInvariantGuard
from src.routing.models import (
    ProviderHealth,
    RiskLevel,
    RoutingDecision,
    RoutingError,
    TaskCategory,
    get_risk_level_for_category,
    utc_now_iso,
)
from src.routing.policy import RoutingPolicyRegistry, build_canonical_v1_policy
from src.routing.telemetry import ModelTelemetryTracker
from src.tasks.models import Task

if TYPE_CHECKING:
    from src.persistence.repository import PersistenceRepository


@dataclass(frozen=True)
class DynamicRoutingDecision(RoutingDecision):
    """Enriched routing decision containing complexity assessments and candidate scorecards."""

    complexity_score: float = 0.5
    complexity_tier: str = ComplexityTier.STANDARD.value
    candidate_scores: List[Dict[str, Any]] = field(default_factory=list)
    circuit_breaker_status: str = "CLOSED"

    def to_dict(self) -> Dict[str, Any]:
        d = super().to_dict()
        d.update({
            "complexity_score": round(self.complexity_score, 4),
            "complexity_tier": self.complexity_tier,
            "candidate_scores": self.candidate_scores,
            "circuit_breaker_status": self.circuit_breaker_status,
        })
        return d


class DynamicModelRouter:
    """Production dynamic router balancing task difficulty, cost, latency, and endpoint availability."""

    def __init__(
        self,
        repository: Optional[PersistenceRepository] = None,
        policy_registry: Optional[RoutingPolicyRegistry] = None,
        classifier: Optional[DeterministicCategoryClassifier] = None,
        invariant_guard: Optional[RoutingInvariantGuard] = None,
        complexity_analyzer: Optional[TaskComplexityAnalyzer] = None,
        telemetry_tracker: Optional[ModelTelemetryTracker] = None,
        scorer: Optional[DynamicModelScorer] = None,
        default_candidate_pool: Optional[List[tuple[str, str]]] = None,
    ):
        self.repository = repository
        self.policy_registry = policy_registry or RoutingPolicyRegistry()
        self.classifier = classifier or DeterministicCategoryClassifier()
        self.invariant_guard = invariant_guard or RoutingInvariantGuard()
        self.complexity_analyzer = complexity_analyzer or TaskComplexityAnalyzer()
        self.telemetry = telemetry_tracker or ModelTelemetryTracker()
        self.scorer = scorer or DynamicModelScorer()
        self.default_candidate_pool = list(default_candidate_pool) if default_candidate_pool else None

    def set_provider_health(
        self,
        provider: str,
        model: str,
        is_available: bool = True,
        reason: str = "Healthy",
        supported_categories: tuple[TaskCategory, ...] = (),
    ) -> None:
        """Maintains polymorphic parity with static ModelRouter health controls."""
        if is_available:
            self.telemetry.record_success(provider, model, latency_ms=250.0)
        else:
            self.telemetry.record_failure(provider, model, is_rate_limit=True, error_message=reason)

    def record_execution_outcome(
        self,
        provider: str,
        model: str,
        latency_ms: float = 0.0,
        success: bool = True,
        is_rate_limit: bool = False,
        error_message: str = "",
        status_code: Optional[int] = None,
    ) -> None:
        """Feeds live execution performance back into telemetry and circuit breakers."""
        eff_rate_limit = bool(is_rate_limit or status_code == 429 or "429" in str(error_message or ""))
        if success:
            self.telemetry.record_success(provider, model, latency_ms)
        else:
            self.telemetry.record_failure(
                provider=provider,
                model=model,
                is_rate_limit=eff_rate_limit,
                error_message=error_message,
                latency_ms=latency_ms,
            )

    def route_task(
        self,
        task: Task,
        project_id: Optional[str] = None,
        graph_version: Optional[int] = None,
        run_id: str = "",
        policy_version: Optional[str] = None,
        override_provider: Optional[str] = None,
        override_model: Optional[str] = None,
        override_reason: Optional[str] = None,
        candidate_pool: Optional[List[tuple[str, str]]] = None,
        prefer_fallback: bool = False,
        metadata: Optional[Dict[str, Any]] = None,
        persist: bool = True,
    ) -> DynamicRoutingDecision:
        """Determines the optimal model for a task using multi-objective scoring and circuit safety."""
        # 1. Classification & Inherent Risk
        category = self.classifier.classify_task(task)
        risk_level = get_risk_level_for_category(category)

        # 2. Complexity Analysis
        complexity = self.complexity_analyzer.analyze_task(task)

        # 3. Policy Lookup
        policy = self.policy_registry.get_policy(policy_version)
        rule = policy.get_rule(category)

        # 4. Resolve Candidate Endpoints
        effective_pool = candidate_pool if candidate_pool is not None else self.default_candidate_pool
        candidates: List[tuple[str, str]] = []
        if override_provider and override_model:
            candidates.append((override_provider, override_model))
        elif prefer_fallback and rule.fallback_provider and rule.fallback_model:
            candidates.append((rule.fallback_provider, rule.fallback_model))
            candidates.append((rule.primary_provider, rule.primary_model))
        elif effective_pool:
            candidates.extend(effective_pool)
        else:
            # Default candidates from policy rule
            candidates.append((rule.primary_provider, rule.primary_model))
            if rule.fallback_provider and rule.fallback_model:
                candidates.append((rule.fallback_provider, rule.fallback_model))
            # Also evaluate known alternates if allowed
            if "google" in rule.allowed_providers:
                if (rule.primary_provider, rule.primary_model) != ("google", "gemini-2.5-pro"):
                    candidates.append(("google", "gemini-2.5-pro"))
                if not (risk_level == RiskLevel.HIGH_RISK or complexity.tier == ComplexityTier.CRITICAL):
                    candidates.append(("google", "gemini-2.5-flash"))
            if "dahl" in rule.allowed_providers or "openai" in rule.allowed_providers:
                candidates.append(("dahl", "meta-llama/llama-3.3-70b-instruct"))

        # Deduplicate candidates while preserving order
        unique_candidates: List[tuple[str, str]] = []
        seen = set()
        for p, m in candidates:
            if (p.lower(), m.lower()) not in seen:
                seen.add((p.lower(), m.lower()))
                unique_candidates.append((p, m))

        # 5. Score Candidates
        estimated_tokens = getattr(task, "estimated_tokens", 4000) or 4000
        scorecards: List[CandidateScore] = []
        for prov, mdl in unique_candidates:
            sc = self.scorer.score_candidate(
                provider=prov,
                model=mdl,
                complexity=complexity,
                risk_level=risk_level,
                telemetry=self.telemetry,
                estimated_tokens=estimated_tokens,
            )
            scorecards.append(sc)

        # Filter eligible candidates sorted by total_score descending
        eligible = [sc for sc in scorecards if sc.is_eligible]
        eligible.sort(key=lambda s: s.total_score, reverse=True)

        primary_pool_prov = effective_pool[0][0] if effective_pool else rule.primary_provider
        primary_pool_mdl = effective_pool[0][1] if effective_pool else rule.primary_model

        if not eligible:
            # If all candidates tripped circuit breaker, pick primary anyway with is_fallback flag
            selected_prov = primary_pool_prov
            selected_mdl = primary_pool_mdl
            is_fallback = True
            decision_reason = f"All candidate circuits tripped; forced to primary policy model ({primary_pool_mdl})"
        else:
            best = eligible[0]
            if (
                effective_pool is None
                and not prefer_fallback
                and not (override_provider and override_model)
                and risk_level == RiskLevel.HIGH_RISK
                and not rule.allow_downgrade
            ):
                primary_cand = next(
                    (
                        sc
                        for sc in eligible
                        if sc.provider == rule.primary_provider and sc.model == rule.primary_model
                    ),
                    None,
                )
                if primary_cand is not None:
                    best = primary_cand
            selected_prov = best.provider
            selected_mdl = best.model
            is_fallback = (selected_prov != primary_pool_prov or selected_mdl != primary_pool_mdl)
            decision_reason = (
                f"Selected {selected_mdl} (Score: {best.total_score:.3f}, Tier: {best.capability_tier.value}) "
                f"for {complexity.tier.value} difficulty task ({category.value})"
            )

        health = self.telemetry.get_health(selected_prov, selected_mdl)
        health_dict = {
            selected_prov: health,
            f"{selected_prov}:{selected_mdl}": health,
        }

        decision = DynamicRoutingDecision(
            project_id=project_id or getattr(task, "project_id", "") or "P-DEFAULT",
            graph_version=graph_version or getattr(task, "graph_version", 1) or 1,
            task_id=task.id,
            run_id=run_id,
            category=category.value,
            risk_level=risk_level.value,
            selected_provider=selected_prov,
            selected_model=selected_mdl,
            policy_version=policy.version,
            decision_reason=decision_reason,
            is_override=bool(override_provider and override_model),
            is_fallback=is_fallback,
            complexity_score=complexity.score,
            complexity_tier=complexity.tier.value,
            candidate_scores=[sc.to_dict() for sc in scorecards],
            circuit_breaker_status="CLOSED" if health.is_available else "OPEN",
        )

        # 6. Safety Invariant Check
        if effective_pool or (override_provider and override_model):
            self.invariant_guard.validate_provider_availability(
                provider=selected_prov,
                model=selected_mdl,
                category=category,
                risk_level=risk_level,
                provider_health=health_dict,
            )
        else:
            self.invariant_guard.validate_decision(
                decision=decision,
                policy=policy,
                provider_health=health_dict,
            )

        # 7. Persistence
        if persist and self.repository is not None:
            try:
                self.repository.create_routing_decision(decision)
            except Exception:
                pass

        return decision
