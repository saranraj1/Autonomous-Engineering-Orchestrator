"""Usage meter responsible for token counting, cost derivation, and metric provenance classification."""

import math
from src.economics.models import (
    ModelInvocationRecord,
    TokenUsage,
    MetricOrigin,
    PricingSchedule,
    utc_now_iso,
)
from src.economics.pricing import PricingRegistry


class UsageMeter:
    """Measures token usage, applies versioned pricing schedules, and constructs immutable invocation records."""

    def __init__(self, pricing_registry: PricingRegistry | None = None) -> None:
        self.pricing_registry = pricing_registry or PricingRegistry()

    def estimate_prompt_tokens(self, prompt_text: str) -> int:
        """Deterministic heuristic estimation of prompt token count (approx 4 chars per token)."""
        if not prompt_text:
            return 0
        # Heuristic: 1 token per 4 characters, minimum 1 token for non-empty text
        return max(1, math.ceil(len(prompt_text) / 4.0))

    def calculate_worst_case_reservation(
        self,
        provider: str,
        model: str,
        prompt_text: str,
        max_output_tokens: int = 4096,
        pricing_version: str | None = None,
    ) -> tuple[float, str]:
        """Calculates bounded worst-case reservation cost based on prompt length and output token limit."""
        schedule = self.pricing_registry.get_schedule(provider, model, pricing_version)
        prompt_tokens = self.estimate_prompt_tokens(prompt_text)
        worst_case_cost = schedule.calculate_worst_case_cost(prompt_tokens, max_output_tokens)
        return worst_case_cost, schedule.version

    def derive_invocation_cost(
        self,
        provider: str,
        model: str,
        usage: TokenUsage,
        pricing_version: str | None = None,
    ) -> tuple[float, float | None, str]:
        """Derives estimated and actual cost (if provider-reported) from token usage and schedule."""
        schedule = self.pricing_registry.get_schedule(provider, model, pricing_version)

        cost = schedule.calculate_cost(usage.input_tokens, usage.output_tokens)

        if usage.origin == MetricOrigin.PROVIDER_REPORTED:
            actual_cost = cost
            estimated_cost = cost
        else:
            actual_cost = None
            estimated_cost = cost

        return estimated_cost, actual_cost, schedule.version

    def create_invocation_record(
        self,
        project_id: str,
        graph_version: int,
        run_id: str,
        provider: str,
        model: str,
        category: str,
        usage: TokenUsage,
        latency_ms: float,
        task_id: str | None = None,
        routing_policy_version: str = "v1.0.0",
        reservation_id: str | None = None,
        metadata: dict | None = None,
        pricing_version: str | None = None,
    ) -> ModelInvocationRecord:
        """Constructs an immutable ModelInvocationRecord with explicit provenance and pricing schedule version."""
        estimated_cost, actual_cost, schedule_ver = self.derive_invocation_cost(
            provider=provider,
            model=model,
            usage=usage,
            pricing_version=pricing_version,
        )

        return ModelInvocationRecord(
            project_id=project_id,
            graph_version=graph_version,
            task_id=task_id,
            run_id=run_id,
            provider=provider,
            model=model,
            category=category,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            estimated_cost_usd=estimated_cost,
            actual_cost_usd=actual_cost,
            latency_ms=latency_ms,
            metric_origin=usage.origin,
            pricing_schedule_version=schedule_ver,
            routing_policy_version=routing_policy_version,
            reservation_id=reservation_id,
            created_at=utc_now_iso(),
            metadata=metadata,
        )
