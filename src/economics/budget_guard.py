from dataclasses import dataclass
import uuid
from typing import TYPE_CHECKING, Any
from src.economics.models import (
    BudgetLimitMutationRecord,
    BudgetReservationStatus,
    InsufficientBudgetError,
    InvalidReservationStateError,
    ModelInvocationRecord,
    ReservationReconciliationRecord,
    ReservationTicket,
    TasklessInvocationPurposeError,
    UnauthorizedBudgetMutationError,
    utc_now_iso,
)
from src.economics.meter import UsageMeter
from src.economics.pricing import PricingRegistry

if TYPE_CHECKING:
    from src.persistence.repository import PersistenceRepository


@dataclass(frozen=True)
class RemainingBudgetSnapshot:
    """Authoritative remaining USD spend and token capacity for a project."""

    project_id: str
    max_spend_usd: float
    spent_usd: float
    pending_reserved_usd: float
    remaining_usd: float
    max_tokens_total: int
    tokens_consumed: int
    remaining_tokens: int
    utilization_usd_pct: float
    utilization_tokens_pct: float
    is_exhausted: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "project_id": self.project_id,
            "max_spend_usd": self.max_spend_usd,
            "spent_usd": self.spent_usd,
            "pending_reserved_usd": self.pending_reserved_usd,
            "remaining_usd": self.remaining_usd,
            "max_tokens_total": self.max_tokens_total,
            "tokens_consumed": self.tokens_consumed,
            "remaining_tokens": self.remaining_tokens,
            "utilization_usd_pct": self.utilization_usd_pct,
            "utilization_tokens_pct": self.utilization_tokens_pct,
            "is_exhausted": self.is_exhausted,
        }


class BudgetGuard:
    """Authoritative preflight enforcement gate for model invocations and spend tracking."""

    def __init__(
        self,
        repository: "PersistenceRepository",
        usage_meter: UsageMeter | None = None,
        pricing_registry: PricingRegistry | None = None,
    ) -> None:
        self.repository = repository
        self.pricing_registry = pricing_registry or PricingRegistry()
        self.usage_meter = usage_meter or UsageMeter(pricing_registry=self.pricing_registry)

    def get_remaining_budget(
        self, project_id: str, graph_version: int | None = None
    ) -> RemainingBudgetSnapshot:
        """Returns remaining USD spend and token quota for the project."""
        del graph_version  # Budget limits are project-scoped; parameter kept for API parity.
        budget = self.repository.get_budget_by_project(project_id)
        max_spend = float(getattr(budget, "max_model_spend_usd", 100.0)) if budget else 100.0
        max_tokens = int(getattr(budget, "max_tokens_total", 10_000_000)) if budget else 10_000_000

        inv_spend = float(self.repository.get_project_total_spend(project_id))
        budget_spend = float(getattr(budget, "model_spend_usd_consumed", 0.0) or 0.0) if budget else 0.0
        spent_usd = round(max(inv_spend, budget_spend), 6)
        pending_reserved = round(float(self.repository.get_project_pending_reserved_spend(project_id)), 6)
        remaining_usd = round(max(0.0, max_spend - (spent_usd + pending_reserved)), 6)

        if hasattr(self.repository, "get_project_total_tokens"):
            inv_tokens = int(self.repository.get_project_total_tokens(project_id))
        else:
            inv_tokens = 0
        budget_tokens = int(getattr(budget, "tokens_consumed", 0) or 0) if budget else 0
        tokens_consumed = max(inv_tokens, budget_tokens)
        remaining_tokens = max(0, max_tokens - tokens_consumed)

        util_usd = round(((spent_usd + pending_reserved) / max_spend) * 100.0, 2) if max_spend > 0 else 100.0
        util_tokens = round((tokens_consumed / max_tokens) * 100.0, 2) if max_tokens > 0 else 100.0
        exhausted = remaining_usd <= 0.0 or (max_tokens > 0 and remaining_tokens <= 0)

        return RemainingBudgetSnapshot(
            project_id=project_id,
            max_spend_usd=max_spend,
            spent_usd=spent_usd,
            pending_reserved_usd=pending_reserved,
            remaining_usd=remaining_usd,
            max_tokens_total=max_tokens,
            tokens_consumed=tokens_consumed,
            remaining_tokens=remaining_tokens,
            utilization_usd_pct=min(100.0, max(0.0, util_usd)),
            utilization_tokens_pct=min(100.0, max(0.0, util_tokens)),
            is_exhausted=exhausted,
        )

    def request_reservation(
        self,
        project_id: str,
        graph_version: int,
        run_id: str,
        provider: str,
        model: str,
        prompt_text: str,
        max_output_tokens: int = 4096,
        task_id: str | None = None,
        category: str = "DEFAULT",
        pricing_version: str | None = None,
    ) -> ReservationTicket:
        """Preflight authorization gate: establishes bounded worst-case cost and creates a PENDING reservation."""
        if not run_id:
            raise ValueError("Every budget reservation must specify a valid run_id.")

        # Invariant: taskless invocation (task_id=None) requires explicit non-empty system category
        if task_id is None:
            if not category or category.strip().upper() in ("", "DEFAULT"):
                raise TasklessInvocationPurposeError(
                    "Taskless model invocations (task_id=NULL) MUST declare an explicit system-purpose category."
                )

        worst_case_cost, schedule_ver = self.usage_meter.calculate_worst_case_reservation(
            provider=provider,
            model=model,
            prompt_text=prompt_text,
            max_output_tokens=max_output_tokens,
            pricing_version=pricing_version,
        )

        # Check internal authorization ceilings (USD spend and token quota)
        budget = self.repository.get_budget_by_project(project_id)
        max_spend = getattr(budget, "max_model_spend_usd", 100.0) if budget else 100.0
        max_tokens = int(getattr(budget, "max_tokens_total", 10_000_000)) if budget else 10_000_000

        inv_spend = self.repository.get_project_total_spend(project_id)
        budget_spend = float(getattr(budget, "model_spend_usd_consumed", 0.0) or 0.0) if budget else 0.0
        current_spend = max(inv_spend, budget_spend)
        pending_reserved = self.repository.get_project_pending_reserved_spend(project_id)

        projected_spend = current_spend + pending_reserved + worst_case_cost
        if projected_spend > max_spend:
            remaining = max(0.0, max_spend - (current_spend + pending_reserved))
            raise InsufficientBudgetError(
                f"Bounded worst-case cost {worst_case_cost:.6f} USD exceeds remaining authorized budget "
                f"{remaining:.6f} USD (limit: {max_spend:.2f} USD, committed: {current_spend:.6f} USD, "
                f"pending: {pending_reserved:.6f} USD)."
            )

        if max_tokens > 0:
            est_prompt_tokens = self.usage_meter.estimate_prompt_tokens(prompt_text)
            worst_case_tokens = est_prompt_tokens + max(0, int(max_output_tokens))
            consumed_tokens = (
                int(self.repository.get_project_total_tokens(project_id))
                if hasattr(self.repository, "get_project_total_tokens")
                else int(getattr(budget, "tokens_consumed", 0) or 0)
            )
            if consumed_tokens + worst_case_tokens > max_tokens:
                remaining_tokens = max(0, max_tokens - consumed_tokens)
                raise InsufficientBudgetError(
                    f"Bounded worst-case token count {worst_case_tokens} exceeds remaining token quota "
                    f"{remaining_tokens} (limit: {max_tokens}, consumed: {consumed_tokens})."
                )

        ticket = ReservationTicket(
            project_id=project_id,
            graph_version=graph_version,
            task_id=task_id,
            run_id=run_id,
            provider=provider,
            model=model,
            reserved_cost_usd=worst_case_cost,
            pricing_schedule_version=schedule_ver,
            status=BudgetReservationStatus.PENDING,
            created_at=utc_now_iso(),
            updated_at=utc_now_iso(),
        )

        return self.repository.create_budget_reservation(ticket)

    def commit_reservation(
        self,
        reservation_id: str,
        invocation: ModelInvocationRecord,
    ) -> ModelInvocationRecord:
        """Atomically persists model invocation, commits reservation, and updates spend ledger."""
        ticket = self.repository.get_budget_reservation(reservation_id)
        if not ticket:
            raise InvalidReservationStateError(f"Reservation {reservation_id} not found.")

        if ticket.status not in (BudgetReservationStatus.PENDING, BudgetReservationStatus.RECONCILIATION_REQUIRED):
            raise InvalidReservationStateError(
                f"Cannot commit reservation in state {ticket.status.value}."
            )

        invocation.reservation_id = reservation_id
        # Atomically record invocation and update reservation in DB
        persisted_inv = self.repository.create_model_invocation(invocation)
        self.repository.update_budget_reservation_status(
            reservation_id=reservation_id,
            status=BudgetReservationStatus.COMMITTED,
            invocation_id=persisted_inv.id,
        )
        return persisted_inv

    def release_reservation(self, reservation_id: str, reason: str = "") -> None:
        """Transitions a PENDING reservation to RELEASED when confirmed that no external dispatch occurred."""
        ticket = self.repository.get_budget_reservation(reservation_id)
        if not ticket:
            raise InvalidReservationStateError(f"Reservation {reservation_id} not found.")

        if ticket.status not in (BudgetReservationStatus.PENDING, BudgetReservationStatus.RECONCILIATION_REQUIRED):
            raise InvalidReservationStateError(
                f"Cannot release reservation in state {ticket.status.value}."
            )

        self.repository.update_budget_reservation_status(
            reservation_id=reservation_id,
            status=BudgetReservationStatus.RELEASED,
        )

    def mark_reconciliation_required(self, reservation_id: str, reason: str = "") -> None:
        """Transitions an ambiguous reservation to RECONCILIATION_REQUIRED holding state."""
        ticket = self.repository.get_budget_reservation(reservation_id)
        if not ticket:
            raise InvalidReservationStateError(f"Reservation {reservation_id} not found.")

        self.repository.update_budget_reservation_status(
            reservation_id=reservation_id,
            status=BudgetReservationStatus.RECONCILIATION_REQUIRED,
        )

    def human_reconcile(
        self,
        reservation_id: str,
        operator_id: str,
        action: str,
        reason: str,
        evidence_reference: str | None = None,
    ) -> ReservationTicket:
        """Performs authoritative human reconciliation for an ambiguous reservation."""
        if not operator_id:
            raise UnauthorizedBudgetMutationError("Human reconciliation requires a valid operator_id.")
        if not reason:
            raise ValueError("Human reconciliation requires an explicit reason.")

        ticket = self.repository.get_budget_reservation(reservation_id)
        if not ticket:
            raise InvalidReservationStateError(f"Reservation {reservation_id} not found.")

        act = action.strip().upper()
        if act == "COMMIT":
            resulting_status = BudgetReservationStatus.COMMITTED
        elif act == "RELEASE":
            resulting_status = BudgetReservationStatus.RELEASED
        else:
            raise ValueError(f"Invalid reconciliation action: '{action}'. Must be 'COMMIT' or 'RELEASE'.")

        rec = ReservationReconciliationRecord(
            reservation_id=reservation_id,
            operator_id=operator_id,
            previous_status=ticket.status,
            resulting_status=resulting_status,
            reason=reason,
            evidence_reference=evidence_reference,
            created_at=utc_now_iso(),
        )
        self.repository.record_reservation_reconciliation(rec)
        self.repository.update_budget_reservation_status(
            reservation_id=reservation_id,
            status=resulting_status,
        )
        updated_ticket = self.repository.get_budget_reservation(reservation_id)
        assert updated_ticket is not None
        return updated_ticket

    def reconcile_stale_reservations(
        self, project_id: str, run_id: str | None = None
    ) -> list[ReservationTicket]:
        """Scans for PENDING reservations on scheduler startup/resume and reconciles them safely."""
        pending_tickets = self.repository.get_pending_reservations_for_project(project_id)
        reconciled = []

        for ticket in pending_tickets:
            if run_id and ticket.run_id != run_id:
                continue

            # Check if an invocation record already exists for this reservation
            invocations = self.repository.get_model_invocations_for_reservation(ticket.id)
            if invocations:
                self.repository.update_budget_reservation_status(
                    reservation_id=ticket.id,
                    status=BudgetReservationStatus.COMMITTED,
                    invocation_id=invocations[0].id,
                )
            else:
                # Ambiguous outcome: dispatch was attempted or interrupted -> do NOT silently release
                self.repository.update_budget_reservation_status(
                    reservation_id=ticket.id,
                    status=BudgetReservationStatus.RECONCILIATION_REQUIRED,
                )

            updated = self.repository.get_budget_reservation(ticket.id)
            if updated:
                reconciled.append(updated)

        return reconciled

    def mutate_budget_limit(
        self,
        project_id: str,
        operator_id: str,
        new_max_spend_usd: float,
        new_max_tokens: int | None = None,
        reason: str = "",
    ) -> BudgetLimitMutationRecord:
        """Mutates spend and token limits for a project with operator audit trail."""
        if not operator_id or not operator_id.strip():
            raise UnauthorizedBudgetMutationError("Operator ID is required for budget mutation.")
        if not reason or not reason.strip():
            raise UnauthorizedBudgetMutationError("Mandatory business justification/reason is required for budget mutation.")
        if new_max_spend_usd < 0:
            raise ValueError("Budget spend limit cannot be negative.")
        if new_max_tokens is not None and new_max_tokens < 0:
            raise ValueError("Budget token limit cannot be negative.")

        budget = self.repository.get_budget_by_project(project_id)
        prev_spend = budget.max_model_spend_usd if budget else None
        prev_tokens = budget.max_tokens_total if budget else None

        record = BudgetLimitMutationRecord(
            id=f"MUT-{uuid.uuid4().hex[:12]}",
            project_id=project_id,
            operator_id=operator_id.strip(),
            previous_max_spend_usd=prev_spend,
            new_max_spend_usd=new_max_spend_usd,
            previous_max_tokens=prev_tokens,
            new_max_tokens=new_max_tokens,
            reason=reason.strip(),
            created_at=utc_now_iso(),
        )
        return self.repository.record_budget_limit_mutation(record)

