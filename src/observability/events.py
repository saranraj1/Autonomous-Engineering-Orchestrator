"""Structured lifecycle events for orchestration observability."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any
import json


def utc_now_iso() -> str:
    """Returns current UTC timestamp in ISO 8601 format."""
    return datetime.now(timezone.utc).isoformat()


class OrchestrationEventType(str, Enum):
    """Enumeration of structured lifecycle event types."""

    TASK_SELECTED = "task_selected"
    TASK_STARTED = "task_started"
    CHECKPOINT_CREATED = "checkpoint_created"
    RUNTIME_STARTED = "runtime_started"
    RUNTIME_EVENT = "runtime_event"
    LIVE_IO = "live_io"
    VERIFICATION_STARTED = "verification_started"
    VERIFICATION_COMPLETED = "verification_completed"
    CHECKPOINT_SAVED = "checkpoint_saved"
    RECOVERY_STARTED = "recovery_started"
    RECOVERY_COMPLETED = "recovery_completed"
    TASK_COMPLETED = "task_completed"
    TASK_FAILED = "task_failed"
    TASK_PAUSED = "task_paused"
    RETRY_SCHEDULED = "retry_scheduled"
    GRAPH_EXECUTION_STARTED = "graph_execution_started"
    GRAPH_RECOVERY_STARTED = "graph_recovery_started"
    GRAPH_RECOVERY_COMPLETED = "graph_recovery_completed"
    GRAPH_COMPLETED = "graph_completed"
    GRAPH_FAILED = "graph_failed"
    GRAPH_PAUSED = "graph_paused"
    GRAPH_BLOCKED = "graph_blocked"
    PROJECT_CREATED = "project_created"
    PROJECT_PLANNING_STARTED = "project_planning_started"
    PROJECT_PLAN_READY = "project_plan_ready"
    PROJECT_APPROVED = "project_approved"
    PROJECT_EXECUTION_STARTED = "project_execution_started"
    PROJECT_RESUMED = "project_resumed"
    PROJECT_COMPLETED = "project_completed"
    PROJECT_FAILED = "project_failed"
    PROJECT_PAUSED = "project_paused"
    TASK_DISCOVERY_PROPOSED = "task_discovery_proposed"
    TASK_DISCOVERY_ACCEPTED = "task_discovery_accepted"
    TASK_DISCOVERY_REJECTED = "task_discovery_rejected"
    TASK_DISCOVERY_LIMIT_EXCEEDED = "task_discovery_limit_exceeded"
    TASK_DISCOVERY_REQUIRES_AUTHORIZATION = "task_discovery_requires_authorization"
    DOC_VERIFICATION_STARTED = "doc_verification_started"
    DOC_VERIFICATION_PASSED = "doc_verification_passed"
    DOC_VERIFICATION_FAILED = "doc_verification_failed"
    DOC_DRIFT_DETECTED = "doc_drift_detected"
    MODEL_ROUTED = "model_routed"
    MODEL_INVOCATION_COMPLETED = "model_invocation_completed"
    BUDGET_LIMIT_MUTATED = "budget_limit_mutated"
    BUDGET_RESERVATION_CREATED = "budget_reservation_created"
    BUDGET_RESERVATION_COMMITTED = "budget_reservation_committed"
    BUDGET_RESERVATION_RELEASED = "budget_reservation_released"
    BUDGET_RECONCILIATION_REQUIRED = "budget_reconciliation_required"
    BUDGET_PIVOT = "budget_pivot"
    WORKER_ALLOCATED = "worker_allocated"
    WORKER_RUNNING = "worker_running"
    WORKER_RELEASED = "worker_released"
    WORKER_RESET_DISPATCHED = "worker_reset_dispatched"
    WORKER_QUARANTINED = "worker_quarantined"




@dataclass(frozen=True)
class OrchestrationEvent:
    """Immutable structured observability event."""

    event_type: OrchestrationEventType
    task_id: str
    run_id: str | None = None
    timestamp: str = field(default_factory=utc_now_iso)
    payload: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_type": self.event_type.value,
            "task_id": self.task_id,
            "run_id": self.run_id,
            "timestamp": self.timestamp,
            "payload": self.payload,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict())
