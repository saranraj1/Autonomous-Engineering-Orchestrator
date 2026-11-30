"""Economics and cost-metering domain models with explicit metric provenance and composite identity."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import uuid


def utc_now_iso() -> str:
    """Returns current UTC timestamp in ISO 8601 format."""
    return datetime.now(timezone.utc).isoformat()


class MetricOrigin(str, Enum):
    """Classification of how a metric or telemetry value was derived."""

    DIRECTLY_MEASURED = "DIRECTLY_MEASURED"  # Directly measured by orchestrator timers/counters
    PROVIDER_REPORTED = "PROVIDER_REPORTED"  # Telemetry returned by provider (e.g. usage_metadata token counts)
    ESTIMATED = "ESTIMATED"                  # Calculated approximation (not guaranteed exact)


class BudgetReservationStatus(str, Enum):
    """Lifecycle state of a preflight budget reservation."""

    PENDING = "PENDING"                                 # Active reservation prior to or during model invocation
    COMMITTED = "COMMITTED"                             # Confirmed invocation completed and reconciled
    RELEASED = "RELEASED"                               # Confirmed non-dispatch or cancelled reservation
    RECONCILIATION_REQUIRED = "RECONCILIATION_REQUIRED" # Non-terminal holding state for ambiguous crash outcomes


class UnboundedPricingError(Exception):
    """Raised when a model pricing schedule is missing, ambiguous, or unbounded."""


class InsufficientBudgetError(Exception):
    """Raised when an invocation's bounded worst-case cost exceeds remaining authorized budget."""


class InvalidReservationStateError(Exception):
    """Raised when an illegal transition is attempted on a budget reservation."""


class ImmutableEvidenceViolationError(Exception):
    """Raised when a forbidden mutation or deletion of raw evidence is attempted."""


class UnauthorizedBudgetMutationError(Exception):
    """Raised when an unauthorized budget limit mutation is attempted."""


class TasklessInvocationPurposeError(Exception):
    """Raised when a taskless invocation (task_id=NULL) lacks an explicit system-level purpose."""


@dataclass(frozen=True)
class TokenUsage:
    """Detailed token metrics with explicit origin provenance."""

    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    total_tokens: int = 0
    origin: MetricOrigin = MetricOrigin.ESTIMATED

    def __post_init__(self) -> None:
        if self.total_tokens == 0 and (self.input_tokens > 0 or self.output_tokens > 0):
            # If total_tokens was not explicitly set, calculate it
            object.__setattr__(self, "total_tokens", self.input_tokens + self.output_tokens)


@dataclass(frozen=True)
class PricingSchedule:
    """Immutable, versioned pricing specification for a provider/model tier."""

    version: str
    provider: str
    model: str
    input_cost_per_1k_tokens: float
    output_cost_per_1k_tokens: float
    base_request_cost: float = 0.0
    effective_from: str = field(default_factory=utc_now_iso)
    is_active: bool = True

    def calculate_cost(self, input_tokens: int, output_tokens: int) -> float:
        """Calculates deterministic cost for known token counts."""
        input_cost = (input_tokens / 1000.0) * self.input_cost_per_1k_tokens
        output_cost = (output_tokens / 1000.0) * self.output_cost_per_1k_tokens
        return round(self.base_request_cost + input_cost + output_cost, 6)

    def calculate_worst_case_cost(self, prompt_tokens: int, max_output_tokens: int) -> float:
        """Calculates bounded worst-case reservation cost."""
        return self.calculate_cost(prompt_tokens, max_output_tokens)


@dataclass
class ReservationTicket:
    """Authoritative preflight ticket establishing a reserved spend envelope."""

    id: str = field(default_factory=lambda: f"RES-{uuid.uuid4().hex[:12]}")
    project_id: str = ""
    graph_version: int = 1
    task_id: str | None = None
    run_id: str = ""
    provider: str = ""
    model: str = ""
    reserved_cost_usd: float = 0.0
    pricing_schedule_version: str = ""
    status: BudgetReservationStatus = BudgetReservationStatus.PENDING
    invocation_id: str | None = None
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "project_id": self.project_id,
            "graph_version": self.graph_version,
            "task_id": self.task_id,
            "run_id": self.run_id,
            "provider": self.provider,
            "model": self.model,
            "reserved_cost_usd": self.reserved_cost_usd,
            "pricing_schedule_version": self.pricing_schedule_version,
            "status": self.status.value,
            "invocation_id": self.invocation_id,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass
class ModelInvocationRecord:
    """Immutable persistent ledger record of an executed model invocation."""

    id: str = field(default_factory=lambda: f"INV-{uuid.uuid4().hex[:12]}")
    project_id: str = ""
    graph_version: int = 1
    task_id: str | None = None
    run_id: str = ""
    provider: str = ""
    model: str = ""
    category: str = "DEFAULT"
    input_tokens: int = 0
    output_tokens: int = 0
    estimated_cost_usd: float = 0.0
    actual_cost_usd: float | None = None
    latency_ms: float = 0.0
    metric_origin: MetricOrigin = MetricOrigin.ESTIMATED
    pricing_schedule_version: str = ""
    routing_policy_version: str = "v1.0.0"
    reservation_id: str | None = None
    created_at: str = field(default_factory=utc_now_iso)
    metadata: dict | None = None

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "project_id": self.project_id,
            "graph_version": self.graph_version,
            "task_id": self.task_id,
            "run_id": self.run_id,
            "provider": self.provider,
            "model": self.model,
            "category": self.category,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "estimated_cost_usd": self.estimated_cost_usd,
            "actual_cost_usd": self.actual_cost_usd,
            "latency_ms": self.latency_ms,
            "metric_origin": self.metric_origin.value,
            "pricing_schedule_version": self.pricing_schedule_version,
            "routing_policy_version": self.routing_policy_version,
            "reservation_id": self.reservation_id,
            "created_at": self.created_at,
            "metadata": self.metadata,
        }


@dataclass
class BudgetLimitMutationRecord:
    """Audit ledger record capturing authorized budget ceiling mutations."""

    id: str = field(default_factory=lambda: f"MUT-{uuid.uuid4().hex[:12]}")
    project_id: str = ""
    operator_id: str = ""
    previous_max_spend_usd: float | None = None
    new_max_spend_usd: float = 0.0
    previous_max_tokens: int | None = None
    new_max_tokens: int | None = None
    reason: str = ""
    created_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "project_id": self.project_id,
            "operator_id": self.operator_id,
            "previous_max_spend_usd": self.previous_max_spend_usd,
            "new_max_spend_usd": self.new_max_spend_usd,
            "previous_max_tokens": self.previous_max_tokens,
            "new_max_tokens": self.new_max_tokens,
            "reason": self.reason,
            "created_at": self.created_at,
        }


@dataclass
class ReservationReconciliationRecord:
    """Audit ledger record capturing manual or automated reconciliation of ambiguous reservations."""

    id: str = field(default_factory=lambda: f"REC-{uuid.uuid4().hex[:12]}")
    reservation_id: str = ""
    operator_id: str = ""
    previous_status: BudgetReservationStatus = BudgetReservationStatus.RECONCILIATION_REQUIRED
    resulting_status: BudgetReservationStatus = BudgetReservationStatus.COMMITTED
    reason: str = ""
    evidence_reference: str | None = None
    created_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "reservation_id": self.reservation_id,
            "operator_id": self.operator_id,
            "previous_status": self.previous_status.value,
            "resulting_status": self.resulting_status.value,
            "reason": self.reason,
            "evidence_reference": self.evidence_reference,
            "created_at": self.created_at,
        }
