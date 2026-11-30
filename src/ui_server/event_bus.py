"""Thread-safe EventBus with SecretRedactor sanitization and SSE subscriber fanout."""

from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass
import logging
import threading
from typing import Any, Callable, Deque

from src.diagnostics.redaction import SecretRedactor
from src.observability.events import OrchestrationEvent

logger = logging.getLogger(__name__)


def _redact_obj(val: Any) -> Any:
    """Recursively redacts sensitive patterns from structured event payloads."""
    if isinstance(val, str):
        return SecretRedactor.redact(val)
    if isinstance(val, dict):
        return {str(k): _redact_obj(v) for k, v in val.items()}
    if isinstance(val, list):
        return [_redact_obj(v) for v in val]
    if isinstance(val, tuple):
        return [_redact_obj(v) for v in val]
    return val


@dataclass(frozen=True)
class StoredEvent:
    event_id: int
    project_id: str
    event_type: str
    task_id: str
    run_id: str | None
    timestamp: str
    payload: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "project_id": self.project_id,
            "event_type": self.event_type,
            "task_id": self.task_id,
            "run_id": self.run_id,
            "timestamp": self.timestamp,
            "payload": self.payload,
        }


class OrchestrationEventBus:
    """Bridges synchronous OrchestrationEvent emitters to async SSE consumers safely."""

    def __init__(self, max_history_per_project: int = 500) -> None:
        self._lock = threading.RLock()
        self._max_history = max_history_per_project
        self._history: dict[str, Deque[StoredEvent]] = {}
        self._subscribers: dict[str, list[tuple[asyncio.AbstractEventLoop, asyncio.Queue[StoredEvent]]]] = {}
        self._counter = 0
        self._task_project_resolver: Callable[[str], str | None] | None = None
        self._fallback_project_id: str | None = None

    def set_task_project_resolver(self, resolver: Callable[[str], str | None]) -> None:
        with self._lock:
            self._task_project_resolver = resolver

    def set_fallback_project(self, project_id: str | None) -> None:
        with self._lock:
            self._fallback_project_id = project_id

    def make_sink(self, default_project_id: str | None = None) -> Callable[[OrchestrationEvent], None]:
        def _sink(event: OrchestrationEvent) -> None:
            self.publish(event, default_project_id=default_project_id)

        return _sink

    def _resolve_project_id(self, event: OrchestrationEvent, default_project_id: str | None) -> str:
        pid = (event.payload or {}).get("project_id")
        if isinstance(pid, str) and pid.strip():
            return pid.strip()
        if event.task_id and self._task_project_resolver is not None:
            try:
                resolved = self._task_project_resolver(event.task_id)
                if resolved:
                    return resolved
            except Exception as exc:
                logger.debug("EventBus task->project resolver failed for %s: %s", event.task_id, exc)
        if default_project_id:
            return default_project_id
        if self._fallback_project_id:
            return self._fallback_project_id
        return "_global"

    def publish(self, event: OrchestrationEvent, default_project_id: str | None = None) -> StoredEvent:
        redacted_payload = _redact_obj(event.payload or {})
        project_id = self._resolve_project_id(event, default_project_id)
        with self._lock:
            self._counter += 1
            stored = StoredEvent(
                event_id=self._counter,
                project_id=project_id,
                event_type=event.event_type.value,
                task_id=event.task_id or "",
                run_id=event.run_id,
                timestamp=event.timestamp,
                payload=redacted_payload,
            )
            hist = self._history.setdefault(project_id, deque(maxlen=self._max_history))
            hist.append(stored)
            subs = list(self._subscribers.get(project_id, []))

        for loop, queue in subs:
            if loop.is_closed():
                continue
            try:
                loop.call_soon_threadsafe(queue.put_nowait, stored)
            except Exception as exc:
                logger.warning("EventBus subscriber enqueue dropped event %s for %s: %s", stored.event_id, project_id, exc)
        return stored

    def get_history(self, project_id: str, after_event_id: int = 0) -> list[StoredEvent]:
        with self._lock:
            hist = list(self._history.get(project_id, ()))
        if after_event_id > 0:
            return [e for e in hist if e.event_id > after_event_id]
        return hist

    def subscribe(
        self, project_id: str, loop: asyncio.AbstractEventLoop, max_queue_size: int = 256
    ) -> asyncio.Queue[StoredEvent]:
        queue: asyncio.Queue[StoredEvent] = asyncio.Queue(maxsize=max_queue_size)
        with self._lock:
            self._subscribers.setdefault(project_id, []).append((loop, queue))
        return queue

    def unsubscribe(self, project_id: str, queue: asyncio.Queue[StoredEvent]) -> None:
        with self._lock:
            subs = self._subscribers.get(project_id)
            if not subs:
                return
            self._subscribers[project_id] = [(lp, q) for lp, q in subs if q is not queue]
            if not self._subscribers[project_id]:
                self._subscribers.pop(project_id, None)
