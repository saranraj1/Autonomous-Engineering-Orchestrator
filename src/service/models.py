"""Application service domain models and status enums."""

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class ProjectStatus(str, Enum):
    """High-level lifecycle status of a Project."""

    CREATED = "CREATED"                    # Project created, no plan yet
    PLANNING = "PLANNING"                  # Planning engine running
    AWAITING_APPROVAL = "AWAITING_APPROVAL"# Plan generated (DRAFT), awaiting human review
    APPROVED = "APPROVED"                  # Plan approved by human, ready for execution
    EXECUTING = "EXECUTING"                # Scheduler actively executing tasks
    COMPLETED = "COMPLETED"                # All tasks in active graph completed
    FAILED = "FAILED"                      # Project failed or unrecoverable error
    PAUSED = "PAUSED"                      # Execution paused (budget, policy, or manual)


@dataclass(frozen=True)
class ProjectSummary:
    """Consolidated summary of project state, active graph version, and task progress."""

    project_id: str
    name: str
    root_path: str
    specification: str
    status: ProjectStatus
    active_graph_version: int | None
    graph_status: str | None
    tasks_total: int
    tasks_completed: int
    tasks_failed: int
    tasks_paused: int
    tasks_pending: int
    created_at: str
    updated_at: str
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "project_id": self.project_id,
            "name": self.name,
            "root_path": self.root_path,
            "specification": self.specification,
            "status": self.status.value,
            "active_graph_version": self.active_graph_version,
            "graph_status": self.graph_status,
            "tasks_total": self.tasks_total,
            "tasks_completed": self.tasks_completed,
            "tasks_failed": self.tasks_failed,
            "tasks_paused": self.tasks_paused,
            "tasks_pending": self.tasks_pending,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "metadata": self.metadata,
        }


class ServiceError(Exception):
    """Base exception for application service errors."""
    pass


class ProjectNotFoundError(ServiceError):
    """Raised when a requested project is not found."""
    pass


class InvalidProjectStateError(ServiceError):
    """Raised when an operation is invalid for the current project state."""
    pass
