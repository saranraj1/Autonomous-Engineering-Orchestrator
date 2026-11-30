"""Model invocation accounting and telemetry tracker for multi-agent evaluation."""

from __future__ import annotations
import time
import uuid
from typing import Any
from src.benchmarking.multi_agent.models import (
    AgentRole,
    Condition,
    ModelInvocationRecord,
    compute_sha256,
    utc_now_iso,
)

# Standard pricing model for estimation ($3.00/M prompt, $15.00/M completion)
PROMPT_COST_PER_MILLION = 3.00
COMPLETION_COST_PER_MILLION = 15.00


class ModelInvocationTracker:
    """Tracks and accounts for all model reasoning invocations across evaluated conditions."""

    def __init__(self, task_id: str, condition: Condition) -> None:
        self.task_id = task_id
        self.condition = condition
        self._invocations: list[ModelInvocationRecord] = []

    @property
    def invocations(self) -> list[ModelInvocationRecord]:
        """Returns a copy of all recorded invocation records."""
        return list(self._invocations)

    @property
    def total_input_tokens(self) -> int:
        return sum(inv.input_tokens for inv in self._invocations)

    @property
    def total_output_tokens(self) -> int:
        return sum(inv.output_tokens for inv in self._invocations)

    @property
    def total_cost(self) -> float:
        return sum(inv.cost for inv in self._invocations)

    @property
    def total_latency_ms(self) -> float:
        return sum(inv.latency_ms for inv in self._invocations)

    @property
    def invocation_count(self) -> int:
        return len(self._invocations)

    def estimate_cost(self, input_tokens: int, output_tokens: int) -> float:
        """Calculates derived cost from estimated token usage."""
        input_cost = (input_tokens / 1_000_000.0) * PROMPT_COST_PER_MILLION
        output_cost = (output_tokens / 1_000_000.0) * COMPLETION_COST_PER_MILLION
        return round(input_cost + output_cost, 6)

    def record_invocation(
        self,
        role: AgentRole,
        provider: str,
        model: str,
        input_text: str,
        output_text: str,
        start_time: str,
        end_time: str,
        latency_ms: float,
        input_tokens: int,
        output_tokens: int,
        parent_invocation_id: str | None = None,
        success: bool = True,
        token_provenance: str = "ESTIMATED",
        cost_provenance: str = "DERIVED_FROM_ESTIMATED_USAGE",
    ) -> ModelInvocationRecord:
        """Records an individual model reasoning invocation into the audit ledger."""
        content_hash = compute_sha256(f"{input_text}|{output_text}")
        cost = self.estimate_cost(input_tokens, output_tokens)

        record = ModelInvocationRecord(
            invocation_id=f"inv-{uuid.uuid4().hex[:8]}",
            parent_invocation_id=parent_invocation_id,
            task_id=self.task_id,
            condition=self.condition,
            role=role,
            provider=provider,
            model=model,
            start_time=start_time,
            end_time=end_time,
            latency_ms=latency_ms,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            token_provenance=token_provenance,
            cost=cost,
            cost_provenance=cost_provenance,
            content_hash=content_hash,
            success=success,
        )

        self._invocations.append(record)
        return record
