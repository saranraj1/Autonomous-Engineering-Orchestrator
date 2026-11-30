"""Run domain model representing one discrete execution lifecycle."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import uuid


def utc_now_iso() -> str:
    """Returns current UTC timestamp in ISO 8601 format."""
    return datetime.now(timezone.utc).isoformat()


class RunStatus(str, Enum):
    """Lifecycle status states for an orchestrator execution run."""

    INITIALIZING = "INITIALIZING"
    ACTIVE = "ACTIVE"
    PAUSED = "PAUSED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


@dataclass
class Run:
    """Represents a single execution run/attempt of the orchestrator control plane."""

    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    project_id: str = ""
    status: RunStatus = RunStatus.INITIALIZING
    target_task_id: str | None = None
    started_at: str = field(default_factory=utc_now_iso)
    ended_at: str | None = None
    exit_reason: str | None = None
    worktree_path: str | None = None
    baseline_commit_sha: str | None = None
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)
    metadata: dict | None = None
