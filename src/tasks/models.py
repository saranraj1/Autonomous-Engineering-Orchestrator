"""Task domain models and explicit state machine."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import uuid


def utc_now_iso() -> str:
    """Returns current UTC timestamp in ISO 8601 format."""
    return datetime.now(timezone.utc).isoformat()


class TaskStatus(str, Enum):
    """Lifecycle status states for an engineering task."""

    PENDING = "PENDING"
    READY = "READY"
    RUNNING = "RUNNING"
    VERIFYING = "VERIFYING"
    COMPLETED_IN_WORKTREE = "COMPLETED_IN_WORKTREE"
    VERIFIED = "VERIFIED"
    READY_FOR_INTEGRATION = "READY_FOR_INTEGRATION"
    INTEGRATED = "INTEGRATED"
    INTEGRATION_CONFLICT = "INTEGRATION_CONFLICT"
    CHECKPOINTED = "CHECKPOINTED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    PAUSED = "PAUSED"
    NEEDS_HUMAN = "NEEDS_HUMAN"


class TaskPriority(str, Enum):
    """Priority level for task scheduling."""

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


# Explicit legal state transitions graph
LEGAL_TASK_TRANSITIONS: dict[TaskStatus, set[TaskStatus]] = {
    TaskStatus.PENDING: {TaskStatus.READY, TaskStatus.PAUSED},
    TaskStatus.READY: {TaskStatus.RUNNING, TaskStatus.PAUSED},
    TaskStatus.RUNNING: {
        TaskStatus.VERIFYING,
        TaskStatus.PAUSED,
        TaskStatus.FAILED,
    },
    TaskStatus.VERIFYING: {
        TaskStatus.COMPLETED_IN_WORKTREE,
        TaskStatus.VERIFIED,
        TaskStatus.COMPLETED,
        TaskStatus.FAILED,
        TaskStatus.CHECKPOINTED,
        TaskStatus.NEEDS_HUMAN,
    },
    TaskStatus.COMPLETED_IN_WORKTREE: {
        TaskStatus.VERIFIED,
        TaskStatus.READY_FOR_INTEGRATION,
        TaskStatus.FAILED,
        TaskStatus.NEEDS_HUMAN,
    },
    TaskStatus.VERIFIED: {
        TaskStatus.READY_FOR_INTEGRATION,
        TaskStatus.INTEGRATED,
        TaskStatus.INTEGRATION_CONFLICT,
        TaskStatus.COMPLETED,
        TaskStatus.FAILED,
        TaskStatus.NEEDS_HUMAN,
    },
    TaskStatus.READY_FOR_INTEGRATION: {
        TaskStatus.INTEGRATED,
        TaskStatus.INTEGRATION_CONFLICT,
        TaskStatus.FAILED,
        TaskStatus.NEEDS_HUMAN,
    },
    TaskStatus.INTEGRATION_CONFLICT: {
        TaskStatus.READY_FOR_INTEGRATION,
        TaskStatus.READY,
        TaskStatus.NEEDS_HUMAN,
        TaskStatus.FAILED,
    },
    TaskStatus.INTEGRATED: set(),
    TaskStatus.CHECKPOINTED: {TaskStatus.READY, TaskStatus.RUNNING},
    TaskStatus.PAUSED: {TaskStatus.READY},
    TaskStatus.FAILED: {TaskStatus.READY, TaskStatus.NEEDS_HUMAN},
    TaskStatus.NEEDS_HUMAN: {TaskStatus.READY, TaskStatus.FAILED},
    TaskStatus.COMPLETED: set(),  # Terminal state
}


class TaskTransitionError(Exception):
    """Raised when an illegal task status transition is attempted."""

    def __init__(self, current_status: TaskStatus, target_status: TaskStatus, task_id: str = ""):
        self.current_status = current_status
        self.target_status = target_status
        self.task_id = task_id
        super().__init__(
            f"Invalid state transition for task '{task_id}': "
            f"cannot transition from {current_status.value} to {target_status.value}. "
            f"Allowed transitions from {current_status.value}: "
            f"{[s.value for s in LEGAL_TASK_TRANSITIONS.get(current_status, set())]}"
        )


def validate_task_transition(current_status: TaskStatus, target_status: TaskStatus, task_id: str = "") -> None:
    """Validates whether a transition from current_status to target_status is permitted."""
    allowed = LEGAL_TASK_TRANSITIONS.get(current_status, set())
    if target_status not in allowed:
        raise TaskTransitionError(current_status, target_status, task_id=task_id)


@dataclass
class Task:
    """Represents a bounded engineering work item in the task graph."""

    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    project_id: str = ""
    graph_version: int = 1
    title: str = ""
    description: str = ""
    status: TaskStatus = TaskStatus.PENDING
    priority: TaskPriority = TaskPriority.MEDIUM
    parent_id: str | None = None
    discovery_depth: int = 0
    is_required: bool = True
    discovery_reason: str = ""
    acceptance_criteria: list[str] = field(default_factory=list)
    verification_commands: list[str] = field(default_factory=list)
    attempt_count: int = 0
    max_attempts: int = 3
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)
    metadata: dict | None = None

    def transition_to(self, target_status: TaskStatus) -> None:
        """Transitions the task to a target status after verifying transition validity."""
        validate_task_transition(self.status, target_status, task_id=self.id)
        self.status = target_status
        self.updated_at = utc_now_iso()

