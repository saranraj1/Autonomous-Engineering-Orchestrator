"""Deterministic Simulated Worker Implementation (Stage 0.6.22).

Provides a bounded, safe, repeatable local execution simulator that satisfies
the WorkerInterface contract WITHOUT:
  - Executing any arbitrary task-supplied or candidate code
  - Spawning shell subprocesses or compiling untrusted code
  - Accessing production or developer credentials
  - Modifying the canonical Git worktree or filesystem
"""

from __future__ import annotations

import enum
import hashlib
from typing import Any, Dict, List, Optional

from src.runtime.worker_interface import (
    WorkerInterface,
    WorkerStatus,
    TaskExecutionSpec,
    WorkerProgressEvent,
    WorkerResultReport,
    utc_now_iso,
)


class SimulationMode(str, enum.Enum):
    """Behavior modes for simulated execution testing."""
    SUCCESS = "SUCCESS"
    WORKER_FAILURE = "WORKER_FAILURE"
    TIMEOUT = "TIMEOUT"
    MALFORMED_HASH = "MALFORMED_HASH"
    MISMATCHED_TASK_ID = "MISMATCHED_TASK_ID"
    INTERRUPTED = "INTERRUPTED"


def sha256_text(text: str) -> str:
    """Computes hexadecimal SHA-256 digest of utf-8 encoded text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class SimulatedWorker(WorkerInterface):
    """Deterministic local worker simulator for control-plane integration tests."""

    def __init__(self, mode: SimulationMode = SimulationMode.SUCCESS, worker_id: str = "sim-worker-01"):
        self.worker_id = worker_id
        self.mode = mode
        self.active_spec: Optional[TaskExecutionSpec] = None
        self.events: list[WorkerProgressEvent] = []
        self.result: Optional[WorkerResultReport] = None
        self.is_cancelled: bool = False
        self.step_index: int = 0

    def set_mode(self, mode: SimulationMode) -> None:
        """Dynamically configures simulation mode."""
        self.mode = mode

    def submit_task(self, spec: TaskExecutionSpec) -> bool:
        """Accepts a task execution request and prepares synthetic progression."""
        self.active_spec = spec
        self.events.clear()
        self.result = None
        self.is_cancelled = False
        self.step_index = 0

        self.events.append(
            WorkerProgressEvent(
                task_id=spec.task_id,
                attempt_id=spec.attempt_id,
                step_name="TASK_ACCEPTED",
                percentage=0.0,
                message=f"Simulated worker {self.worker_id} accepted task {spec.task_id}",
            )
        )
        return True

    def step(self) -> bool:
        """Advances simulation by one deterministic step. Returns True if execution continues."""
        if not self.active_spec or self.result is not None or self.is_cancelled:
            return False

        spec = self.active_spec
        self.step_index += 1

        if self.step_index == 1:
            self.events.append(
                WorkerProgressEvent(
                    task_id=spec.task_id,
                    attempt_id=spec.attempt_id,
                    step_name="ENVIRONMENT_PREPARATION",
                    percentage=25.0,
                    message="Simulated clean isolated environment initialized",
                )
            )
            return True

        elif self.step_index == 2:
            self.events.append(
                WorkerProgressEvent(
                    task_id=spec.task_id,
                    attempt_id=spec.attempt_id,
                    step_name="SYNTHESIS_AND_INSPECTION",
                    percentage=50.0,
                    message=f"Simulated analysis of objective: {spec.objective}",
                )
            )
            if self.mode == SimulationMode.INTERRUPTED:
                # Stops progressing to simulate crash or unexpected worker disconnect
                return False
            return True

        elif self.step_index == 3:
            self.events.append(
                WorkerProgressEvent(
                    task_id=spec.task_id,
                    attempt_id=spec.attempt_id,
                    step_name="EXECUTION_SIMULATION",
                    percentage=75.0,
                    message="Simulating test execution and patch formulation",
                )
            )
            return True

        elif self.step_index >= 4:
            # Produce synthetic outcome according to mode
            self._finalize_outcome()
            return False

        return False

    def run_to_completion(self) -> Optional[WorkerResultReport]:
        """Runs all simulation steps synchronously to produce result."""
        while self.step():
            pass
        return self.result

    def _finalize_outcome(self) -> None:
        assert self.active_spec is not None
        spec = self.active_spec

        if self.mode == SimulationMode.SUCCESS:
            patch_content = (
                f"# Synthetic patch for task {spec.task_id}\n"
                f"# Objective: {spec.objective}\n"
                "def solve():\n    return 'VALIDATED_OK'\n"
            )
            report_content = '{"status": "PASS", "tests_run": 5, "failures": 0}'

            artifacts = {
                "src/patch.py": patch_content,
                "reports/test_output.json": report_content,
            }
            hashes = {
                path: sha256_text(content) for path, content in artifacts.items()
            }

            self.result = WorkerResultReport(
                task_id=spec.task_id,
                attempt_id=spec.attempt_id,
                status=WorkerStatus.COMPLETED,
                artifacts=artifacts,
                artifact_hashes=hashes,
                exit_code=0,
                duration_seconds=1.25,
                stdout_summary="All 5 synthetic unit checks passed successfully.",
                stderr_summary="",
            )

        elif self.mode == SimulationMode.WORKER_FAILURE:
            error_log = "AssertionError: Expected 200 OK, got 500 Internal Error"
            artifacts = {"reports/failure_log.txt": error_log}
            hashes = {"reports/failure_log.txt": sha256_text(error_log)}

            self.result = WorkerResultReport(
                task_id=spec.task_id,
                attempt_id=spec.attempt_id,
                status=WorkerStatus.FAILED,
                artifacts=artifacts,
                artifact_hashes=hashes,
                exit_code=1,
                duration_seconds=0.85,
                stdout_summary="Synthetic test suite completed with failure.",
                stderr_summary=error_log,
            )

        elif self.mode == SimulationMode.TIMEOUT:
            self.result = WorkerResultReport(
                task_id=spec.task_id,
                attempt_id=spec.attempt_id,
                status=WorkerStatus.TIMEOUT,
                artifacts={},
                artifact_hashes={},
                exit_code=124,
                duration_seconds=spec.timeout_seconds,
                stdout_summary="Task aborted: execution duration exceeded limit.",
                stderr_summary="SIGXCPU / Timeout expired.",
            )

        elif self.mode == SimulationMode.MALFORMED_HASH:
            patch_content = "def corrupted(): pass"
            artifacts = {"src/corrupted.py": patch_content}
            # Intentionally corrupt the hash
            hashes = {"src/corrupted.py": "0" * 64}

            self.result = WorkerResultReport(
                task_id=spec.task_id,
                attempt_id=spec.attempt_id,
                status=WorkerStatus.COMPLETED,
                artifacts=artifacts,
                artifact_hashes=hashes,
                exit_code=0,
                duration_seconds=0.5,
                stdout_summary="Done with forged hash.",
                stderr_summary="",
            )

        elif self.mode == SimulationMode.MISMATCHED_TASK_ID:
            self.result = WorkerResultReport(
                task_id="wrong_task_id_9999",
                attempt_id=spec.attempt_id,
                status=WorkerStatus.COMPLETED,
                artifacts={"patch.diff": "dummy"},
                artifact_hashes={"patch.diff": sha256_text("dummy")},
                exit_code=0,
                duration_seconds=0.5,
                stdout_summary="Done under wrong ID.",
                stderr_summary="",
            )

        self.events.append(
            WorkerProgressEvent(
                task_id=spec.task_id,
                attempt_id=spec.attempt_id,
                step_name="EXECUTION_CONCLUDED",
                percentage=100.0,
                message=f"Simulation concluded with status: {self.result.status.value}",
            )
        )

    def poll_events(self, task_id: str) -> list[WorkerProgressEvent]:
        """Returns and drains accumulated progress events for task."""
        if not self.active_spec or self.active_spec.task_id != task_id:
            return []
        evts = list(self.events)
        self.events.clear()
        return evts

    def get_result(self, task_id: str) -> Optional[WorkerResultReport]:
        """Returns the execution result report if ready."""
        if not self.active_spec or self.active_spec.task_id != task_id:
            return None
        return self.result

    def cancel_task(self, task_id: str) -> bool:
        """Cancels in-flight task."""
        if self.active_spec and self.active_spec.task_id == task_id:
            self.is_cancelled = True
            self.events.append(
                WorkerProgressEvent(
                    task_id=task_id,
                    attempt_id=self.active_spec.attempt_id,
                    step_name="TASK_CANCELLED",
                    percentage=100.0,
                    message="Simulated task cancelled upon control-plane request",
                )
            )
            return True
        return False

    def get_worker_status(self) -> dict[str, Any]:
        """Returns current simulated worker state."""
        return {
            "worker_id": self.worker_id,
            "status": (
                WorkerStatus.BUSY.value
                if (self.active_spec and not self.result and not self.is_cancelled)
                else WorkerStatus.IDLE.value
            ),
            "simulation_mode": self.mode.value,
            "is_cancelled": self.is_cancelled,
        }
