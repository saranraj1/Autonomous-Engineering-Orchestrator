"""ExecutionController managing background project runs and cooperative pause/cancel signals."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
import threading
import time
from typing import Any, Callable

from src.diagnostics.redaction import SecretRedactor
from src.observability.events import OrchestrationEvent, OrchestrationEventType
from src.service.orchestrator import OrchestratorService
from src.ui_server.event_bus import OrchestrationEventBus


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class RunControlHandle:
    project_id: str
    mode: str  # "execute" | "resume"
    started_at_ts: float = field(default_factory=time.time)
    started_at: str = field(default_factory=_utc_now_iso)
    pause_requested: bool = False
    cancel_requested: bool = False
    finished: bool = False
    terminal_status: str | None = None
    reason: str | None = None
    task: asyncio.Task[Any] | None = None

    def request_pause(self) -> None:
        self.pause_requested = True

    def request_cancel(self) -> None:
        self.cancel_requested = True

    def should_pause_after_task(self) -> bool:
        return self.pause_requested

    def is_cancelled(self) -> bool:
        return self.cancel_requested

    def to_status_dict(self) -> dict[str, Any]:
        return {
            "project_id": self.project_id,
            "mode": self.mode,
            "is_running": not self.finished,
            "pause_requested": self.pause_requested,
            "cancel_requested": self.cancel_requested,
            "started_at": self.started_at,
            "elapsed_seconds": round(max(0.0, time.time() - self.started_at_ts), 2),
            "terminal_status": self.terminal_status,
            "reason": self.reason,
        }


class ExecutionController:
    """Tracks live background project executions with cooperative pause and cancel."""

    def __init__(
        self,
        service_factory: Callable[[], OrchestratorService],
        event_bus: OrchestrationEventBus,
    ) -> None:
        self._service_factory = service_factory
        self._event_bus = event_bus
        self._lock = threading.RLock()
        self._runs: dict[str, RunControlHandle] = {}

    def get_run_state(self, project_id: str) -> dict[str, Any]:
        with self._lock:
            handle = self._runs.get(project_id)
            if not handle:
                return {
                    "project_id": project_id,
                    "mode": None,
                    "is_running": False,
                    "pause_requested": False,
                    "cancel_requested": False,
                    "started_at": None,
                    "elapsed_seconds": 0.0,
                    "terminal_status": None,
                    "reason": None,
                }
            return handle.to_status_dict()

    def is_running(self, project_id: str) -> bool:
        with self._lock:
            handle = self._runs.get(project_id)
            return bool(handle and not handle.finished)

    async def start_run(
        self,
        project_id: str,
        mode: str = "execute",
        version: int | None = None,
        workspace_path: str | None = None,
        verify_documentation_after_run: bool = False,
        max_duration_seconds: float | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            existing = self._runs.get(project_id)
            if existing and not existing.finished:
                raise RuntimeError(f"Execution is already running for project '{project_id}'.")
            handle = RunControlHandle(project_id=project_id, mode=mode)
            self._runs[project_id] = handle

        async def _runner() -> None:
            service = self._service_factory()
            self._event_bus.set_fallback_project(project_id)
            try:
                if mode == "resume":
                    res = await service.resume_project(
                        project_id=project_id,
                        version=version,
                        workspace_path=workspace_path,
                        max_duration_seconds=max_duration_seconds,
                        stop_controller=handle,
                    )
                else:
                    res = await service.execute_project(
                        project_id=project_id,
                        version=version,
                        workspace_path=workspace_path,
                        verify_documentation_after_run=verify_documentation_after_run,
                        max_duration_seconds=max_duration_seconds,
                        stop_controller=handle,
                    )
                handle.terminal_status = res.status.value
                handle.reason = SecretRedactor.redact(res.reason)
            except Exception as err:
                handle.terminal_status = "FAILED"
                handle.reason = SecretRedactor.redact(str(err))
                self._event_bus.publish(
                    OrchestrationEvent(
                        event_type=OrchestrationEventType.PROJECT_FAILED,
                        task_id="",
                        payload={"project_id": project_id, "reason": handle.reason},
                    ),
                    default_project_id=project_id,
                )
            finally:
                handle.finished = True
                self._event_bus.set_fallback_project(None)

        handle.task = asyncio.create_task(_runner(), name=f"aeo-run-{project_id}")
        return handle.to_status_dict()

    def pause_after_task(self, project_id: str) -> dict[str, Any]:
        with self._lock:
            handle = self._runs.get(project_id)
            if not handle or handle.finished:
                raise RuntimeError(f"No active execution found for project '{project_id}'.")
            handle.request_pause()
            return handle.to_status_dict()

    def cancel_run(self, project_id: str) -> dict[str, Any]:
        with self._lock:
            handle = self._runs.get(project_id)
            if not handle or handle.finished:
                raise RuntimeError(f"No active execution found for project '{project_id}'.")
            handle.request_cancel()
            return handle.to_status_dict()
