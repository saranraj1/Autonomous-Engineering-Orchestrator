"""Control-Plane Durable Task Lifecycle Engine (Stage 0.6.22 - 0.6.25).

Implements the persistent lifecycle:
  CREATED -> QUEUED -> DISPATCHED -> RUNNING -> RESULT_RECEIVED -> VALIDATING -> COMPLETED / FAILED / BLOCKED / CANCELLED / OUTCOME_UNKNOWN / CANCELLING / CANCEL_OUTCOME_UNKNOWN
with transactional SQLite persistence, crash recovery, durable attempt & cancellation
tracking, result idempotency/conflict enforcement, artifact transfer state,
worker health state, and unified operational event audit history.
"""

from __future__ import annotations

import datetime
import enum
import json
import sqlite3
import time
import uuid
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional, Set

from src.bridge.fault_injection import FaultCheckpoint, FaultInjector, PersistenceFaultCheckpoint
from src.persistence.durability import (
    apply_sqlite_durability,
    check_sqlite_integrity,
    checkpoint_wal,
    inspect_sqlite_pragmas,
    validate_existing_schema,
)
from src.verification.provenance import (
    ProvenanceChainStore,
    ProvenanceEntityType,
    ensure_provenance_schema,
)


def utc_now_iso() -> str:
    """Returns current UTC timestamp in ISO 8601 format."""
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


class ControlPlaneTaskStatus(str, enum.Enum):
    """The explicit lifecycle states for Control Plane tasks."""
    CREATED = "CREATED"
    QUEUED = "QUEUED"
    DISPATCHED = "DISPATCHED"
    RUNNING = "RUNNING"
    CANCELLING = "CANCELLING"
    RESULT_RECEIVED = "RESULT_RECEIVED"
    VALIDATING = "VALIDATING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    BLOCKED = "BLOCKED"
    CANCELLED = "CANCELLED"
    CANCEL_OUTCOME_UNKNOWN = "CANCEL_OUTCOME_UNKNOWN"
    OUTCOME_UNKNOWN = "OUTCOME_UNKNOWN"  # Stage 0.6.23: Explicit crash reconciliation state


class AttemptStatus(str, enum.Enum):
    """Operational status of an individual execution attempt."""
    INTENT_PERSISTED = "INTENT_PERSISTED"              # Intent persisted BEFORE socket send
    TRANSMISSION_ATTEMPTED = "TRANSMISSION_ATTEMPTED"  # Socket send about to happen / ambiguous wire state
    TRANSMITTED = "TRANSMITTED"                        # Transmitted cleanly over wire
    DISPATCHED = "DISPATCHED"                          # Legacy alias for transmitted
    WORKER_ACCEPTED = "WORKER_ACCEPTED"                # Explicit worker acceptance
    ACKNOWLEDGED = "ACKNOWLEDGED"                      # Worker acknowledged receipt (TASK_ACCEPTED)
    PROGRESS_REPORTED = "PROGRESS_REPORTED"            # Intermediate execution progress
    RESULT_RECEIVED = "RESULT_RECEIVED"                # Result received, awaiting validation/commit
    COMPLETED = "COMPLETED"                            # Validation passed, result committed
    FAILED = "FAILED"                                  # Execution or validation failed
    REJECTED = "REJECTED"                              # Worker rejected conflicting/stale dispatch
    CANCEL_REQUESTED = "CANCEL_REQUESTED"              # Cancellation persisted on CP
    CANCEL_DELIVERED = "CANCEL_DELIVERED"              # TASK_CANCEL written to IPC socket
    CANCEL_ACKNOWLEDGED = "CANCEL_ACKNOWLEDGED"        # TASK_CANCEL_ACK received from worker
    CANCELLED = "CANCELLED"                            # Cancellation explicitly confirmed (TASK_CANCELLED)
    CANCEL_OUTCOME_UNKNOWN = "CANCEL_OUTCOME_UNKNOWN"  # Disconnect/crash before worker confirm
    OUTCOME_UNKNOWN = "OUTCOME_UNKNOWN"                # Crash boundary with uncertain execution outcome


# Explicit state transition map
LEGAL_LIFECYCLE_TRANSITIONS: dict[ControlPlaneTaskStatus, set[ControlPlaneTaskStatus]] = {
    ControlPlaneTaskStatus.CREATED: {
        ControlPlaneTaskStatus.QUEUED,
        ControlPlaneTaskStatus.CANCELLED,
    },
    ControlPlaneTaskStatus.QUEUED: {
        ControlPlaneTaskStatus.DISPATCHED,
        ControlPlaneTaskStatus.CANCELLED,
        ControlPlaneTaskStatus.OUTCOME_UNKNOWN,
    },
    ControlPlaneTaskStatus.DISPATCHED: {
        ControlPlaneTaskStatus.RUNNING,
        ControlPlaneTaskStatus.CANCELLING,
        ControlPlaneTaskStatus.RESULT_RECEIVED,
        ControlPlaneTaskStatus.FAILED,
        ControlPlaneTaskStatus.BLOCKED,
        ControlPlaneTaskStatus.CANCELLED,
        ControlPlaneTaskStatus.CANCEL_OUTCOME_UNKNOWN,
        ControlPlaneTaskStatus.OUTCOME_UNKNOWN,
    },
    ControlPlaneTaskStatus.RUNNING: {
        ControlPlaneTaskStatus.CANCELLING,
        ControlPlaneTaskStatus.RESULT_RECEIVED,
        ControlPlaneTaskStatus.FAILED,
        ControlPlaneTaskStatus.BLOCKED,
        ControlPlaneTaskStatus.CANCELLED,
        ControlPlaneTaskStatus.CANCEL_OUTCOME_UNKNOWN,
        ControlPlaneTaskStatus.OUTCOME_UNKNOWN,
    },
    ControlPlaneTaskStatus.CANCELLING: {
        ControlPlaneTaskStatus.CANCELLED,
        ControlPlaneTaskStatus.CANCEL_OUTCOME_UNKNOWN,
        ControlPlaneTaskStatus.RESULT_RECEIVED,
        ControlPlaneTaskStatus.VALIDATING,
        ControlPlaneTaskStatus.COMPLETED,
        ControlPlaneTaskStatus.FAILED,
        ControlPlaneTaskStatus.BLOCKED,
        ControlPlaneTaskStatus.OUTCOME_UNKNOWN,
    },
    ControlPlaneTaskStatus.RESULT_RECEIVED: {
        ControlPlaneTaskStatus.VALIDATING,
        ControlPlaneTaskStatus.FAILED,
        ControlPlaneTaskStatus.BLOCKED,
        ControlPlaneTaskStatus.OUTCOME_UNKNOWN,
    },
    ControlPlaneTaskStatus.VALIDATING: {
        ControlPlaneTaskStatus.COMPLETED,
        ControlPlaneTaskStatus.FAILED,
        ControlPlaneTaskStatus.BLOCKED,
        ControlPlaneTaskStatus.OUTCOME_UNKNOWN,
    },
    ControlPlaneTaskStatus.COMPLETED: set(),  # Terminal state
    ControlPlaneTaskStatus.FAILED: {
        ControlPlaneTaskStatus.QUEUED,  # Retry allowed
    },
    ControlPlaneTaskStatus.BLOCKED: {
        ControlPlaneTaskStatus.QUEUED,  # Unblocked/retried
        ControlPlaneTaskStatus.CANCELLED,
    },
    ControlPlaneTaskStatus.CANCELLED: set(),  # Terminal state
    ControlPlaneTaskStatus.CANCEL_OUTCOME_UNKNOWN: {
        ControlPlaneTaskStatus.CANCELLED,
        ControlPlaneTaskStatus.COMPLETED,
        ControlPlaneTaskStatus.RESULT_RECEIVED,
        ControlPlaneTaskStatus.VALIDATING,
        ControlPlaneTaskStatus.FAILED,
        ControlPlaneTaskStatus.QUEUED,
        ControlPlaneTaskStatus.BLOCKED,
        ControlPlaneTaskStatus.OUTCOME_UNKNOWN,
    },
    ControlPlaneTaskStatus.OUTCOME_UNKNOWN: {
        ControlPlaneTaskStatus.QUEUED,  # Re-queued under explicit retry policy
        ControlPlaneTaskStatus.BLOCKED,  # Held for operator review
        ControlPlaneTaskStatus.RUNNING,  # Reconciled with live worker still running attempt
        ControlPlaneTaskStatus.RESULT_RECEIVED,
        ControlPlaneTaskStatus.VALIDATING,
        ControlPlaneTaskStatus.COMPLETED,
        ControlPlaneTaskStatus.FAILED,
        ControlPlaneTaskStatus.CANCELLED,
        ControlPlaneTaskStatus.CANCEL_OUTCOME_UNKNOWN,
    },
}


# States considered in-flight / transient that require recovery if host restarts
TRANSIENT_STATES = {
    ControlPlaneTaskStatus.DISPATCHED,
    ControlPlaneTaskStatus.RUNNING,
    ControlPlaneTaskStatus.CANCELLING,
    ControlPlaneTaskStatus.RESULT_RECEIVED,
    ControlPlaneTaskStatus.VALIDATING,
}


class InvalidLifecycleTransitionError(Exception):
    """Raised when an illegal lifecycle transition is attempted."""

    def __init__(
        self,
        task_id: str,
        current_status: ControlPlaneTaskStatus,
        target_status: ControlPlaneTaskStatus,
    ):
        self.task_id = task_id
        self.current_status = current_status
        self.target_status = target_status
        allowed = [s.value for s in LEGAL_LIFECYCLE_TRANSITIONS.get(current_status, set())]
        super().__init__(
            f"Invalid lifecycle transition for task '{task_id}': "
            f"cannot transition from {current_status.value} to {target_status.value}. "
            f"Permitted transitions from {current_status.value}: {allowed}"
        )


@dataclass
class ControlPlaneTask:
    """Represents an engineering task in the durable control-plane lifecycle."""

    task_id: str
    objective: str
    status: ControlPlaneTaskStatus
    attempt_count: int = 0
    max_attempts: int = 3
    metadata: dict[str, Any] = field(default_factory=dict)
    result_reference: Optional[str] = None
    error_message: Optional[str] = None
    blocker_reason: Optional[str] = None
    is_recovered: bool = False
    recovery_count: int = 0
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)


@dataclass
class TaskAttempt:
    """Represents an individual execution attempt with durable binding."""

    attempt_id: str
    task_id: str
    attempt_number: int
    worker_id: str
    dispatch_id: str
    stream_id: int
    status: AttemptStatus
    dispatched_at: str
    acknowledged_at: Optional[str] = None
    completed_at: Optional[str] = None
    result_reference: Optional[str] = None
    error_message: Optional[str] = None
    dispatch_digest: str = ""
    created_at: str = ""
    cancel_request_id: Optional[str] = None


@dataclass
class LifecycleEvent:
    """Immutable audit record of a task state transition."""

    event_id: str
    task_id: str
    from_status: Optional[ControlPlaneTaskStatus]
    to_status: ControlPlaneTaskStatus
    attempt_number: int
    reason: str
    details: dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=utc_now_iso)


@dataclass
class RecoveryRecord:
    """Information about an interrupted task recovered during startup."""

    task_id: str
    interrupted_status: ControlPlaneTaskStatus
    new_status: ControlPlaneTaskStatus
    attempt_count: int
    recovery_count: int
    action_taken: str
    attempt_id: Optional[str] = None
    dispatch_id: Optional[str] = None
    attempt_status: Optional[AttemptStatus] = None


@dataclass
class CancellationRecord:
    """Durable state record for a task cancellation request."""

    cancel_request_id: str
    task_id: str
    attempt_id: str
    attempt_number: int
    dispatch_id: str
    worker_id: str
    status: str
    reason: str
    requested_at: str
    delivered_at: Optional[str] = None
    acknowledged_at: Optional[str] = None
    completed_at: Optional[str] = None
    outcome_detail: Optional[str] = None


@dataclass
class ResultIngestionDecision:
    """Outcome of durable result ingestion and idempotency/conflict enforcement."""

    decision: str  # ACCEPTED, DUPLICATE_IDEMPOTENT, CONFLICTING_RESULT, STALE_ATTEMPT, REJECTED_ALREADY_CANCELLED, ACCEPTED_CANCEL_RACE_COMPLETED
    result_id: str
    task_id: str
    attempt_number: int
    dispatch_id: str
    result_digest: str
    conflict_detected: bool = False
    conflict_reason: Optional[str] = None
    existing_result_digest: Optional[str] = None


@dataclass
class OperationalEventRecord:
    """Structured operational event tied to task/attempt/dispatch/worker identities."""

    event_id: str
    category: str
    event_type: str
    summary: str
    task_id: Optional[str] = None
    attempt_number: Optional[int] = None
    dispatch_id: Optional[str] = None
    worker_id: Optional[str] = None
    cancel_request_id: Optional[str] = None
    details: dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=utc_now_iso)


class TaskLifecycleStore:
    """Durable SQLite storage and state-machine coordinator for tasks and attempts."""

    def __init__(
        self,
        db_conn: sqlite3.Connection,
        *,
        fault_injector: Optional[FaultInjector] = None,
        metrics: Optional[Any] = None,
        verify_existing_schema: bool = True,
    ):
        self._conn = db_conn
        self._conn.row_factory = sqlite3.Row
        self._fault_injector = fault_injector
        self._metrics = metrics
        db_list = self._conn.execute("PRAGMA database_list;").fetchall()
        main_file = str(db_list[0][2]) if db_list else ""
        self._is_memory = not bool(main_file)
        apply_sqlite_durability(self._conn, is_memory=self._is_memory)
        check_sqlite_integrity(self._conn)
        self._init_schema(verify_existing=verify_existing_schema)
        self.provenance = ProvenanceChainStore(self._conn)
        if main_file:
            self.provenance.migrate_historical_records()

    def verify_integrity(self) -> None:
        check_sqlite_integrity(self._conn)

    def checkpoint_wal(self, mode: str = "TRUNCATE") -> tuple[int, int, int]:
        if self._fault_injector is not None:
            self._fault_injector.maybe_trigger(PersistenceFaultCheckpoint.WAL_CHECKPOINT, {"store": "TaskLifecycleStore"})
        return checkpoint_wal(self._conn, mode=mode)

    def get_durability_status(self) -> Dict[str, Any]:
        return inspect_sqlite_pragmas(self._conn)

    def _fire_persistence_checkpoint(self, checkpoint: FaultCheckpoint | PersistenceFaultCheckpoint, ctx: Dict[str, Any]) -> None:
        if self._fault_injector is not None:
            self._fault_injector.maybe_trigger(checkpoint, ctx)

    def _record_db_tx_latency(self, operation: str, started_ns: int) -> None:
        if self._metrics is not None:
            elapsed_ms = (time.monotonic_ns() - started_ns) / 1_000_000.0
            self._metrics.observe("cp_db_transaction_duration_ms", elapsed_ms, labels={"operation": operation})

    def _init_schema(self, *, verify_existing: bool = True) -> None:
        """Initializes tables for tasks, attempts, cancellation, results, health, transfers, sessions, provenance, and events."""
        preexisting_tables = {
            str(r[0])
            for r in self._conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        if verify_existing and preexisting_tables:
            validate_existing_schema(
                self._conn,
                expected_tables={
                    "control_plane_tasks": {"task_id", "objective", "status", "attempt_count", "created_at", "updated_at"},
                    "task_attempts": {"attempt_id", "task_id", "attempt_number", "worker_id", "dispatch_id", "status"},
                    "task_results": {"result_id", "task_id", "attempt_number", "dispatch_id", "validation_status"},
                },
            )
        with self._conn:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS control_plane_tasks (
                    task_id TEXT PRIMARY KEY,
                    objective TEXT NOT NULL,
                    status TEXT NOT NULL,
                    attempt_count INTEGER NOT NULL DEFAULT 0,
                    max_attempts INTEGER NOT NULL DEFAULT 3,
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    result_reference TEXT,
                    error_message TEXT,
                    blocker_reason TEXT,
                    is_recovered INTEGER NOT NULL DEFAULT 0,
                    recovery_count INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS task_attempts (
                    attempt_id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL,
                    attempt_number INTEGER NOT NULL,
                    worker_id TEXT NOT NULL,
                    dispatch_id TEXT NOT NULL UNIQUE,
                    stream_id INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    dispatched_at TEXT NOT NULL,
                    acknowledged_at TEXT,
                    completed_at TEXT,
                    result_reference TEXT,
                    error_message TEXT,
                    dispatch_digest TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL DEFAULT '',
                    cancel_request_id TEXT,
                    FOREIGN KEY (task_id) REFERENCES control_plane_tasks(task_id) ON DELETE CASCADE
                )
                """
            )
            # Safe schema evolution if opening an existing pre-0.6.25 SQLite file
            existing_cols = {
                row["name"]
                for row in self._conn.execute("PRAGMA table_info(task_attempts)").fetchall()
            }
            if "dispatch_digest" not in existing_cols:
                self._conn.execute(
                    "ALTER TABLE task_attempts ADD COLUMN dispatch_digest TEXT NOT NULL DEFAULT ''"
                )
            if "created_at" not in existing_cols:
                self._conn.execute(
                    "ALTER TABLE task_attempts ADD COLUMN created_at TEXT NOT NULL DEFAULT ''"
                )
            if "cancel_request_id" not in existing_cols:
                self._conn.execute(
                    "ALTER TABLE task_attempts ADD COLUMN cancel_request_id TEXT"
                )

            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS task_lifecycle_events (
                    event_id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL,
                    from_status TEXT,
                    to_status TEXT NOT NULL,
                    attempt_number INTEGER NOT NULL,
                    reason TEXT NOT NULL,
                    details_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (task_id) REFERENCES control_plane_tasks(task_id) ON DELETE CASCADE
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS cancellation_requests (
                    cancel_request_id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL,
                    attempt_id TEXT NOT NULL,
                    attempt_number INTEGER NOT NULL,
                    dispatch_id TEXT NOT NULL,
                    worker_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    requested_at TEXT NOT NULL,
                    delivered_at TEXT,
                    acknowledged_at TEXT,
                    completed_at TEXT,
                    outcome_detail TEXT,
                    FOREIGN KEY (task_id) REFERENCES control_plane_tasks(task_id) ON DELETE CASCADE
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS task_results (
                    result_id TEXT NOT NULL,
                    task_id TEXT NOT NULL,
                    attempt_number INTEGER NOT NULL,
                    dispatch_id TEXT NOT NULL,
                    worker_id TEXT NOT NULL,
                    result_digest TEXT NOT NULL,
                    status TEXT NOT NULL,
                    exit_code INTEGER NOT NULL,
                    validation_status TEXT NOT NULL DEFAULT 'RECEIVED',
                    conflict_detected INTEGER NOT NULL DEFAULT 0,
                    conflict_reason TEXT,
                    payload_json TEXT NOT NULL,
                    received_at TEXT NOT NULL,
                    PRIMARY KEY (task_id, attempt_number, dispatch_id),
                    UNIQUE (result_id),
                    FOREIGN KEY (task_id) REFERENCES control_plane_tasks(task_id) ON DELETE CASCADE
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS task_result_conflicts (
                    conflict_id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL,
                    attempt_number INTEGER NOT NULL,
                    dispatch_id TEXT NOT NULL,
                    existing_result_id TEXT NOT NULL,
                    incoming_result_id TEXT NOT NULL,
                    existing_digest TEXT NOT NULL,
                    incoming_digest TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    incoming_payload_json TEXT NOT NULL,
                    detected_at TEXT NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS worker_health (
                    worker_id TEXT PRIMARY KEY,
                    health_state TEXT NOT NULL,
                    last_heartbeat_at REAL,
                    last_heartbeat_mono REAL,
                    missed_heartbeats INTEGER NOT NULL DEFAULT 0,
                    active_task_id TEXT,
                    active_dispatch_id TEXT,
                    state_changed_at TEXT NOT NULL,
                    details_json TEXT NOT NULL DEFAULT '{}'
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS artifact_transfers (
                    transfer_id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL,
                    attempt_number INTEGER NOT NULL,
                    dispatch_id TEXT NOT NULL,
                    artifact_id TEXT NOT NULL,
                    relative_path TEXT NOT NULL,
                    expected_sha256 TEXT NOT NULL,
                    expected_length INTEGER NOT NULL,
                    total_chunks INTEGER NOT NULL,
                    received_chunks INTEGER NOT NULL DEFAULT 0,
                    received_chunk_indices_json TEXT NOT NULL DEFAULT '[]',
                    bytes_written INTEGER NOT NULL DEFAULT 0,
                    temp_path TEXT NOT NULL,
                    committed_path TEXT,
                    status TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE (task_id, attempt_number, dispatch_id, artifact_id)
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS operational_events (
                    event_id TEXT PRIMARY KEY,
                    category TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    task_id TEXT,
                    attempt_number INTEGER,
                    dispatch_id TEXT,
                    worker_id TEXT,
                    cancel_request_id TEXT,
                    summary TEXT NOT NULL,
                    details_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL
                )
                """
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_cptasks_status ON control_plane_tasks(status);"
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_attempts_task_id ON task_attempts(task_id);"
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_lfevents_task_id ON task_lifecycle_events(task_id);"
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_cancel_task_id ON cancellation_requests(task_id);"
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_opevents_task_id ON operational_events(task_id);"
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS ipc_sessions (
                    session_id TEXT PRIMARY KEY,
                    worker_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    state TEXT NOT NULL,
                    capability_id TEXT NOT NULL,
                    epoch INTEGER NOT NULL DEFAULT 1,
                    parent_session_id TEXT,
                    claimed_pid INTEGER,
                    authenticated INTEGER NOT NULL DEFAULT 1,
                    issued_at_iso TEXT NOT NULL,
                    expires_at_epoch REAL NOT NULL,
                    invalidated_reason TEXT,
                    authorized_dispatch_ids_json TEXT NOT NULL DEFAULT '[]',
                    updated_at TEXT NOT NULL
                )
                """
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_ipc_sessions_worker ON ipc_sessions(worker_id);"
            )
            ensure_provenance_schema(self._conn)

    def create_task(
        self,
        objective: str,
        metadata: Optional[dict[str, Any]] = None,
        max_attempts: int = 3,
        task_id: Optional[str] = None,
    ) -> ControlPlaneTask:
        """Creates a new task in the CREATED state and logs the initial event."""
        t0_ns = time.monotonic_ns()
        tid = task_id or f"task_{uuid.uuid4().hex[:12]}"
        now = utc_now_iso()
        meta = metadata or {}
        task = ControlPlaneTask(
            task_id=tid,
            objective=objective,
            status=ControlPlaneTaskStatus.CREATED,
            attempt_count=0,
            max_attempts=max_attempts,
            metadata=meta,
            created_at=now,
            updated_at=now,
        )

        event = LifecycleEvent(
            event_id=f"evt_{uuid.uuid4().hex[:12]}",
            task_id=tid,
            from_status=None,
            to_status=ControlPlaneTaskStatus.CREATED,
            attempt_number=0,
            reason="Task registered in control plane",
            details=meta,
            created_at=now,
        )

        self._fire_persistence_checkpoint(PersistenceFaultCheckpoint.TRANSACTION_BEGIN, {"op": "create_task", "task_id": tid})
        with self._conn:
            self._fire_persistence_checkpoint(PersistenceFaultCheckpoint.BEFORE_CRITICAL_INSERT, {"op": "create_task", "task_id": tid})
            self._conn.execute(
                """
                INSERT INTO control_plane_tasks (
                    task_id, objective, status, attempt_count, max_attempts,
                    metadata_json, result_reference, error_message, blocker_reason,
                    is_recovered, recovery_count, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    task.task_id,
                    task.objective,
                    task.status.value,
                    task.attempt_count,
                    task.max_attempts,
                    json.dumps(task.metadata),
                    task.result_reference,
                    task.error_message,
                    task.blocker_reason,
                    1 if task.is_recovered else 0,
                    task.recovery_count,
                    task.created_at,
                    task.updated_at,
                ),
            )
            self._fire_persistence_checkpoint(PersistenceFaultCheckpoint.AFTER_CRITICAL_INSERT, {"op": "create_task", "task_id": tid})
            self._conn.execute(
                """
                INSERT INTO task_lifecycle_events (
                    event_id, task_id, from_status, to_status, attempt_number,
                    reason, details_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.event_id,
                    event.task_id,
                    None,
                    event.to_status.value,
                    event.attempt_number,
                    event.reason,
                    json.dumps(event.details),
                    event.created_at,
                ),
            )
            self._fire_persistence_checkpoint(PersistenceFaultCheckpoint.BEFORE_COMMIT, {"op": "create_task", "task_id": tid})
        self._fire_persistence_checkpoint(PersistenceFaultCheckpoint.AFTER_COMMIT, {"op": "create_task", "task_id": tid})
        self._record_db_tx_latency("create_task", t0_ns)
        return task

    def get_task(self, task_id: str) -> Optional[ControlPlaneTask]:
        """Retrieves a task by ID."""
        cursor = self._conn.execute(
            """
            SELECT task_id, objective, status, attempt_count, max_attempts,
                   metadata_json, result_reference, error_message, blocker_reason,
                   is_recovered, recovery_count, created_at, updated_at
            FROM control_plane_tasks WHERE task_id = ?
            """,
            (task_id,),
        )
        row = cursor.fetchone()
        if not row:
            return None
        return self._row_to_task(row)

    def list_tasks(
        self, status: Optional[ControlPlaneTaskStatus] = None
    ) -> list[ControlPlaneTask]:
        """Lists tasks, optionally filtering by status."""
        if status:
            cursor = self._conn.execute(
                """
                SELECT task_id, objective, status, attempt_count, max_attempts,
                       metadata_json, result_reference, error_message, blocker_reason,
                       is_recovered, recovery_count, created_at, updated_at
                FROM control_plane_tasks WHERE status = ? ORDER BY created_at ASC
                """,
                (status.value,),
            )
        else:
            cursor = self._conn.execute(
                """
                SELECT task_id, objective, status, attempt_count, max_attempts,
                       metadata_json, result_reference, error_message, blocker_reason,
                       is_recovered, recovery_count, created_at, updated_at
                FROM control_plane_tasks ORDER BY created_at ASC
                """
            )
        return [self._row_to_task(row) for row in cursor.fetchall()]

    def transition_task(
        self,
        task_id: str,
        target_status: ControlPlaneTaskStatus,
        reason: str = "",
        details: Optional[dict[str, Any]] = None,
        error_message: Optional[str] = None,
        blocker_reason: Optional[str] = None,
        result_reference: Optional[str] = None,
    ) -> ControlPlaneTask:
        """Validates and applies a state transition transactionally."""
        task = self.get_task(task_id)
        if not task:
            raise KeyError(f"Task '{task_id}' not found.")

        current_status = task.status
        allowed = LEGAL_LIFECYCLE_TRANSITIONS.get(current_status, set())
        if target_status not in allowed:
            raise InvalidLifecycleTransitionError(task_id, current_status, target_status)

        now = utc_now_iso()
        attempt_count = task.attempt_count
        # Increment attempt count on entering DISPATCHED
        if target_status == ControlPlaneTaskStatus.DISPATCHED:
            attempt_count += 1

        new_error = error_message if error_message is not None else task.error_message
        new_blocker = blocker_reason if blocker_reason is not None else task.blocker_reason
        new_result = result_reference if result_reference is not None else task.result_reference

        # If retrying from FAILED, BLOCKED, or OUTCOME_UNKNOWN to QUEUED, clear active error / blocker
        if target_status == ControlPlaneTaskStatus.QUEUED and current_status in {
            ControlPlaneTaskStatus.FAILED,
            ControlPlaneTaskStatus.BLOCKED,
            ControlPlaneTaskStatus.OUTCOME_UNKNOWN,
        }:
            new_error = None
            new_blocker = None

        event = LifecycleEvent(
            event_id=f"evt_{uuid.uuid4().hex[:12]}",
            task_id=task_id,
            from_status=current_status,
            to_status=target_status,
            attempt_number=attempt_count,
            reason=reason or f"Transition to {target_status.value}",
            details=details or {},
            created_at=now,
        )

        with self._conn:
            self._conn.execute(
                """
                UPDATE control_plane_tasks
                SET status = ?, attempt_count = ?, result_reference = ?,
                    error_message = ?, blocker_reason = ?, updated_at = ?
                WHERE task_id = ?
                """,
                (
                    target_status.value,
                    attempt_count,
                    new_result,
                    new_error,
                    new_blocker,
                    now,
                    task_id,
                ),
            )
            self._conn.execute(
                """
                INSERT INTO task_lifecycle_events (
                    event_id, task_id, from_status, to_status, attempt_number,
                    reason, details_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.event_id,
                    event.task_id,
                    current_status.value,
                    event.to_status.value,
                    event.attempt_number,
                    event.reason,
                    json.dumps(event.details),
                    event.created_at,
                ),
            )

        updated = self.get_task(task_id)
        assert updated is not None
        return updated

    # --- Attempt Lifecycle Management (Stage 0.6.23 - 0.6.25) ---
    def record_dispatch_intent(
        self,
        task_id: str,
        attempt_number: int,
        worker_id: str,
        dispatch_id: str,
        stream_id: int,
        dispatch_digest: str = "",
        created_at: Optional[str] = None,
    ) -> TaskAttempt:
        """Persists durable dispatch intent in outbox BEFORE sending work across the wire."""
        now = created_at or utc_now_iso()
        attempt_id = f"att_{uuid.uuid4().hex[:12]}"
        attempt = TaskAttempt(
            attempt_id=attempt_id,
            task_id=task_id,
            attempt_number=attempt_number,
            worker_id=worker_id,
            dispatch_id=dispatch_id,
            stream_id=stream_id,
            status=AttemptStatus.INTENT_PERSISTED,
            dispatched_at=now,
            dispatch_digest=dispatch_digest,
            created_at=now,
        )
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO task_attempts (
                    attempt_id, task_id, attempt_number, worker_id, dispatch_id,
                    stream_id, status, dispatched_at, dispatch_digest, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    attempt.attempt_id,
                    attempt.task_id,
                    attempt.attempt_number,
                    attempt.worker_id,
                    attempt.dispatch_id,
                    attempt.stream_id,
                    attempt.status.value,
                    attempt.dispatched_at,
                    attempt.dispatch_digest,
                    attempt.created_at,
                ),
            )
        self.record_operational_event(
            category="DISPATCH",
            event_type="DISPATCH_INTENT_PERSISTED",
            summary=f"Persisted dispatch intent {dispatch_id} for task {task_id} attempt #{attempt_number}",
            task_id=task_id,
            attempt_number=attempt_number,
            dispatch_id=dispatch_id,
            worker_id=worker_id,
            details={"dispatch_digest": dispatch_digest},
        )
        return attempt

    def record_transmission_attempted(self, dispatch_id: str) -> None:
        """Marks IMMEDIATELY before socket write that wire transmission is being attempted."""
        with self._conn:
            self._conn.execute(
                """
                UPDATE task_attempts
                SET status = ?
                WHERE dispatch_id = ? AND status = ?
                """,
                (
                    AttemptStatus.TRANSMISSION_ATTEMPTED.value,
                    dispatch_id,
                    AttemptStatus.INTENT_PERSISTED.value,
                ),
            )

    def record_dispatch_transmitted(self, dispatch_id: str) -> None:
        """Marks that TASK_SUBMIT frame was successfully pushed across the transport."""
        with self._conn:
            self._conn.execute(
                """
                UPDATE task_attempts
                SET status = ?
                WHERE dispatch_id = ? AND status IN (?, ?)
                """,
                (
                    AttemptStatus.TRANSMITTED.value,
                    dispatch_id,
                    AttemptStatus.INTENT_PERSISTED.value,
                    AttemptStatus.TRANSMISSION_ATTEMPTED.value,
                ),
            )

    def record_dispatch_attempt(
        self,
        task_id: str,
        attempt_number: int,
        worker_id: str,
        dispatch_id: str,
        stream_id: int,
        dispatch_digest: str = "",
    ) -> TaskAttempt:
        """Records a new execution attempt dispatched to a worker (legacy compatible)."""
        att = self.record_dispatch_intent(
            task_id,
            attempt_number,
            worker_id,
            dispatch_id,
            stream_id,
            dispatch_digest=dispatch_digest,
        )
        self.record_dispatch_transmitted(dispatch_id)
        att.status = AttemptStatus.TRANSMITTED
        return att

    def get_attempt_by_dispatch(self, dispatch_id: str) -> Optional[TaskAttempt]:
        """Retrieves an execution attempt by its unique dispatch_id."""
        cursor = self._conn.execute(
            """
            SELECT attempt_id, task_id, attempt_number, worker_id, dispatch_id,
                   stream_id, status, dispatched_at, acknowledged_at, completed_at,
                   result_reference, error_message, dispatch_digest, created_at, cancel_request_id
            FROM task_attempts WHERE dispatch_id = ?
            """,
            (dispatch_id,),
        )
        row = cursor.fetchone()
        return self._row_to_attempt(row) if row else None

    def get_latest_attempt(self, task_id: str) -> Optional[TaskAttempt]:
        """Retrieves the highest attempt_number record for a task regardless of terminal state."""
        cursor = self._conn.execute(
            """
            SELECT attempt_id, task_id, attempt_number, worker_id, dispatch_id,
                   stream_id, status, dispatched_at, acknowledged_at, completed_at,
                   result_reference, error_message, dispatch_digest, created_at, cancel_request_id
            FROM task_attempts WHERE task_id = ?
            ORDER BY attempt_number DESC LIMIT 1
            """,
            (task_id,),
        )
        row = cursor.fetchone()
        return self._row_to_attempt(row) if row else None

    def record_attempt_acknowledged(self, dispatch_id: str) -> None:
        """Marks that the worker confirmed receipt and acceptance of the task."""
        now = utc_now_iso()
        with self._conn:
            self._conn.execute(
                """
                UPDATE task_attempts
                SET status = ?, acknowledged_at = COALESCE(acknowledged_at, ?)
                WHERE dispatch_id = ? AND status IN (?, ?, ?, ?)
                """,
                (
                    AttemptStatus.ACKNOWLEDGED.value,
                    now,
                    dispatch_id,
                    AttemptStatus.INTENT_PERSISTED.value,
                    AttemptStatus.TRANSMISSION_ATTEMPTED.value,
                    AttemptStatus.TRANSMITTED.value,
                    AttemptStatus.DISPATCHED.value,
                ),
            )

    def record_attempt_progress(self, dispatch_id: str) -> None:
        """Marks that the attempt has actively reported progress."""
        with self._conn:
            self._conn.execute(
                """
                UPDATE task_attempts
                SET status = ?
                WHERE dispatch_id = ? AND status IN (?, ?, ?)
                """,
                (
                    AttemptStatus.PROGRESS_REPORTED.value,
                    dispatch_id,
                    AttemptStatus.ACKNOWLEDGED.value,
                    AttemptStatus.WORKER_ACCEPTED.value,
                    AttemptStatus.PROGRESS_REPORTED.value,
                ),
            )

    def record_attempt_result_received(self, dispatch_id: str) -> None:
        """Marks that the raw result and artifacts were received from the worker."""
        with self._conn:
            self._conn.execute(
                """
                UPDATE task_attempts
                SET status = ?
                WHERE dispatch_id = ?
                """,
                (AttemptStatus.RESULT_RECEIVED.value, dispatch_id),
            )

    def record_attempt_cancellation_requested(
        self,
        dispatch_id: str,
        cancel_request_id: Optional[str] = None,
        reason: str = "Cancelled by operator",
    ) -> str:
        """Marks that cancellation was requested on CP (NOT yet confirmed by worker)."""
        cid = cancel_request_id or f"can_{uuid.uuid4().hex[:12]}"
        now = utc_now_iso()
        att = self.get_attempt_by_dispatch(dispatch_id)
        with self._conn:
            self._conn.execute(
                """
                UPDATE task_attempts
                SET status = ?, cancel_request_id = ?
                WHERE dispatch_id = ?
                """,
                (AttemptStatus.CANCEL_REQUESTED.value, cid, dispatch_id),
            )
            if att is not None:
                self._conn.execute(
                    """
                    INSERT OR REPLACE INTO cancellation_requests (
                        cancel_request_id, task_id, attempt_id, attempt_number,
                        dispatch_id, worker_id, status, reason, requested_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        cid,
                        att.task_id,
                        att.attempt_id,
                        att.attempt_number,
                        att.dispatch_id,
                        att.worker_id,
                        AttemptStatus.CANCEL_REQUESTED.value,
                        reason,
                        now,
                    ),
                )
        if att is not None:
            self.record_operational_event(
                category="CANCELLATION",
                event_type="CANCEL_REQUESTED",
                summary=f"Cancellation {cid} requested for task {att.task_id} dispatch {dispatch_id}",
                task_id=att.task_id,
                attempt_number=att.attempt_number,
                dispatch_id=dispatch_id,
                worker_id=att.worker_id,
                cancel_request_id=cid,
                details={"reason": reason},
            )
        return cid

    def record_attempt_cancellation_delivered(
        self, dispatch_id: str, cancel_request_id: Optional[str] = None
    ) -> None:
        """Marks that TASK_CANCEL was written to the IPC transport."""
        now = utc_now_iso()
        with self._conn:
            self._conn.execute(
                """
                UPDATE task_attempts
                SET status = ?
                WHERE dispatch_id = ? AND status = ?
                """,
                (AttemptStatus.CANCEL_DELIVERED.value, dispatch_id, AttemptStatus.CANCEL_REQUESTED.value),
            )
            if cancel_request_id:
                self._conn.execute(
                    """
                    UPDATE cancellation_requests
                    SET status = ?, delivered_at = ?
                    WHERE cancel_request_id = ?
                    """,
                    (AttemptStatus.CANCEL_DELIVERED.value, now, cancel_request_id),
                )

    def record_attempt_cancellation_acknowledged(
        self, dispatch_id: str, cancel_request_id: Optional[str] = None
    ) -> None:
        """Marks that worker acknowledged TASK_CANCEL receipt (TASK_CANCEL_ACK)."""
        now = utc_now_iso()
        with self._conn:
            self._conn.execute(
                """
                UPDATE task_attempts
                SET status = ?
                WHERE dispatch_id = ? AND status IN (?, ?)
                """,
                (
                    AttemptStatus.CANCEL_ACKNOWLEDGED.value,
                    dispatch_id,
                    AttemptStatus.CANCEL_REQUESTED.value,
                    AttemptStatus.CANCEL_DELIVERED.value,
                ),
            )
            if cancel_request_id:
                self._conn.execute(
                    """
                    UPDATE cancellation_requests
                    SET status = ?, acknowledged_at = ?
                    WHERE cancel_request_id = ?
                    """,
                    (AttemptStatus.CANCEL_ACKNOWLEDGED.value, now, cancel_request_id),
                )

    def record_attempt_cancelled(
        self,
        dispatch_id: str,
        error_message: Optional[str] = None,
        cancel_request_id: Optional[str] = None,
    ) -> None:
        """Marks that cancellation was explicitly confirmed by the worker."""
        now = utc_now_iso()
        msg = error_message or "Task cancellation confirmed by worker"
        with self._conn:
            self._conn.execute(
                """
                UPDATE task_attempts
                SET status = ?, completed_at = ?, error_message = ?
                WHERE dispatch_id = ?
                """,
                (AttemptStatus.CANCELLED.value, now, msg, dispatch_id),
            )
            if cancel_request_id:
                self._conn.execute(
                    """
                    UPDATE cancellation_requests
                    SET status = ?, completed_at = ?, outcome_detail = ?
                    WHERE cancel_request_id = ?
                    """,
                    (AttemptStatus.CANCELLED.value, now, msg, cancel_request_id),
                )

    def record_attempt_cancellation_unknown(
        self,
        dispatch_id: str,
        reason: str,
        cancel_request_id: Optional[str] = None,
    ) -> None:
        """Marks unconfirmed cancellation outcome as CANCEL_OUTCOME_UNKNOWN."""
        now = utc_now_iso()
        with self._conn:
            self._conn.execute(
                """
                UPDATE task_attempts
                SET status = ?, completed_at = ?, error_message = ?
                WHERE dispatch_id = ?
                """,
                (AttemptStatus.CANCEL_OUTCOME_UNKNOWN.value, now, reason, dispatch_id),
            )
            if cancel_request_id:
                self._conn.execute(
                    """
                    UPDATE cancellation_requests
                    SET status = ?, completed_at = ?, outcome_detail = ?
                    WHERE cancel_request_id = ?
                    """,
                    (AttemptStatus.CANCEL_OUTCOME_UNKNOWN.value, now, reason, cancel_request_id),
                )
            else:
                self._conn.execute(
                    """
                    UPDATE cancellation_requests
                    SET status = ?, completed_at = ?, outcome_detail = ?
                    WHERE dispatch_id = ? AND status IN (?, ?, ?)
                    """,
                    (
                        AttemptStatus.CANCEL_OUTCOME_UNKNOWN.value,
                        now,
                        reason,
                        dispatch_id,
                        AttemptStatus.CANCEL_REQUESTED.value,
                        AttemptStatus.CANCEL_DELIVERED.value,
                        AttemptStatus.CANCEL_ACKNOWLEDGED.value,
                    ),
                )

    def get_cancellation_requests(self, task_id: Optional[str] = None) -> list[CancellationRecord]:
        """Lists durable cancellation requests filtered optionally by task_id."""
        if task_id:
            cursor = self._conn.execute(
                """
                SELECT cancel_request_id, task_id, attempt_id, attempt_number,
                       dispatch_id, worker_id, status, reason, requested_at,
                       delivered_at, acknowledged_at, completed_at, outcome_detail
                FROM cancellation_requests WHERE task_id = ? ORDER BY rowid ASC
                """,
                (task_id,),
            )
        else:
            cursor = self._conn.execute(
                """
                SELECT cancel_request_id, task_id, attempt_id, attempt_number,
                       dispatch_id, worker_id, status, reason, requested_at,
                       delivered_at, acknowledged_at, completed_at, outcome_detail
                FROM cancellation_requests ORDER BY rowid ASC
                """
            )
        return [
            CancellationRecord(
                cancel_request_id=r["cancel_request_id"],
                task_id=r["task_id"],
                attempt_id=r["attempt_id"],
                attempt_number=r["attempt_number"],
                dispatch_id=r["dispatch_id"],
                worker_id=r["worker_id"],
                status=r["status"],
                reason=r["reason"],
                requested_at=r["requested_at"],
                delivered_at=r["delivered_at"],
                acknowledged_at=r["acknowledged_at"],
                completed_at=r["completed_at"],
                outcome_detail=r["outcome_detail"],
            )
            for r in cursor.fetchall()
        ]

    def record_attempt_completion(
        self,
        dispatch_id: str,
        status: AttemptStatus,
        result_reference: Optional[str] = None,
        error_message: Optional[str] = None,
    ) -> None:
        """Marks the final completion, failure, or uncertain outcome of an attempt."""
        now = utc_now_iso()
        with self._conn:
            self._conn.execute(
                """
                UPDATE task_attempts
                SET status = ?, result_reference = ?, error_message = ?, completed_at = ?
                WHERE dispatch_id = ?
                """,
                (status.value, result_reference, error_message, now, dispatch_id),
            )

    def get_attempts_for_task(self, task_id: str) -> list[TaskAttempt]:
        """Returns all recorded execution attempts for a task in order."""
        cursor = self._conn.execute(
            """
            SELECT attempt_id, task_id, attempt_number, worker_id, dispatch_id,
                   stream_id, status, dispatched_at, acknowledged_at, completed_at,
                   result_reference, error_message, dispatch_digest, created_at, cancel_request_id
            FROM task_attempts WHERE task_id = ? ORDER BY attempt_number ASC
            """,
            (task_id,),
        )
        return [self._row_to_attempt(r) for r in cursor.fetchall()]

    def get_active_attempt(self, task_id: str) -> Optional[TaskAttempt]:
        """Returns the latest non-terminal attempt for a task, if any."""
        nonterminal = (
            AttemptStatus.INTENT_PERSISTED.value,
            AttemptStatus.TRANSMISSION_ATTEMPTED.value,
            AttemptStatus.TRANSMITTED.value,
            AttemptStatus.DISPATCHED.value,
            AttemptStatus.WORKER_ACCEPTED.value,
            AttemptStatus.ACKNOWLEDGED.value,
            AttemptStatus.PROGRESS_REPORTED.value,
            AttemptStatus.RESULT_RECEIVED.value,
            AttemptStatus.CANCEL_REQUESTED.value,
            AttemptStatus.CANCEL_DELIVERED.value,
            AttemptStatus.CANCEL_ACKNOWLEDGED.value,
        )
        placeholders = ",".join("?" for _ in nonterminal)
        cursor = self._conn.execute(
            f"""
            SELECT attempt_id, task_id, attempt_number, worker_id, dispatch_id,
                   stream_id, status, dispatched_at, acknowledged_at, completed_at,
                   result_reference, error_message, dispatch_digest, created_at, cancel_request_id
            FROM task_attempts
            WHERE task_id = ? AND status IN ({placeholders})
            ORDER BY attempt_number DESC LIMIT 1
            """,
            (task_id, *nonterminal),
        )
        row = cursor.fetchone()
        return self._row_to_attempt(row) if row else None

    def get_events_for_task(self, task_id: str) -> list[LifecycleEvent]:
        """Retrieves chronological lifecycle events for a task."""
        cursor = self._conn.execute(
            """
            SELECT event_id, task_id, from_status, to_status, attempt_number,
                   reason, details_json, created_at
            FROM task_lifecycle_events WHERE task_id = ? ORDER BY rowid ASC
            """,
            (task_id,),
        )
        events = []
        for row in cursor.fetchall():
            from_st = ControlPlaneTaskStatus(row["from_status"]) if row["from_status"] else None
            to_st = ControlPlaneTaskStatus(row["to_status"])
            events.append(
                LifecycleEvent(
                    event_id=row["event_id"],
                    task_id=row["task_id"],
                    from_status=from_st,
                    to_status=to_st,
                    attempt_number=row["attempt_number"],
                    reason=row["reason"],
                    details=json.loads(row["details_json"]),
                    created_at=row["created_at"],
                )
            )
        return events

    def recover_interrupted_tasks(self, reconcile_to_unknown: bool = False) -> list[RecoveryRecord]:
        """Scans for tasks in transient in-flight states and safely reconciles them.

        Stage 0.6.25.1 Recovery Semantics Closure Guarantees:
        1. Terminal Completed/Failed/Cancelled/Blocked tasks are NEVER blindly rerun.
        2. `INTENT_PERSISTED` (crash strictly before wire send attempt) is aborted
           cleanly -> `AttemptStatus.FAILED`, and task returned to `QUEUED` if attempts remain.
        3. ALL potentially transmitted / post-transmission / active / result-received
           attempts (`TRANSMISSION_ATTEMPTED`, `TRANSMITTED`, `DISPATCHED`,
           `WORKER_ACCEPTED`, `ACKNOWLEDGED`, `PROGRESS_REPORTED`, `RESULT_RECEIVED`)
           recover strictly to `AttemptStatus.OUTCOME_UNKNOWN` and
           `ControlPlaneTaskStatus.OUTCOME_UNKNOWN` (NEVER blindly re-queued as
           `QUEUED`), regardless of `reconcile_to_unknown`, preserving `dispatch_id`
           for `WORKER_STATE_QUERY` or committed-result reconciliation.
        4. Pre-attempt legacy Stage 0.6.22 unit-test tasks (transient state with zero
           `TaskAttempt` rows) retain `QUEUED` when `reconcile_to_unknown=False`
           and attempts remain, or `OUTCOME_UNKNOWN` when `reconcile_to_unknown=True`.
        5. `CANCEL_REQUESTED` / `CANCEL_DELIVERED` / `CANCEL_ACKNOWLEDGED` (or task in
           `CANCELLING`) are NEVER marked `CANCELLED` without worker confirmation! They
           become `CANCEL_OUTCOME_UNKNOWN`.
        6. Active `artifact_transfers` still `IN_PROGRESS` are transitioned to `INTERRUPTED`.
        """
        records: list[RecoveryRecord] = []

        # 1. Mark any interrupted artifact transfers
        with self._conn:
            self._conn.execute(
                """
                UPDATE artifact_transfers
                SET status = 'INTERRUPTED', updated_at = ?
                WHERE status = 'IN_PROGRESS'
                """,
                (utc_now_iso(),),
            )

        # 2. Reconcile all nonterminal attempts across the database in attempt order
        nonterminal = (
            AttemptStatus.INTENT_PERSISTED.value,
            AttemptStatus.TRANSMISSION_ATTEMPTED.value,
            AttemptStatus.TRANSMITTED.value,
            AttemptStatus.DISPATCHED.value,
            AttemptStatus.WORKER_ACCEPTED.value,
            AttemptStatus.ACKNOWLEDGED.value,
            AttemptStatus.PROGRESS_REPORTED.value,
            AttemptStatus.RESULT_RECEIVED.value,
            AttemptStatus.CANCEL_REQUESTED.value,
            AttemptStatus.CANCEL_DELIVERED.value,
            AttemptStatus.CANCEL_ACKNOWLEDGED.value,
        )
        placeholders = ",".join("?" for _ in nonterminal)
        cursor_att = self._conn.execute(
            f"""
            SELECT attempt_id, task_id, attempt_number, worker_id, dispatch_id,
                   stream_id, status, dispatched_at, acknowledged_at, completed_at,
                   result_reference, error_message, dispatch_digest, created_at, cancel_request_id
            FROM task_attempts
            WHERE status IN ({placeholders})
            ORDER BY attempt_number ASC, rowid ASC
            """,
            nonterminal,
        )
        nonterminal_attempts = [self._row_to_attempt(r) for r in cursor_att.fetchall()]
        reconciled_by_task: dict[str, TaskAttempt] = {}
        pre_tx_aborted_tasks: set[str] = set()
        post_tx_ambiguous_tasks: set[str] = set()
        post_tx_interrupted_state: dict[str, str] = {}
        cancel_ambiguous_tasks: set[str] = set()

        for att in nonterminal_attempts:
            reconciled_by_task[att.task_id] = att
            orig_state = att.status
            if orig_state == AttemptStatus.INTENT_PERSISTED:
                pre_tx_aborted_tasks.add(att.task_id)
                self.record_attempt_completion(
                    dispatch_id=att.dispatch_id,
                    status=AttemptStatus.FAILED,
                    error_message="Control plane restart: dispatch intent aborted before wire transmission attempt",
                )
                att.status = AttemptStatus.FAILED
            elif orig_state in {
                AttemptStatus.CANCEL_REQUESTED,
                AttemptStatus.CANCEL_DELIVERED,
                AttemptStatus.CANCEL_ACKNOWLEDGED,
            }:
                cancel_ambiguous_tasks.add(att.task_id)
                self.record_attempt_cancellation_unknown(
                    dispatch_id=att.dispatch_id,
                    reason=f"Control plane restart while cancellation was {orig_state.value}; worker cancellation unconfirmed",
                    cancel_request_id=att.cancel_request_id,
                )
                att.status = AttemptStatus.CANCEL_OUTCOME_UNKNOWN
            else:
                # Every potentially transmitted / active / result-received attempt MUST become OUTCOME_UNKNOWN
                pre_tx_aborted_tasks.discard(att.task_id)
                post_tx_ambiguous_tasks.add(att.task_id)
                post_tx_interrupted_state[att.task_id] = orig_state.value
                self.record_attempt_completion(
                    dispatch_id=att.dispatch_id,
                    status=AttemptStatus.OUTCOME_UNKNOWN,
                    error_message=(
                        f"Control plane restart while attempt was {orig_state.value}; "
                        f"reconciliation required via WORKER_STATE_QUERY or committed result check"
                    ),
                )
                att.status = AttemptStatus.OUTCOME_UNKNOWN

        # 3. Reconcile all tasks left in transient states
        transient_placeholders = ",".join(f"'{s.value}'" for s in TRANSIENT_STATES)

        cursor = self._conn.execute(
            f"""
            SELECT task_id, objective, status, attempt_count, max_attempts,
                   metadata_json, result_reference, error_message, blocker_reason,
                   is_recovered, recovery_count, created_at, updated_at
            FROM control_plane_tasks
            WHERE status IN ({transient_placeholders})
            """
        )
        interrupted_tasks = [self._row_to_task(row) for row in cursor.fetchall()]

        now = utc_now_iso()
        for task in interrupted_tasks:
            prev_status = task.status
            rec_count = task.recovery_count + 1

            active_attempt = self.get_active_attempt(task.task_id)
            if active_attempt:
                orig_act = active_attempt.status
                if orig_act in {
                    AttemptStatus.CANCEL_REQUESTED,
                    AttemptStatus.CANCEL_DELIVERED,
                    AttemptStatus.CANCEL_ACKNOWLEDGED,
                } or prev_status == ControlPlaneTaskStatus.CANCELLING:
                    cancel_ambiguous_tasks.add(task.task_id)
                    self.record_attempt_cancellation_unknown(
                        dispatch_id=active_attempt.dispatch_id,
                        reason=f"Interrupted in {prev_status.value}; cancellation unconfirmed",
                        cancel_request_id=active_attempt.cancel_request_id,
                    )
                    active_attempt.status = AttemptStatus.CANCEL_OUTCOME_UNKNOWN
                else:
                    post_tx_ambiguous_tasks.add(task.task_id)
                    post_tx_interrupted_state[task.task_id] = orig_act.value
                    self.record_attempt_completion(
                        dispatch_id=active_attempt.dispatch_id,
                        status=AttemptStatus.OUTCOME_UNKNOWN,
                        error_message=f"Interrupted by control plane restart while in {prev_status.value}; worker outcome unknown",
                    )
                    active_attempt.status = AttemptStatus.OUTCOME_UNKNOWN
            else:
                active_attempt = reconciled_by_task.get(task.task_id) or self.get_latest_attempt(task.task_id)

            has_unknown_attempt = (
                active_attempt is not None
                and active_attempt.status == AttemptStatus.OUTCOME_UNKNOWN
                and task.task_id not in pre_tx_aborted_tasks
            )

            if (
                task.task_id in cancel_ambiguous_tasks
                or prev_status == ControlPlaneTaskStatus.CANCELLING
                or (active_attempt is not None and active_attempt.status == AttemptStatus.CANCEL_OUTCOME_UNKNOWN)
            ):
                new_status = ControlPlaneTaskStatus.CANCEL_OUTCOME_UNKNOWN
                action = (
                    f"Interrupted in {prev_status.value} before worker confirmed cancellation; "
                    f"marked CANCEL_OUTCOME_UNKNOWN (never assumed CANCELLED)"
                )
                err_msg = "Cancellation outcome unknown due to restart/disconnect before confirmation."
            elif task.task_id in post_tx_ambiguous_tasks or has_unknown_attempt:
                new_status = ControlPlaneTaskStatus.OUTCOME_UNKNOWN
                att_phase = post_tx_interrupted_state.get(task.task_id, prev_status.value)
                action = (
                    f"Interrupted after transmission/execution boundary (task={prev_status.value}, attempt={att_phase}); "
                    f"marked OUTCOME_UNKNOWN awaiting reconciliation (never blindly re-queued)"
                )
                err_msg = (
                    f"Interrupted after transmission/execution in {prev_status.value} ({att_phase}); "
                    f"outcome unknown pending reconciliation."
                )
            elif task.attempt_count >= task.max_attempts:
                new_status = ControlPlaneTaskStatus.FAILED
                action = f"Interrupted in {prev_status.value}; max attempts ({task.max_attempts}) reached, marked FAILED"
                err_msg = f"Task was interrupted by restart while in {prev_status.value} and exceeded max attempts."
            elif task.task_id in pre_tx_aborted_tasks:
                new_status = ControlPlaneTaskStatus.QUEUED
                action = (
                    f"Interrupted in {prev_status.value} before wire transmission attempt; "
                    f"dispatch intent aborted cleanly and task re-queued"
                )
                err_msg = task.error_message
            elif reconcile_to_unknown:
                new_status = ControlPlaneTaskStatus.OUTCOME_UNKNOWN
                action = f"Interrupted in {prev_status.value}; marked OUTCOME_UNKNOWN awaiting operator reconciliation"
                err_msg = f"Previous attempt outcome unknown due to control plane restart while in {prev_status.value}."
            else:
                new_status = ControlPlaneTaskStatus.QUEUED
                action = f"Interrupted in {prev_status.value}; pre-attempt state recovered, re-queued for recovery execution"
                err_msg = task.error_message

            event = LifecycleEvent(
                event_id=f"evt_{uuid.uuid4().hex[:12]}",
                task_id=task.task_id,
                from_status=prev_status,
                to_status=new_status,
                attempt_number=task.attempt_count,
                reason=action,
                details={
                    "interrupted_state": prev_status.value,
                    "recovery_count": rec_count,
                    "previous_attempt_count": task.attempt_count,
                    "active_attempt_id": active_attempt.attempt_id if active_attempt else None,
                    "active_dispatch_id": active_attempt.dispatch_id if active_attempt else None,
                    "post_tx_attempt_state": post_tx_interrupted_state.get(task.task_id),
                },
                created_at=now,
            )

            with self._conn:
                self._conn.execute(
                    """
                    UPDATE control_plane_tasks
                    SET status = ?, is_recovered = 1, recovery_count = ?,
                        error_message = ?, updated_at = ?
                    WHERE task_id = ?
                    """,
                    (
                        new_status.value,
                        rec_count,
                        err_msg,
                        now,
                        task.task_id,
                    ),
                )
                self._conn.execute(
                    """
                    INSERT INTO task_lifecycle_events (
                        event_id, task_id, from_status, to_status, attempt_number,
                        reason, details_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        event.event_id,
                        event.task_id,
                        prev_status.value,
                        new_status.value,
                        event.attempt_number,
                        event.reason,
                        json.dumps(event.details),
                        event.created_at,
                    ),
                )

            self.record_operational_event(
                category="RECOVERY",
                event_type=f"RECOVERED_TO_{new_status.value}",
                summary=action,
                task_id=task.task_id,
                attempt_number=task.attempt_count,
                dispatch_id=active_attempt.dispatch_id if active_attempt else None,
                worker_id=active_attempt.worker_id if active_attempt else None,
                cancel_request_id=active_attempt.cancel_request_id if active_attempt else None,
                details=event.details,
            )

            records.append(
                RecoveryRecord(
                    task_id=task.task_id,
                    interrupted_status=prev_status,
                    new_status=new_status,
                    attempt_count=task.attempt_count,
                    recovery_count=rec_count,
                    action_taken=action,
                    attempt_id=active_attempt.attempt_id if active_attempt else None,
                    dispatch_id=active_attempt.dispatch_id if active_attempt else None,
                    attempt_status=active_attempt.status if active_attempt else None,
                )
            )

        return records

    # --- Workstream E: Durable Result Idempotency & Conflict Enforcement ---
    def ingest_worker_result(
        self,
        *,
        result_id: str,
        task_id: str,
        attempt_number: int,
        dispatch_id: str,
        worker_id: str,
        result_digest: str,
        status: str,
        exit_code: int,
        payload_dict: dict[str, Any],
    ) -> ResultIngestionDecision:
        """Persists authoritative result record enforcing idempotency, conflict, stale, and cancel-race rules."""
        now = utc_now_iso()
        task = self.get_task(task_id)
        if not task:
            raise KeyError(f"Task '{task_id}' not found.")

        # 1. Check stale/mismatched attempt binding
        latest = self.get_latest_attempt(task_id)
        if latest and int(attempt_number) < int(latest.attempt_number):
            self.record_operational_event(
                category="RESULT",
                event_type="STALE_RESULT_REJECTED",
                summary=f"Rejected stale result for task {task_id} attempt #{attempt_number} (current #{latest.attempt_number})",
                task_id=task_id,
                attempt_number=int(attempt_number),
                dispatch_id=dispatch_id,
                worker_id=worker_id,
                details={"result_id": result_id, "latest_attempt": latest.attempt_number},
            )
            return ResultIngestionDecision(
                decision="STALE_ATTEMPT",
                result_id=result_id,
                task_id=task_id,
                attempt_number=int(attempt_number),
                dispatch_id=dispatch_id,
                result_digest=result_digest,
                conflict_detected=False,
                conflict_reason=f"Stale attempt {attempt_number}; latest attempt is {latest.attempt_number}",
            )

        att = self.get_attempt_by_dispatch(dispatch_id) if dispatch_id else None
        if att and (att.task_id != task_id or int(att.attempt_number) != int(attempt_number)):
            return ResultIngestionDecision(
                decision="STALE_ATTEMPT",
                result_id=result_id,
                task_id=task_id,
                attempt_number=int(attempt_number),
                dispatch_id=dispatch_id,
                result_digest=result_digest,
                conflict_detected=False,
                conflict_reason="Dispatch binding mismatch between task_id, attempt_number, and dispatch_id",
            )

        # 2. Check existing row by (task_id, attempt_number, dispatch_id) OR result_id
        existing = self._conn.execute(
            """
            SELECT * FROM task_results
            WHERE (task_id = ? AND attempt_number = ? AND dispatch_id = ?)
               OR result_id = ?
            LIMIT 1
            """,
            (task_id, int(attempt_number), dispatch_id, result_id),
        ).fetchone()

        if existing is not None:
            same_key = (
                existing["task_id"] == task_id
                and int(existing["attempt_number"]) == int(attempt_number)
                and existing["dispatch_id"] == dispatch_id
            )
            if same_key and existing["result_digest"] == result_digest:
                self.record_operational_event(
                    category="RESULT",
                    event_type="DUPLICATE_RESULT_IDEMPOTENT",
                    summary=f"Ignored duplicate identical result {result_id} for {dispatch_id}",
                    task_id=task_id,
                    attempt_number=int(attempt_number),
                    dispatch_id=dispatch_id,
                    worker_id=worker_id,
                    details={"result_id": result_id, "result_digest": result_digest},
                )
                return ResultIngestionDecision(
                    decision="DUPLICATE_IDEMPOTENT",
                    result_id=existing["result_id"],
                    task_id=task_id,
                    attempt_number=int(attempt_number),
                    dispatch_id=dispatch_id,
                    result_digest=result_digest,
                )

            # Conflict detected! Same key or same result_id with different digest or binding
            conflict_reason = (
                f"Conflicting worker result for dispatch {dispatch_id}: "
                f"existing digest={existing['result_digest'][:12]} vs incoming={result_digest[:12]}"
            )
            with self._conn:
                self._conn.execute(
                    """
                    UPDATE task_results
                    SET conflict_detected = 1, conflict_reason = ?
                    WHERE task_id = ? AND attempt_number = ? AND dispatch_id = ?
                    """,
                    (conflict_reason, existing["task_id"], existing["attempt_number"], existing["dispatch_id"]),
                )
                self._conn.execute(
                    """
                    INSERT INTO task_result_conflicts (
                        conflict_id, task_id, attempt_number, dispatch_id,
                        existing_result_id, incoming_result_id,
                        existing_digest, incoming_digest, reason,
                        incoming_payload_json, detected_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        f"cnf_{uuid.uuid4().hex[:12]}",
                        task_id,
                        int(attempt_number),
                        dispatch_id,
                        existing["result_id"],
                        result_id,
                        existing["result_digest"],
                        result_digest,
                        conflict_reason,
                        json.dumps(payload_dict),
                        now,
                    ),
                )
            self.record_operational_event(
                category="RESULT",
                event_type="RESULT_CONFLICT_DETECTED",
                summary=conflict_reason,
                task_id=task_id,
                attempt_number=int(attempt_number),
                dispatch_id=dispatch_id,
                worker_id=worker_id,
                details={
                    "existing_result_id": existing["result_id"],
                    "incoming_result_id": result_id,
                    "existing_digest": existing["result_digest"],
                    "incoming_digest": result_digest,
                },
            )
            return ResultIngestionDecision(
                decision="CONFLICTING_RESULT",
                result_id=result_id,
                task_id=task_id,
                attempt_number=int(attempt_number),
                dispatch_id=dispatch_id,
                result_digest=result_digest,
                conflict_detected=True,
                conflict_reason=conflict_reason,
                existing_result_digest=existing["result_digest"],
            )

        # 3. Late result after confirmed terminal CANCELLED
        if task.status == ControlPlaneTaskStatus.CANCELLED:
            self.record_operational_event(
                category="RESULT",
                event_type="LATE_RESULT_AFTER_CANCEL",
                summary=f"Rejected late result {result_id} because task {task_id} is already CANCELLED",
                task_id=task_id,
                attempt_number=int(attempt_number),
                dispatch_id=dispatch_id,
                worker_id=worker_id,
            )
            return ResultIngestionDecision(
                decision="REJECTED_ALREADY_CANCELLED",
                result_id=result_id,
                task_id=task_id,
                attempt_number=int(attempt_number),
                dispatch_id=dispatch_id,
                result_digest=result_digest,
                conflict_reason="Task already terminally CANCELLED",
            )

        # 4. Persist authoritative result row
        cancel_race = task.status in {
            ControlPlaneTaskStatus.CANCELLING,
            ControlPlaneTaskStatus.CANCEL_OUTCOME_UNKNOWN,
        }
        t0_ns = time.monotonic_ns()
        self._fire_persistence_checkpoint(
            PersistenceFaultCheckpoint.RESULT_PERSISTENCE,
            {"task_id": task_id, "dispatch_id": dispatch_id, "result_id": result_id},
        )
        with self._conn:
            self._fire_persistence_checkpoint(
                PersistenceFaultCheckpoint.BEFORE_CRITICAL_INSERT,
                {"op": "ingest_worker_result", "dispatch_id": dispatch_id},
            )
            self._conn.execute(
                """
                INSERT INTO task_results (
                    result_id, task_id, attempt_number, dispatch_id, worker_id,
                    result_digest, status, exit_code, validation_status,
                    conflict_detected, payload_json, received_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (
                    result_id,
                    task_id,
                    int(attempt_number),
                    dispatch_id,
                    worker_id,
                    result_digest,
                    status,
                    int(exit_code),
                    "RECEIVED",
                    json.dumps(payload_dict),
                    now,
                ),
            )
            self._fire_persistence_checkpoint(
                PersistenceFaultCheckpoint.AFTER_CRITICAL_INSERT,
                {"op": "ingest_worker_result", "dispatch_id": dispatch_id},
            )
            if cancel_race:
                self._conn.execute(
                    """
                    UPDATE cancellation_requests
                    SET status = 'SUPERSEDED_BY_COMPLETION',
                        completed_at = ?,
                        outcome_detail = 'Worker completed execution before cancellation took effect'
                    WHERE dispatch_id = ? AND status IN ('CANCEL_REQUESTED', 'CANCEL_DELIVERED', 'CANCEL_ACKNOWLEDGED', 'CANCEL_OUTCOME_UNKNOWN')
                    """,
                    (now, dispatch_id),
                )
            self._fire_persistence_checkpoint(
                PersistenceFaultCheckpoint.BEFORE_COMMIT,
                {"op": "ingest_worker_result", "dispatch_id": dispatch_id},
            )
        self._fire_persistence_checkpoint(
            PersistenceFaultCheckpoint.AFTER_COMMIT,
            {"op": "ingest_worker_result", "dispatch_id": dispatch_id},
        )
        self._record_db_tx_latency("ingest_worker_result", t0_ns)

        decision = "ACCEPTED_CANCEL_RACE_COMPLETED" if cancel_race else "ACCEPTED"
        self.record_operational_event(
            category="RESULT",
            event_type="RESULT_ACCEPTED_CANCEL_RACE" if cancel_race else "RESULT_ACCEPTED",
            summary=f"Persisted result {result_id} ({decision}) for dispatch {dispatch_id}",
            task_id=task_id,
            attempt_number=int(attempt_number),
            dispatch_id=dispatch_id,
            worker_id=worker_id,
            details={"result_id": result_id, "result_digest": result_digest},
        )
        return ResultIngestionDecision(
            decision=decision,
            result_id=result_id,
            task_id=task_id,
            attempt_number=int(attempt_number),
            dispatch_id=dispatch_id,
            result_digest=result_digest,
        )

    def update_result_validation_status(
        self, task_id: str, attempt_number: int, dispatch_id: str, validation_status: str
    ) -> None:
        with self._conn:
            self._conn.execute(
                """
                UPDATE task_results
                SET validation_status = ?
                WHERE task_id = ? AND attempt_number = ? AND dispatch_id = ?
                """,
                (validation_status, task_id, int(attempt_number), dispatch_id),
            )

    def get_task_results(self, task_id: str) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM task_results WHERE task_id = ? ORDER BY attempt_number ASC",
            (task_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_task_result_by_dispatch(self, dispatch_id: str) -> Optional[dict[str, Any]]:
        row = self._conn.execute(
            "SELECT * FROM task_results WHERE dispatch_id = ? LIMIT 1",
            (dispatch_id,),
        ).fetchone()
        return dict(row) if row else None

    def get_unfinalized_results(self) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM task_results WHERE validation_status IN ('RECEIVED', '') ORDER BY rowid ASC"
        ).fetchall()
        return [dict(r) for r in rows]

    def get_result_conflicts(self, task_id: Optional[str] = None) -> list[dict[str, Any]]:
        if task_id:
            rows = self._conn.execute(
                "SELECT * FROM task_result_conflicts WHERE task_id = ? ORDER BY rowid ASC",
                (task_id,),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM task_result_conflicts ORDER BY rowid ASC"
            ).fetchall()
        return [dict(r) for r in rows]

    # --- Workstream C: Worker Health State Persistence ---
    def record_worker_health(
        self,
        worker_id: str,
        health_state: str,
        *,
        last_heartbeat_at: Optional[float] = None,
        last_heartbeat_mono: Optional[float] = None,
        missed_heartbeats: int = 0,
        active_task_id: Optional[str] = None,
        active_dispatch_id: Optional[str] = None,
        details: Optional[dict[str, Any]] = None,
    ) -> None:
        now = utc_now_iso()
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO worker_health (
                    worker_id, health_state, last_heartbeat_at, last_heartbeat_mono,
                    missed_heartbeats, active_task_id, active_dispatch_id,
                    state_changed_at, details_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(worker_id) DO UPDATE SET
                    health_state = excluded.health_state,
                    last_heartbeat_at = COALESCE(excluded.last_heartbeat_at, worker_health.last_heartbeat_at),
                    last_heartbeat_mono = COALESCE(excluded.last_heartbeat_mono, worker_health.last_heartbeat_mono),
                    missed_heartbeats = excluded.missed_heartbeats,
                    active_task_id = excluded.active_task_id,
                    active_dispatch_id = excluded.active_dispatch_id,
                    state_changed_at = excluded.state_changed_at,
                    details_json = excluded.details_json
                """,
                (
                    worker_id,
                    health_state,
                    last_heartbeat_at,
                    last_heartbeat_mono,
                    missed_heartbeats,
                    active_task_id,
                    active_dispatch_id,
                    now,
                    json.dumps(details or {}),
                ),
            )

    def get_worker_health_records(self) -> list[dict[str, Any]]:
        rows = self._conn.execute("SELECT * FROM worker_health ORDER BY worker_id ASC").fetchall()
        return [dict(r) for r in rows]

    # --- Workstream F: Partial & Completed Artifact Transfer Persistence ---
    def upsert_artifact_transfer(
        self,
        *,
        task_id: str,
        attempt_number: int,
        dispatch_id: str,
        artifact_id: str,
        relative_path: str,
        expected_sha256: str,
        expected_length: int,
        total_chunks: int,
        received_chunk_indices: list[int],
        bytes_written: int,
        temp_path: str,
        status: str,
        committed_path: Optional[str] = None,
    ) -> str:
        now = utc_now_iso()
        tid = f"xfer_{uuid.uuid4().hex[:12]}"
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO artifact_transfers (
                    transfer_id, task_id, attempt_number, dispatch_id, artifact_id,
                    relative_path, expected_sha256, expected_length, total_chunks,
                    received_chunks, received_chunk_indices_json, bytes_written,
                    temp_path, committed_path, status, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(task_id, attempt_number, dispatch_id, artifact_id) DO UPDATE SET
                    received_chunks = excluded.received_chunks,
                    received_chunk_indices_json = excluded.received_chunk_indices_json,
                    bytes_written = excluded.bytes_written,
                    temp_path = excluded.temp_path,
                    committed_path = COALESCE(excluded.committed_path, artifact_transfers.committed_path),
                    status = excluded.status,
                    updated_at = excluded.updated_at
                """,
                (
                    tid,
                    task_id,
                    int(attempt_number),
                    dispatch_id,
                    artifact_id,
                    relative_path,
                    expected_sha256,
                    int(expected_length),
                    int(total_chunks),
                    len(received_chunk_indices),
                    json.dumps(sorted(set(received_chunk_indices))),
                    int(bytes_written),
                    temp_path,
                    committed_path,
                    status,
                    now,
                ),
            )
        return tid

    def get_artifact_transfers(self, task_id: Optional[str] = None) -> list[dict[str, Any]]:
        if task_id:
            rows = self._conn.execute(
                "SELECT * FROM artifact_transfers WHERE task_id = ? ORDER BY rowid ASC",
                (task_id,),
            ).fetchall()
        else:
            rows = self._conn.execute("SELECT * FROM artifact_transfers ORDER BY rowid ASC").fetchall()
        return [dict(r) for r in rows]

    # --- Stage 0.6.26 IPC Session Metadata Persistence (Non-Secret) ---
    def upsert_ipc_session(self, meta: dict[str, Any]) -> None:
        now = utc_now_iso()
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO ipc_sessions (
                    session_id, worker_id, role, state, capability_id, epoch,
                    parent_session_id, claimed_pid, authenticated, issued_at_iso,
                    expires_at_epoch, invalidated_reason, authorized_dispatch_ids_json, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    role = excluded.role,
                    state = excluded.state,
                    epoch = excluded.epoch,
                    claimed_pid = COALESCE(excluded.claimed_pid, ipc_sessions.claimed_pid),
                    invalidated_reason = excluded.invalidated_reason,
                    authorized_dispatch_ids_json = excluded.authorized_dispatch_ids_json,
                    updated_at = excluded.updated_at
                """,
                (
                    str(meta["session_id"]),
                    str(meta["worker_id"]),
                    str(meta["role"]),
                    str(meta["state"]),
                    str(meta.get("capability_id") or ""),
                    int(meta.get("epoch") or 1),
                    meta.get("parent_session_id"),
                    meta.get("claimed_pid"),
                    1 if meta.get("authenticated", True) else 0,
                    str(meta.get("issued_at_iso") or now),
                    float(meta.get("expires_at_epoch") or 0.0),
                    meta.get("invalidated_reason"),
                    json.dumps(list(meta.get("authorized_dispatch_ids") or [])),
                    now,
                ),
            )

    def get_ipc_session(self, session_id: str) -> Optional[dict[str, Any]]:
        row = self._conn.execute(
            "SELECT * FROM ipc_sessions WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        if row is None:
            return None
        d = dict(row)
        d["authenticated"] = bool(d["authenticated"])
        d["authorized_dispatch_ids"] = json.loads(d.pop("authorized_dispatch_ids_json") or "[]")
        return d

    def list_ipc_sessions(self) -> list[dict[str, Any]]:
        rows = self._conn.execute("SELECT * FROM ipc_sessions ORDER BY rowid ASC").fetchall()
        out = []
        for row in rows:
            d = dict(row)
            d["authenticated"] = bool(d["authenticated"])
            d["authorized_dispatch_ids"] = json.loads(d.pop("authorized_dispatch_ids_json") or "[]")
            out.append(d)
        return out

    # --- Workstream H: Structured Operational Event History ---
    def record_operational_event(
        self,
        *,
        category: str,
        event_type: str,
        summary: str,
        task_id: Optional[str] = None,
        attempt_number: Optional[int] = None,
        dispatch_id: Optional[str] = None,
        worker_id: Optional[str] = None,
        cancel_request_id: Optional[str] = None,
        details: Optional[dict[str, Any]] = None,
    ) -> OperationalEventRecord:
        self._fire_persistence_checkpoint(
            PersistenceFaultCheckpoint.EVENT_RECORDING,
            {"category": category, "event_type": event_type, "task_id": task_id, "dispatch_id": dispatch_id},
        )
        evt = OperationalEventRecord(
            event_id=f"opevt_{uuid.uuid4().hex[:12]}",
            category=category,
            event_type=event_type,
            summary=summary,
            task_id=task_id,
            attempt_number=attempt_number,
            dispatch_id=dispatch_id,
            worker_id=worker_id,
            cancel_request_id=cancel_request_id,
            details=details or {},
        )
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO operational_events (
                    event_id, category, event_type, task_id, attempt_number,
                    dispatch_id, worker_id, cancel_request_id, summary,
                    details_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    evt.event_id,
                    evt.category,
                    evt.event_type,
                    evt.task_id,
                    evt.attempt_number,
                    evt.dispatch_id,
                    evt.worker_id,
                    evt.cancel_request_id,
                    evt.summary,
                    json.dumps(evt.details),
                    evt.created_at,
                ),
            )
        return evt

    def get_operational_events(
        self,
        *,
        task_id: Optional[str] = None,
        category: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> list[OperationalEventRecord]:
        clauses = []
        params: list[Any] = []
        if task_id:
            clauses.append("task_id = ?")
            params.append(task_id)
        if category:
            clauses.append("category = ?")
            params.append(category)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        lim = f"LIMIT {int(limit)}" if limit is not None else ""
        rows = self._conn.execute(
            f"SELECT * FROM operational_events {where} ORDER BY rowid ASC {lim}",
            params,
        ).fetchall()
        return [
            OperationalEventRecord(
                event_id=r["event_id"],
                category=r["category"],
                event_type=r["event_type"],
                summary=r["summary"],
                task_id=r["task_id"],
                attempt_number=r["attempt_number"],
                dispatch_id=r["dispatch_id"],
                worker_id=r["worker_id"],
                cancel_request_id=r["cancel_request_id"],
                details=json.loads(r["details_json"]) if r["details_json"] else {},
                created_at=r["created_at"],
            )
            for r in rows
        ]

    @staticmethod
    def _row_to_task(row: sqlite3.Row) -> ControlPlaneTask:
        return ControlPlaneTask(
            task_id=row["task_id"],
            objective=row["objective"],
            status=ControlPlaneTaskStatus(row["status"]),
            attempt_count=row["attempt_count"],
            max_attempts=row["max_attempts"],
            metadata=json.loads(row["metadata_json"]) if row["metadata_json"] else {},
            result_reference=row["result_reference"],
            error_message=row["error_message"],
            blocker_reason=row["blocker_reason"],
            is_recovered=bool(row["is_recovered"]),
            recovery_count=row["recovery_count"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _row_to_attempt(row: sqlite3.Row) -> TaskAttempt:
        keys = set(row.keys())
        return TaskAttempt(
            attempt_id=row["attempt_id"],
            task_id=row["task_id"],
            attempt_number=row["attempt_number"],
            worker_id=row["worker_id"],
            dispatch_id=row["dispatch_id"],
            stream_id=row["stream_id"],
            status=AttemptStatus(row["status"]),
            dispatched_at=row["dispatched_at"],
            acknowledged_at=row["acknowledged_at"],
            completed_at=row["completed_at"],
            result_reference=row["result_reference"],
            error_message=row["error_message"],
            dispatch_digest=row["dispatch_digest"] if "dispatch_digest" in keys else "",
            created_at=row["created_at"] if "created_at" in keys else "",
            cancel_request_id=row["cancel_request_id"] if "cancel_request_id" in keys else None,
        )
