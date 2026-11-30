"""Operational Heartbeat Watchdog & Worker Health State Machine (Stage 0.6.25 — Workstream C).

Tracks per-worker health using monotonic time (`time.monotonic()`), detects delayed
and missing heartbeats in a background monitoring thread, transitions worker health
through explicit states, and supports deterministic synchronous evaluation as well as
clean thread teardown.
"""

from __future__ import annotations

import dataclasses
import datetime
import enum
import threading
import time
from typing import Any, Callable, Dict, List, Optional


class WorkerHealthState(str, enum.Enum):
    """Per-worker operational health state machine."""

    HEALTHY = "HEALTHY"
    DELAYED = "DELAYED"
    SUSPECTED_UNAVAILABLE = "SUSPECTED_UNAVAILABLE"
    DISCONNECTED = "DISCONNECTED"
    RECONNECTED = "RECONNECTED"
    STATE_UNKNOWN = "STATE_UNKNOWN"


@dataclasses.dataclass
class WatchdogConfig:
    """Configurable thresholds for worker heartbeat monitoring."""

    heartbeat_interval_seconds: float = 0.5
    delayed_after_seconds: float = 1.5
    suspected_unavailable_after_seconds: float = 3.0
    disconnected_after_seconds: float = 5.0
    poll_interval_seconds: float = 0.15


@dataclasses.dataclass
class WorkerHealthRecord:
    """Live tracked state for a single worker process."""

    worker_id: str
    health_state: WorkerHealthState
    last_heartbeat_mono: float
    last_heartbeat_wall: float
    missed_heartbeats: int = 0
    heartbeat_count: int = 0
    reconnection_count: int = 0
    active_task_id: Optional[str] = None
    active_dispatch_id: Optional[str] = None
    worker_reported_state: str = "IDLE"
    last_reason: str = "Worker registered"
    state_changed_at: str = dataclasses.field(
        default_factory=lambda: datetime.datetime.now(datetime.timezone.utc).isoformat()
    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "worker_id": self.worker_id,
            "health_state": self.health_state.value,
            "last_heartbeat_mono": self.last_heartbeat_mono,
            "last_heartbeat_wall": self.last_heartbeat_wall,
            "missed_heartbeats": self.missed_heartbeats,
            "heartbeat_count": self.heartbeat_count,
            "reconnection_count": self.reconnection_count,
            "active_task_id": self.active_task_id,
            "active_dispatch_id": self.active_dispatch_id,
            "worker_reported_state": self.worker_reported_state,
            "last_reason": self.last_reason,
            "state_changed_at": self.state_changed_at,
        }


HealthChangeCallback = Callable[
    [WorkerHealthRecord, Optional[WorkerHealthState], WorkerHealthState, str], None
]


class HeartbeatWatchdog:
    """Background daemon watchdog monitoring per-worker heartbeat liveness."""

    def __init__(
        self,
        config: Optional[WatchdogConfig] = None,
        on_state_change: Optional[HealthChangeCallback] = None,
    ) -> None:
        self.config = config or WatchdogConfig()
        self._on_state_change = on_state_change
        self._lock = threading.Lock()
        self._workers: dict[str, WorkerHealthRecord] = {}
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    @property
    def is_running(self) -> bool:
        t = self._thread
        return t is not None and t.is_alive()

    def start(self) -> None:
        """Starts the background watchdog thread if not already running."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run_loop,
                name="aeo-heartbeat-watchdog",
                daemon=True,
            )
            self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        """Signals the background thread to exit and waits for clean termination."""
        self._stop_event.set()
        t = self._thread
        if t is not None and t.is_alive():
            t.join(timeout=timeout)
        self._thread = None

    def register_worker(
        self,
        worker_id: str,
        *,
        active_task_id: Optional[str] = None,
        active_dispatch_id: Optional[str] = None,
        now_mono: Optional[float] = None,
        now_wall: Optional[float] = None,
    ) -> WorkerHealthRecord:
        """Registers a new worker connection or transitions a previously lost worker to RECONNECTED."""
        mono = time.monotonic() if now_mono is None else now_mono
        wall = time.time() if now_wall is None else now_wall
        callbacks: list[tuple[WorkerHealthRecord, Optional[WorkerHealthState], WorkerHealthState, str]] = []

        with self._lock:
            existing = self._workers.get(worker_id)
            if existing is None:
                rec = WorkerHealthRecord(
                    worker_id=worker_id,
                    health_state=WorkerHealthState.HEALTHY,
                    last_heartbeat_mono=mono,
                    last_heartbeat_wall=wall,
                    active_task_id=active_task_id,
                    active_dispatch_id=active_dispatch_id,
                    last_reason="Worker registered over IPC",
                )
                self._workers[worker_id] = rec
                callbacks.append((dataclasses.replace(rec), None, WorkerHealthState.HEALTHY, rec.last_reason))
            else:
                old_state = existing.health_state
                if old_state in {
                    WorkerHealthState.DELAYED,
                    WorkerHealthState.SUSPECTED_UNAVAILABLE,
                    WorkerHealthState.DISCONNECTED,
                    WorkerHealthState.STATE_UNKNOWN,
                }:
                    new_state = WorkerHealthState.RECONNECTED
                    existing.reconnection_count += 1
                    reason = f"Worker {worker_id} reconnected after {old_state.value}"
                else:
                    new_state = WorkerHealthState.HEALTHY
                    reason = f"Worker {worker_id} re-registered"
                existing.health_state = new_state
                existing.last_heartbeat_mono = mono
                existing.last_heartbeat_wall = wall
                existing.missed_heartbeats = 0
                if active_task_id is not None:
                    existing.active_task_id = active_task_id
                if active_dispatch_id is not None:
                    existing.active_dispatch_id = active_dispatch_id
                existing.last_reason = reason
                existing.state_changed_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
                rec = dataclasses.replace(existing)
                if new_state != old_state:
                    callbacks.append((rec, old_state, new_state, reason))

        self._emit_callbacks(callbacks)
        return rec

    def record_heartbeat(
        self,
        worker_id: str,
        *,
        active_task_id: Optional[str] = None,
        active_dispatch_id: Optional[str] = None,
        worker_reported_state: str = "IDLE",
        now_mono: Optional[float] = None,
        now_wall: Optional[float] = None,
    ) -> WorkerHealthRecord:
        """Records a valid worker heartbeat, resetting liveness timers."""
        mono = time.monotonic() if now_mono is None else now_mono
        wall = time.time() if now_wall is None else now_wall
        callbacks: list[tuple[WorkerHealthRecord, Optional[WorkerHealthState], WorkerHealthState, str]] = []

        with self._lock:
            rec = self._workers.get(worker_id)
            if rec is None:
                rec = WorkerHealthRecord(
                    worker_id=worker_id,
                    health_state=WorkerHealthState.HEALTHY,
                    last_heartbeat_mono=mono,
                    last_heartbeat_wall=wall,
                    heartbeat_count=1,
                    active_task_id=active_task_id,
                    active_dispatch_id=active_dispatch_id,
                    worker_reported_state=worker_reported_state,
                    last_reason="Heartbeat received",
                )
                self._workers[worker_id] = rec
                callbacks.append((dataclasses.replace(rec), None, WorkerHealthState.HEALTHY, rec.last_reason))
            else:
                old_state = rec.health_state
                rec.last_heartbeat_mono = mono
                rec.last_heartbeat_wall = wall
                rec.missed_heartbeats = 0
                rec.heartbeat_count += 1
                rec.active_task_id = active_task_id
                rec.active_dispatch_id = active_dispatch_id
                rec.worker_reported_state = worker_reported_state

                if old_state in {
                    WorkerHealthState.DELAYED,
                    WorkerHealthState.SUSPECTED_UNAVAILABLE,
                    WorkerHealthState.DISCONNECTED,
                    WorkerHealthState.STATE_UNKNOWN,
                }:
                    new_state = WorkerHealthState.RECONNECTED
                    rec.reconnection_count += 1
                    reason = f"Heartbeat resumed after {old_state.value}"
                elif old_state == WorkerHealthState.RECONNECTED:
                    new_state = WorkerHealthState.HEALTHY
                    reason = "Healthy heartbeat cadence stabilized"
                else:
                    new_state = WorkerHealthState.HEALTHY
                    reason = "Heartbeat received"

                rec.health_state = new_state
                if new_state != old_state:
                    rec.last_reason = reason
                    rec.state_changed_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
                    callbacks.append((dataclasses.replace(rec), old_state, new_state, reason))
                rec = dataclasses.replace(rec)

        self._emit_callbacks(callbacks)
        return rec

    def mark_disconnected(
        self, worker_id: str, reason: str = "Worker transport disconnected"
    ) -> Optional[WorkerHealthRecord]:
        return self._force_state(worker_id, WorkerHealthState.DISCONNECTED, reason)

    def mark_state_unknown(
        self, worker_id: str, reason: str = "Worker execution state unknown"
    ) -> Optional[WorkerHealthRecord]:
        return self._force_state(worker_id, WorkerHealthState.STATE_UNKNOWN, reason)

    def mark_reconciled(
        self, worker_id: str, reason: str = "Worker state reconciled"
    ) -> Optional[WorkerHealthRecord]:
        return self._force_state(worker_id, WorkerHealthState.HEALTHY, reason)

    def _force_state(
        self, worker_id: str, target_state: WorkerHealthState, reason: str
    ) -> Optional[WorkerHealthRecord]:
        callbacks: list[tuple[WorkerHealthRecord, Optional[WorkerHealthState], WorkerHealthState, str]] = []
        with self._lock:
            rec = self._workers.get(worker_id)
            if rec is None:
                return None
            old_state = rec.health_state
            rec.health_state = target_state
            rec.last_reason = reason
            rec.state_changed_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
            snap = dataclasses.replace(rec)
            if target_state != old_state:
                callbacks.append((snap, old_state, target_state, reason))
        self._emit_callbacks(callbacks)
        return snap

    def evaluate_once(self, now_mono: Optional[float] = None) -> list[WorkerHealthRecord]:
        """Evaluates all registered workers against heartbeat silence thresholds."""
        mono = time.monotonic() if now_mono is None else now_mono
        callbacks: list[tuple[WorkerHealthRecord, Optional[WorkerHealthState], WorkerHealthState, str]] = []
        snapshots: list[WorkerHealthRecord] = []

        interval = max(self.config.heartbeat_interval_seconds, 0.05)

        with self._lock:
            for rec in self._workers.values():
                elapsed = max(0.0, mono - rec.last_heartbeat_mono)
                missed = int(elapsed // interval)
                rec.missed_heartbeats = missed
                old_state = rec.health_state

                if old_state in {WorkerHealthState.DISCONNECTED, WorkerHealthState.STATE_UNKNOWN}:
                    snapshots.append(dataclasses.replace(rec))
                    continue

                target_state = old_state
                reason = rec.last_reason
                if elapsed >= self.config.disconnected_after_seconds:
                    target_state = WorkerHealthState.DISCONNECTED
                    reason = (
                        f"No heartbeat for {elapsed:.2f}s >= "
                        f"{self.config.disconnected_after_seconds:.2f}s "
                        f"(DISCONNECTED; heartbeat silence only, process death not inferred)"
                    )
                elif elapsed >= self.config.suspected_unavailable_after_seconds:
                    target_state = WorkerHealthState.SUSPECTED_UNAVAILABLE
                    reason = (
                        f"No heartbeat for {elapsed:.2f}s >= "
                        f"{self.config.suspected_unavailable_after_seconds:.2f}s (SUSPECTED_UNAVAILABLE)"
                    )
                elif elapsed >= self.config.delayed_after_seconds:
                    target_state = WorkerHealthState.DELAYED
                    reason = (
                        f"Heartbeat delayed {elapsed:.2f}s >= "
                        f"{self.config.delayed_after_seconds:.2f}s (DELAYED)"
                    )

                if target_state != old_state:
                    rec.health_state = target_state
                    rec.last_reason = reason
                    rec.state_changed_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
                    callbacks.append((dataclasses.replace(rec), old_state, target_state, reason))

                snapshots.append(dataclasses.replace(rec))

        self._emit_callbacks(callbacks)
        return snapshots

    def get_worker_health(self, worker_id: str) -> Optional[WorkerHealthRecord]:
        with self._lock:
            rec = self._workers.get(worker_id)
            return dataclasses.replace(rec) if rec else None

    def get_all_worker_health(self) -> dict[str, WorkerHealthRecord]:
        with self._lock:
            return {wid: dataclasses.replace(rec) for wid, rec in self._workers.items()}

    def _emit_callbacks(
        self,
        callbacks: list[tuple[WorkerHealthRecord, Optional[WorkerHealthState], WorkerHealthState, str]],
    ) -> None:
        if not self._on_state_change or not callbacks:
            return
        for rec, old_state, new_state, reason in callbacks:
            try:
                self._on_state_change(rec, old_state, new_state, reason)
            except Exception:
                pass

    def _run_loop(self) -> None:
        while not self._stop_event.wait(self.config.poll_interval_seconds):
            self.evaluate_once()
