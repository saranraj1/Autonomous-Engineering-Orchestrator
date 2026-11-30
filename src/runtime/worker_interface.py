"""Platform-Agnostic Worker Interface & Execution Models (Stage 0.6.22).

Defines the worker plane interface, execution specifications, progress events,
and structured result reports that decouple the Windows Control Plane from the
execution environment (local simulator, local container, or external Linux VM).
"""

from __future__ import annotations

import abc
import datetime
import enum
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


def utc_now_iso() -> str:
    """Returns current UTC timestamp in ISO 8601 format."""
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


class WorkerStatus(str, enum.Enum):
    """Execution status reported by a worker."""
    IDLE = "IDLE"
    BUSY = "BUSY"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    TIMEOUT = "TIMEOUT"
    CANCELLED = "CANCELLED"
    ERROR = "ERROR"


@dataclass
class TaskExecutionSpec:
    """Specification dispatched from the control plane to an execution worker."""
    task_id: str
    attempt_id: int
    objective: str
    base_commit_sha: str = "HEAD"
    session_nonce: str = ""
    parameters: dict[str, Any] = field(default_factory=dict)
    timeout_seconds: float = 300.0


@dataclass
class WorkerProgressEvent:
    """Progress event emitted by the worker during task execution."""
    task_id: str
    attempt_id: int
    step_name: str
    percentage: float  # 0.0 to 100.0
    message: str
    timestamp: str = field(default_factory=utc_now_iso)


@dataclass
class WorkerResultReport:
    """Structured result returned by the worker upon execution conclusion.

    TAXONOMY NOTE:
    This report represents a WORKER-REPORTED CLAIM. It is untrusted by default.
    The control plane must separately validate structural correctness and artifact hashes,
    and must not treat worker-reported exit codes as verified execution evidence.
    """
    task_id: str
    attempt_id: int
    status: WorkerStatus
    artifacts: dict[str, str] = field(default_factory=dict)          # relpath -> content
    artifact_hashes: dict[str, str] = field(default_factory=dict)    # relpath -> sha256 hex
    exit_code: int = 0
    duration_seconds: float = 0.0
    stdout_summary: str = ""
    stderr_summary: str = ""
    reported_at: str = field(default_factory=utc_now_iso)


class WorkerInterface(abc.ABC):
    """Abstract interface for all execution plane worker implementations."""

    @abc.abstractmethod
    def submit_task(self, spec: TaskExecutionSpec) -> bool:
        """Submits a task execution request to the worker."""

    @abc.abstractmethod
    def poll_events(self, task_id: str) -> list[WorkerProgressEvent]:
        """Drains and returns new progress events for a task."""

    @abc.abstractmethod
    def get_result(self, task_id: str) -> Optional[WorkerResultReport]:
        """Returns the result report if execution has concluded, else None."""

    @abc.abstractmethod
    def cancel_task(self, task_id: str) -> bool:
        """Requests cancellation of an in-flight task."""

    @abc.abstractmethod
    def get_worker_status(self) -> dict[str, Any]:
        """Returns health, capacity, and current state of the worker."""
