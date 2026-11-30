"""Execution budget domain models with explicit metric origin classification."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import uuid


def utc_now_iso() -> str:
    """Returns current UTC timestamp in ISO 8601 format."""
    return datetime.now(timezone.utc).isoformat()


class MetricOrigin(str, Enum):
    """Classification of how a metric value was derived."""

    DIRECTLY_MEASURED = "DIRECTLY_MEASURED"  # Directly measured by orchestrator timers / counters
    PROVIDER_REPORTED = "PROVIDER_REPORTED"  # Telemetry returned by provider (e.g. usage_metadata token counts)
    ESTIMATED = "ESTIMATED"                  # Calculated approximation (not guaranteed exact)


@dataclass
class BudgetMetric:
    """An individual recorded usage or consumption metric with origin provenance."""

    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    name: str = ""
    value: float = 0.0
    unit: str = "count"
    origin: MetricOrigin = MetricOrigin.DIRECTLY_MEASURED
    recorded_at: str = field(default_factory=utc_now_iso)
    details: dict | None = None


@dataclass
class ExecutionBudget:
    """Authoritative internal execution resource constraints for tasks and runs."""

    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    project_id: str = ""
    run_id: str | None = None
    task_id: str | None = None

    # Hard limits
    max_wall_clock_seconds: float = 1800.0
    max_attempts: int = 3
    max_retries: int = 2
    max_parallel_tasks: int = 1
    max_model_spend_usd: float = 100.0
    max_tokens_total: int = 10000000

    # Consumed resources (directly measured by orchestrator)
    wall_clock_consumed_seconds: float = 0.0
    attempts_consumed: int = 0
    retries_consumed: int = 0

    # Optional/auxiliary telemetry metrics
    metrics: list[BudgetMetric] = field(default_factory=list)

    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)

    def record_metric(
        self,
        name: str,
        value: float,
        unit: str = "count",
        origin: MetricOrigin = MetricOrigin.DIRECTLY_MEASURED,
        details: dict | None = None,
    ) -> BudgetMetric:
        """Records an auxiliary metric entry with explicit provenance."""
        m = BudgetMetric(
            name=name,
            value=value,
            unit=unit,
            origin=origin,
            recorded_at=utc_now_iso(),
            details=details,
        )
        self.metrics.append(m)
        self.updated_at = utc_now_iso()
        return m

    def is_wall_clock_exceeded(self, current_elapsed_seconds: float) -> bool:
        """Checks if elapsed execution time exceeds wall clock budget."""
        return (self.wall_clock_consumed_seconds + current_elapsed_seconds) >= self.max_wall_clock_seconds

    def is_attempts_exceeded(self) -> bool:
        """Checks if task execution attempts have exceeded budget."""
        return self.attempts_consumed >= self.max_attempts

    def is_retries_exceeded(self) -> bool:
        """Checks if retry limit has been exhausted."""
        return self.retries_consumed >= self.max_retries
