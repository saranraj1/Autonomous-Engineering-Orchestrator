"""Complexity-weighted task cost estimation and pre-flight budget admission control."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from src.economics.budget_guard import RemainingBudgetSnapshot
from src.economics.models import ModelInvocationRecord
from src.economics.pricing import PricingRegistry
from src.routing.classifier import DeterministicCategoryClassifier
from src.routing.complexity import ComplexityAssessment, ComplexityTier, TaskComplexityAnalyzer
from src.routing.models import RiskLevel, get_risk_level_for_category
from src.routing.policy import RoutingPolicyRegistry
from src.tasks.models import Task, TaskPriority


DEFAULT_CHEAP_CANDIDATE_LADDER: tuple[tuple[str, str], ...] = (
    ("gemini", "gemini-3.1-flash-lite-preview"),
    ("gemini", "gemini-flash-lite-latest"),
    ("gemini", "gemini-3-flash-preview"),
    ("google", "gemini-2.5-flash"),
    ("dahl", "zai-org/GLM-5.3-Flash"),
    ("dahl", "deepseek-ai/DeepSeek-V4-Flash-0731"),
    ("ollama", "qwen2.5-coder:7b"),
    ("ollama", "llama3.1:8b"),
    ("agy-cli", "agy-subscription"),
    ("gemini-cli", "gemini-cli-subscription"),
)


class AdmissionVerdict(str, Enum):
    """Pre-flight admission outcome before worktree allocation."""

    ADMIT_PRIMARY = "ADMIT_PRIMARY"
    ADMIT_DOWNGRADED = "ADMIT_DOWNGRADED"
    DEFER_LOW_BUDGET = "DEFER_LOW_BUDGET"
    BLOCKED_HIGH_RISK = "BLOCKED_HIGH_RISK"


class BudgetStrategy(str, Enum):
    """Operator-configurable budget preservation mode."""

    DOWNGRADE_THEN_PIVOT = "downgrade_then_pivot"
    PIVOT_ONLY = "pivot_only"
    STRICT_HALT = "strict_halt"

    @classmethod
    def coerce(cls, value: str | None) -> "BudgetStrategy":
        if not value:
            return cls.DOWNGRADE_THEN_PIVOT
        normalized = str(value).strip().lower()
        for item in cls:
            if item.value == normalized:
                return item
        return cls.DOWNGRADE_THEN_PIVOT


@dataclass(frozen=True)
class TaskCostEstimate:
    """Multi-turn complexity-adjusted USD and token estimate for a task/model pair."""

    task_id: str
    provider: str
    model: str
    complexity_tier: str
    risk_level: str
    allow_downgrade: bool
    turn_multiplier: float
    safety_margin: float
    estimated_input_tokens: int
    estimated_output_tokens: int
    estimated_total_tokens: int
    estimated_cost_usd: float
    historical_sample_count: int = 0
    pricing_schedule_version: str = "v1.0.0"

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "provider": self.provider,
            "model": self.model,
            "complexity_tier": self.complexity_tier,
            "risk_level": self.risk_level,
            "allow_downgrade": self.allow_downgrade,
            "turn_multiplier": self.turn_multiplier,
            "safety_margin": self.safety_margin,
            "estimated_input_tokens": self.estimated_input_tokens,
            "estimated_output_tokens": self.estimated_output_tokens,
            "estimated_total_tokens": self.estimated_total_tokens,
            "estimated_cost_usd": self.estimated_cost_usd,
            "historical_sample_count": self.historical_sample_count,
            "pricing_schedule_version": self.pricing_schedule_version,
        }


@dataclass(frozen=True)
class BudgetAdmissionDecision:
    """Pre-flight decision detailing verdict, chosen model, and budget shortfall if deferred."""

    task_id: str
    verdict: AdmissionVerdict
    strategy: BudgetStrategy
    primary_estimate: TaskCostEstimate
    selected_estimate: TaskCostEstimate | None
    remaining_budget: RemainingBudgetSnapshot
    selected_provider: str | None = None
    selected_model: str | None = None
    downgraded_from_provider: str | None = None
    downgraded_from_model: str | None = None
    shortfall_usd: float = 0.0
    shortfall_tokens: int = 0
    reason: str = ""
    candidates_evaluated: list[dict[str, Any]] = field(default_factory=list)

    @property
    def is_admitted(self) -> bool:
        return self.verdict in (AdmissionVerdict.ADMIT_PRIMARY, AdmissionVerdict.ADMIT_DOWNGRADED)

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "verdict": self.verdict.value,
            "is_admitted": self.is_admitted,
            "strategy": self.strategy.value,
            "selected_provider": self.selected_provider,
            "selected_model": self.selected_model,
            "downgraded_from_provider": self.downgraded_from_provider,
            "downgraded_from_model": self.downgraded_from_model,
            "shortfall_usd": self.shortfall_usd,
            "shortfall_tokens": self.shortfall_tokens,
            "reason": self.reason,
            "primary_estimate": self.primary_estimate.to_dict(),
            "selected_estimate": self.selected_estimate.to_dict() if self.selected_estimate else None,
            "remaining_budget": self.remaining_budget.to_dict(),
            "candidates_evaluated": list(self.candidates_evaluated),
        }


class TaskCostEstimator:
    """Estimates multi-turn task cost and evaluates budget admission & cheap-tier rescue."""

    TURN_MULTIPLIERS: dict[ComplexityTier, float] = {
        ComplexityTier.TRIVIAL: 1.5,
        ComplexityTier.STANDARD: 3.0,
        ComplexityTier.COMPLEX: 5.0,
        ComplexityTier.CRITICAL: 7.0,
    }
    OUTPUT_TOKENS_PER_TURN: dict[ComplexityTier, int] = {
        ComplexityTier.TRIVIAL: 600,
        ComplexityTier.STANDARD: 1400,
        ComplexityTier.COMPLEX: 2400,
        ComplexityTier.CRITICAL: 3200,
    }
    SAFETY_MARGIN: float = 1.15

    def __init__(
        self,
        pricing_registry: PricingRegistry | None = None,
        complexity_analyzer: TaskComplexityAnalyzer | None = None,
        classifier: DeterministicCategoryClassifier | None = None,
        policy_registry: RoutingPolicyRegistry | None = None,
        model_router: Any | None = None,
        cheap_candidates: tuple[tuple[str, str], ...] | list[tuple[str, str]] | None = None,
    ) -> None:
        self.pricing_registry = pricing_registry or PricingRegistry()
        self.complexity_analyzer = complexity_analyzer or TaskComplexityAnalyzer()
        self.classifier = classifier or DeterministicCategoryClassifier()
        self.policy_registry = policy_registry or (
            getattr(model_router, "policy_registry", None) or RoutingPolicyRegistry()
        )
        self.model_router = model_router
        self.cheap_candidates = tuple(cheap_candidates or DEFAULT_CHEAP_CANDIDATE_LADDER)

    def _resolve_risk_and_downgrade_policy(
        self, task: Task, complexity: ComplexityAssessment
    ) -> tuple[str, bool]:
        """Determines risk tier and whether cheaper model rescue is permitted (ARCH-03 safe)."""
        category = self.classifier.classify_task(task)
        risk_level = get_risk_level_for_category(category)
        policy = self.policy_registry.get_policy(None)
        rule = policy.get_rule(category)

        meta = task.metadata or {}
        explicit_allow = meta.get("allow_downgrade")

        # Hard invariant: SECURITY_DECISION, DATABASE_MIGRATION, ARCHITECTURE_DESIGN, CRITICAL priority/complexity
        # or explicit allow_downgrade=False MUST NEVER downgrade to weaker models.
        hard_locked = (
            category.value in ("SECURITY_DECISION", "DATABASE_MIGRATION", "ARCHITECTURE_DESIGN")
            or complexity.tier == ComplexityTier.CRITICAL
            or task.priority == TaskPriority.CRITICAL
            or explicit_allow is False
        )
        if hard_locked:
            return risk_level.value, False

        if explicit_allow is True:
            return risk_level.value, True

        return risk_level.value, bool(rule.allow_downgrade and risk_level != RiskLevel.HIGH_RISK)

    def _resolve_primary_model(self, task: Task) -> tuple[str, str]:
        """Resolves the primary provider/model the task would run on without persistence side effects."""
        if self.model_router is not None:
            try:
                decision = self.model_router.route_task(task, run_id="preflight", persist=False)
                return decision.selected_provider, decision.selected_model
            except TypeError:
                try:
                    decision = self.model_router.route_task(task, run_id="preflight")
                    return decision.selected_provider, decision.selected_model
                except Exception:
                    pass
            except Exception:
                pass

        category = self.classifier.classify_task(task)
        policy = self.policy_registry.get_policy(None)
        rule = policy.get_rule(category)
        return rule.primary_provider, rule.primary_model

    def _resolve_schedule(self, provider: str, model: str):
        try:
            return self.pricing_registry.get_schedule(provider, model)
        except Exception:
            try:
                return self.pricing_registry.get_schedule(provider, "default")
            except Exception:
                try:
                    return self.pricing_registry.get_schedule("antigravity", "primary-sdk")
                except Exception:
                    return None

    def _is_candidate_healthy(self, provider: str, model: str) -> bool:
        """Filters out endpoints marked unavailable or circuit-open on the router."""
        if self.model_router is None:
            return True

        key = f"{provider}:{model}"
        provider_health = getattr(self.model_router, "_provider_health", None)
        if isinstance(provider_health, dict) and key in provider_health:
            if not getattr(provider_health[key], "is_available", True):
                return False

        health_registry = getattr(self.model_router, "_health_registry", None) or getattr(
            self.model_router, "health_registry", None
        )
        if health_registry is not None and hasattr(health_registry, "get_status"):
            try:
                st = health_registry.get_status(provider, model)
                if st is not None and hasattr(st, "is_available") and not st.is_available:
                    return False
            except Exception:
                pass
        return True

    def _historical_baseline(
        self,
        task: Task,
        historical_invocations: list[ModelInvocationRecord] | None,
    ) -> tuple[int | None, int | None, int]:
        """Computes mean input/output tokens from prior committed invocations for calibration."""
        if not historical_invocations:
            return None, None, 0

        same_task = [r for r in historical_invocations if r.task_id == task.id]
        pool = same_task if same_task else historical_invocations
        valid = [r for r in pool if (r.input_tokens + r.output_tokens) > 0]
        if not valid:
            return None, None, 0

        avg_in = int(sum(r.input_tokens for r in valid) / len(valid))
        avg_out = int(sum(r.output_tokens for r in valid) / len(valid))
        return avg_in, avg_out, len(valid)

    def estimate_task(
        self,
        task: Task,
        provider: str | None = None,
        model: str | None = None,
        historical_invocations: list[ModelInvocationRecord] | None = None,
    ) -> TaskCostEstimate:
        """Produces a conservative complexity-weighted cost & token estimate."""
        complexity = self.complexity_analyzer.analyze_task(task)
        risk_level, allow_downgrade = self._resolve_risk_and_downgrade_policy(task, complexity)

        sel_provider, sel_model = (provider, model) if (provider and model) else self._resolve_primary_model(task)

        meta = task.metadata or {}
        text_blob = " ".join(
            [
                task.title or "",
                task.description or "",
                str(meta.get("objective") or ""),
                " ".join(task.acceptance_criteria or []),
                " ".join(task.verification_commands or []),
            ]
        )
        base_prompt_tokens = max(450, len(text_blob) // 4 + 350)
        base_output_tokens = self.OUTPUT_TOKENS_PER_TURN.get(complexity.tier, 1400)
        turn_mult = self.TURN_MULTIPLIERS.get(complexity.tier, 3.0)

        hist_in, hist_out, hist_count = self._historical_baseline(task, historical_invocations)
        if hist_in is not None and hist_out is not None and hist_count > 0:
            # Blend historical actuals conservatively upward without under-predicting complex turns
            est_in_single = max(base_prompt_tokens, min(base_prompt_tokens * 2, hist_in))
            est_out_single = max(base_output_tokens, min(base_output_tokens * 2, hist_out))
        else:
            est_in_single = base_prompt_tokens
            est_out_single = base_output_tokens

        est_input_tokens = int(round(est_in_single * turn_mult * self.SAFETY_MARGIN))
        est_output_tokens = int(round(est_out_single * turn_mult * self.SAFETY_MARGIN))
        est_total_tokens = est_input_tokens + est_output_tokens

        schedule = self._resolve_schedule(sel_provider, sel_model)
        if schedule is not None:
            est_cost = schedule.calculate_cost(est_input_tokens, est_output_tokens)
            sched_ver = schedule.version
        else:
            est_cost = round((est_input_tokens / 1000.0) * 0.003 + (est_output_tokens / 1000.0) * 0.015, 6)
            sched_ver = "fallback"

        return TaskCostEstimate(
            task_id=task.id,
            provider=sel_provider,
            model=sel_model,
            complexity_tier=complexity.tier.value,
            risk_level=risk_level,
            allow_downgrade=allow_downgrade,
            turn_multiplier=turn_mult,
            safety_margin=self.SAFETY_MARGIN,
            estimated_input_tokens=est_input_tokens,
            estimated_output_tokens=est_output_tokens,
            estimated_total_tokens=est_total_tokens,
            estimated_cost_usd=est_cost,
            historical_sample_count=hist_count,
            pricing_schedule_version=sched_ver,
        )

    @staticmethod
    def _fits_budget(estimate: TaskCostEstimate, remaining: RemainingBudgetSnapshot) -> bool:
        usd_fits = estimate.estimated_cost_usd <= remaining.remaining_usd + 1e-9
        tokens_fit = (
            remaining.max_tokens_total <= 0
            or estimate.estimated_total_tokens <= remaining.remaining_tokens
        )
        return usd_fits and tokens_fit

    def _candidate_pool(self) -> list[tuple[str, str]]:
        """Collects ordered cheap candidate tiers from router endpoints (if any) + default ladder."""
        pool: list[tuple[str, str]] = []
        seen: set[tuple[str, str]] = set()

        # Check DynamicModelRouter registered endpoints sorted cheapest-first if available
        if self.model_router is not None and hasattr(self.model_router, "_endpoints"):
            endpoints = list(getattr(self.model_router, "_endpoints", []) or [])
            scored_eps: list[tuple[float, str, str]] = []
            for ep in endpoints:
                prov = getattr(ep, "provider", None)
                mod = getattr(ep, "model", None)
                if not prov or not mod:
                    continue
                sched = self._resolve_schedule(prov, mod)
                unit_cost = (
                    (sched.input_cost_per_1k_tokens + sched.output_cost_per_1k_tokens)
                    if sched is not None
                    else 1.0
                )
                scored_eps.append((unit_cost, prov, mod))
            scored_eps.sort(key=lambda item: (item[0], item[1], item[2]))
            for _, prov, mod in scored_eps:
                pair = (prov, mod)
                if pair not in seen:
                    seen.add(pair)
                    pool.append(pair)

        for pair in self.cheap_candidates:
            if pair not in seen:
                seen.add(pair)
                pool.append(pair)
        return pool

    def evaluate_admission(
        self,
        task: Task,
        remaining: RemainingBudgetSnapshot,
        strategy: BudgetStrategy | str = BudgetStrategy.DOWNGRADE_THEN_PIVOT,
        historical_invocations: list[ModelInvocationRecord] | None = None,
    ) -> BudgetAdmissionDecision:
        """Evaluates Stage 1 (primary) -> Stage 2 (cheaper tier) -> Stage 3 (defer/block)."""
        eff_strategy = strategy if isinstance(strategy, BudgetStrategy) else BudgetStrategy.coerce(strategy)
        primary_est = self.estimate_task(task, historical_invocations=historical_invocations)

        # Stage 1: Check primary tier affordability
        if self._fits_budget(primary_est, remaining):
            return BudgetAdmissionDecision(
                task_id=task.id,
                verdict=AdmissionVerdict.ADMIT_PRIMARY,
                strategy=eff_strategy,
                primary_estimate=primary_est,
                selected_estimate=primary_est,
                remaining_budget=remaining,
                selected_provider=primary_est.provider,
                selected_model=primary_est.model,
                reason=(
                    f"Primary tier {primary_est.provider}/{primary_est.model} fits remaining budget "
                    f"(${primary_est.estimated_cost_usd:.4f} <= ${remaining.remaining_usd:.4f}, "
                    f"{primary_est.estimated_total_tokens} <= {remaining.remaining_tokens} tokens)."
                ),
            )

        shortfall_usd = round(max(0.0, primary_est.estimated_cost_usd - remaining.remaining_usd), 6)
        shortfall_tokens = (
            max(0, primary_est.estimated_total_tokens - remaining.remaining_tokens)
            if remaining.max_tokens_total > 0
            else 0
        )

        # Stage 2: Q1-A cheap/local tier rescue if strategy & risk policy permit
        candidates_log: list[dict[str, Any]] = []
        if eff_strategy == BudgetStrategy.DOWNGRADE_THEN_PIVOT:
            if not primary_est.allow_downgrade:
                return BudgetAdmissionDecision(
                    task_id=task.id,
                    verdict=AdmissionVerdict.BLOCKED_HIGH_RISK,
                    strategy=eff_strategy,
                    primary_estimate=primary_est,
                    selected_estimate=None,
                    remaining_budget=remaining,
                    shortfall_usd=shortfall_usd,
                    shortfall_tokens=shortfall_tokens,
                    reason=(
                        f"Primary estimate (${primary_est.estimated_cost_usd:.4f} / "
                        f"{primary_est.estimated_total_tokens} tokens) exceeds remaining budget "
                        f"(${remaining.remaining_usd:.4f} / {remaining.remaining_tokens} tokens) and "
                        f"risk policy ({primary_est.risk_level}/{primary_est.complexity_tier}) forbids downgrade."
                    ),
                )

            best_zero_cost: TaskCostEstimate | None = None
            for prov, mod in self._candidate_pool():
                if (prov, mod) == (primary_est.provider, primary_est.model):
                    continue
                if not self._is_candidate_healthy(prov, mod):
                    candidates_log.append(
                        {"provider": prov, "model": mod, "status": "unhealthy_skipped"}
                    )
                    continue
                cand_est = self.estimate_task(
                    task,
                    provider=prov,
                    model=mod,
                    historical_invocations=historical_invocations,
                )
                fits = self._fits_budget(cand_est, remaining)
                candidates_log.append(
                    {
                        "provider": prov,
                        "model": mod,
                        "estimated_cost_usd": cand_est.estimated_cost_usd,
                        "estimated_total_tokens": cand_est.estimated_total_tokens,
                        "fits": fits,
                    }
                )
                # Only select strictly cheaper (or 0-USD when USD-bound) affordable candidate
                if fits and cand_est.estimated_cost_usd <= primary_est.estimated_cost_usd:
                    return BudgetAdmissionDecision(
                        task_id=task.id,
                        verdict=AdmissionVerdict.ADMIT_DOWNGRADED,
                        strategy=eff_strategy,
                        primary_estimate=primary_est,
                        selected_estimate=cand_est,
                        remaining_budget=remaining,
                        selected_provider=cand_est.provider,
                        selected_model=cand_est.model,
                        downgraded_from_provider=primary_est.provider,
                        downgraded_from_model=primary_est.model,
                        reason=(
                            f"Downgraded from {primary_est.provider}/{primary_est.model} "
                            f"(${primary_est.estimated_cost_usd:.4f}) to {cand_est.provider}/{cand_est.model} "
                            f"(${cand_est.estimated_cost_usd:.4f}) within remaining budget "
                            f"(${remaining.remaining_usd:.4f})."
                        ),
                        candidates_evaluated=candidates_log,
                    )
                if cand_est.estimated_cost_usd == 0.0 and best_zero_cost is None:
                    best_zero_cost = cand_est

        # Stage 3: Safe deferral without allocating any worktree
        return BudgetAdmissionDecision(
            task_id=task.id,
            verdict=AdmissionVerdict.DEFER_LOW_BUDGET,
            strategy=eff_strategy,
            primary_estimate=primary_est,
            selected_estimate=None,
            remaining_budget=remaining,
            shortfall_usd=shortfall_usd,
            shortfall_tokens=shortfall_tokens,
            reason=(
                f"Deferred {task.id}: estimated cost ${primary_est.estimated_cost_usd:.4f} / "
                f"{primary_est.estimated_total_tokens} tokens exceeds remaining "
                f"${remaining.remaining_usd:.4f} / {remaining.remaining_tokens} tokens."
            ),
            candidates_evaluated=candidates_log,
        )
