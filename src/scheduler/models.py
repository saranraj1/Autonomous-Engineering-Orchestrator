"""Scheduler data models, execution result types, failure classifications, and exceptions."""

from dataclasses import dataclass, field
from enum import Enum
from typing import Any
from src.tasks.models import utc_now_iso


class GraphExecutionStatus(str, Enum):
    """Runtime execution status of a task graph execution run."""

    COMPLETED = "COMPLETED"  # Every task in the graph completed successfully
    FAILED = "FAILED"        # One or more tasks failed terminally and blocked progress
    PAUSED = "PAUSED"        # Intentionally paused (budget limit, manual hold, or recoverable error)
    BLOCKED = "BLOCKED"      # No ready tasks exist and unresolved tasks cannot make progress


class FailureClass(str, Enum):
    """Classification of execution/verification failures for deterministic retry and recovery."""

    CLASS_A_REPAIRABLE = "CLASS_A_REPAIRABLE"
    # Verification tests failed or logic/syntax error; workspace is intact and safe.
    # Action: Preserve workspace, append diagnostics, and retry.

    CLASS_B_CORRUPTED = "CLASS_B_CORRUPTED"
    # Untrusted/corrupted workspace state or broken git worktree.
    # Action: Roll back to pre-task baseline checkpoint, reset worktree, and retry.

    CLASS_C_SECURITY = "CLASS_C_SECURITY"
    # Sandbox breach, directory escape, or forbidden command.
    # Action: Immediate PAUSE / STOP. No blind retry. Operator intervention required.

    CLASS_D_INFRASTRUCTURE = "CLASS_D_INFRASTRUCTURE"
    # Missing credentials, environment outage, or provider rate limit.
    # Action: Retry only if explicitly transient, else PAUSE / FAILED without corrupting task state.


@dataclass
class GraphExecutionResult:
    """Deterministic result summary of a multi-task graph execution run."""

    project_id: str
    graph_version: int
    status: GraphExecutionStatus
    tasks_completed: list[str] = field(default_factory=list)
    tasks_failed: list[str] = field(default_factory=list)
    tasks_paused: list[str] = field(default_factory=list)
    execution_duration_seconds: float = 0.0
    reason: str = ""
    started_at: str = field(default_factory=utc_now_iso)
    ended_at: str = field(default_factory=utc_now_iso)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "project_id": self.project_id,
            "graph_version": self.graph_version,
            "status": self.status.value,
            "tasks_completed": self.tasks_completed,
            "tasks_failed": self.tasks_failed,
            "tasks_paused": self.tasks_paused,
            "execution_duration_seconds": self.execution_duration_seconds,
            "reason": self.reason,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "metadata": self.metadata,
        }


class SchedulerError(Exception):
    """Base exception for scheduler operations."""
    pass


class UnauthorizedGraphExecutionError(SchedulerError):
    """Raised when attempting to execute a graph that is not APPROVED or ACTIVE."""
    pass


class DuplicateExecutionError(SchedulerError):
    """Raised when an attempt is made to execute a task that already has an active running run."""
    pass


class BudgetExhaustedError(SchedulerError):
    """Raised when execution budget limit is exceeded."""
    pass
