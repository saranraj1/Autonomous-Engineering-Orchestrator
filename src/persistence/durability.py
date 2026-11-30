"""SQLite Persistence Durability Profiles, Fail-Closed Integrity Checks & Recovery Matrix (Stage 0.6.26 — Workstream B).

Documents and enforces explicit SQLite durability settings across every persistence store:
- TaskLifecycleStore (`control_plane.db`)
- WorkerExecutionLedger (`worker_ledger_<id>.db`)
- SecureStagingManager quota coordinator (`.aeo_staging_quotas_<hash>.db`)
- DatabaseManager (`src/persistence/database.py`)

HONEST BOUNDARY ON CRASH VS POWER LOSS:
- Process crash tests (`os._exit` / Windows `TerminateProcess`) exercise SQLite transaction
  atomicity and WAL journal rollback/recovery across OS process boundaries.
- They do NOT empirically establish hardware power-loss / disk-cache flush durability
  beyond OS `FlushFileBuffers` behavior configured by `PRAGMA synchronous = FULL`.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
import re
import sqlite3
from typing import Any, Dict, List, Optional, Tuple


def _validate_sql_identifier(ident: str, label: str = "identifier") -> str:
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", ident):
        raise ValueError(f"Invalid SQL {label}: '{ident}'")
    return ident


class DatabaseDurabilityError(RuntimeError):
    """Base error for fail-closed SQLite durability or integrity violations."""


class DatabaseIntegrityError(DatabaseDurabilityError):
    """Raised when an existing SQLite file fails header, quick_check, or integrity_check."""


class MissingMigrationError(DatabaseDurabilityError):
    """Raised when an existing database lacks required migrations/tables."""


class SchemaMismatchError(DatabaseDurabilityError):
    """Raised when an existing database schema does not match expected columns."""


SQLITE_MAGIC_HEADER = b"SQLite format 3\x00"


@dataclasses.dataclass(frozen=True)
class DurabilityProfile:
    """Explicit durability specification for one persistence domain."""

    domain: str
    store_name: str
    tables: Tuple[str, ...]
    journal_mode: str
    synchronous: str
    busy_timeout_ms: int
    foreign_keys: bool
    wal_autocheckpoint: int
    transaction_boundary: str
    tradeoff_note: str
    crash_assumption_boundary: str


DURABILITY_PROFILES: Dict[str, DurabilityProfile] = {
    "task_lifecycle": DurabilityProfile(
        domain="task_lifecycle",
        store_name="TaskLifecycleStore",
        tables=("control_plane_tasks", "task_lifecycle_events", "worker_health"),
        journal_mode="WAL",
        synchronous="FULL",
        busy_timeout_ms=5000,
        foreign_keys=True,
        wal_autocheckpoint=100,
        transaction_boundary="Single atomic SQLite transaction updating control_plane_tasks and inserting task_lifecycle_events together.",
        tradeoff_note="WAL+FULL preserves multi-reader concurrency while avoiding lost committed task state on CP crash at ~1-3ms extra commit latency vs WAL+NORMAL.",
        crash_assumption_boundary="Protects against Python exception abort and abrupt CP OS process termination; does not independently verify storage controller capacitor/fsync.",
    ),
    "dispatch_intent": DurabilityProfile(
        domain="dispatch_intent",
        store_name="TaskLifecycleStore",
        tables=("task_attempts",),
        journal_mode="WAL",
        synchronous="FULL",
        busy_timeout_ms=5000,
        foreign_keys=True,
        wal_autocheckpoint=100,
        transaction_boundary="Committed strictly BEFORE socket write (INTENT_PERSISTED with canonical dispatch_digest).",
        tradeoff_note="Extra synchronous commit prior to wire transmission prevents unrecorded in-flight dispatches if CP crashes mid-send.",
        crash_assumption_boundary="Process-crash consistent across SQLite WAL; socket transmission state relies on worker reconciliation if crash occurs between intent and send.",
    ),
    "transmission_state": DurabilityProfile(
        domain="transmission_state",
        store_name="TaskLifecycleStore",
        tables=("task_attempts",),
        journal_mode="WAL",
        synchronous="FULL",
        busy_timeout_ms=5000,
        foreign_keys=True,
        wal_autocheckpoint=100,
        transaction_boundary="Two-step update: TRANSMISSION_ATTEMPTED committed before socket write, then TRANSMITTED/ACKNOWLEDGED committed after send/TASK_ACCEPTED.",
        tradeoff_note="Accepts one additional disk commit per dispatch in exchange for closing the pre-send blind spot.",
        crash_assumption_boundary="TRANSMISSION_ATTEMPTED flags ambiguous socket writes for mandatory worker WORKER_STATE_QUERY reconciliation.",
    ),
    "worker_execution_ledger": DurabilityProfile(
        domain="worker_execution_ledger",
        store_name="WorkerExecutionLedger",
        tables=("worker_dispatches", "worker_dispatch_tombstones", "worker_task_watermarks", "worker_ledger_meta"),
        journal_mode="WAL",
        synchronous="FULL",
        busy_timeout_ms=5000,
        foreign_keys=False,
        wal_autocheckpoint=100,
        transaction_boundary="Atomic transaction on task acceptance (record_accepted), execution status change, result storage, and tombstone compaction.",
        tradeoff_note="WAL+FULL ensures worker deduplication truth and watermarks survive CP crash or worker reconnect; tombstone cap (4096) bounds file growth.",
        crash_assumption_boundary="Survives worker/CP restarts on local disk; horizon pruning (>4096 tombstones or >7d TTL) triggers fail-closed CP reconciliation.",
    ),
    "result_records": DurabilityProfile(
        domain="result_records",
        store_name="TaskLifecycleStore",
        tables=("task_results", "cancellation_requests"),
        journal_mode="WAL",
        synchronous="FULL",
        busy_timeout_ms=5000,
        foreign_keys=True,
        wal_autocheckpoint=100,
        transaction_boundary="Result validation metadata, verification stage, task transition, and provenance linkage committed atomically after artifact SHA-256 commit.",
        tradeoff_note="Requires staging commit before DB result finalization so stale/incomplete results never mark tasks COMPLETED.",
        crash_assumption_boundary="Pre-commit crash leaves task OUTCOME_UNKNOWN/RESULT_STAGED until local reconciliation finalizes from disk.",
    ),
    "artifact_quota_reservations": DurabilityProfile(
        domain="artifact_quota_reservations",
        store_name="SecureStagingManager",
        tables=("artifact_quota_reservations", "artifact_attempt_committed"),
        journal_mode="WAL",
        synchronous="FULL",
        busy_timeout_ms=30000,
        foreign_keys=False,
        wal_autocheckpoint=100,
        transaction_boundary="Explicit BEGIN IMMEDIATE transaction on dedicated quota SQLite DB coordinating concurrent staging writers.",
        tradeoff_note="30s busy_timeout + BEGIN IMMEDIATE eliminates multi-process quota TOCTOU races without coarse OS lock files.",
        crash_assumption_boundary="Orphaned active partial reservations from crashed attempts are reclaimed deterministically by startup cleanup.",
    ),
    "artifact_transfer_state": DurabilityProfile(
        domain="artifact_transfer_state",
        store_name="TaskLifecycleStore",
        tables=("artifact_transfers",),
        journal_mode="WAL",
        synchronous="FULL",
        busy_timeout_ms=5000,
        foreign_keys=True,
        wal_autocheckpoint=100,
        transaction_boundary="Attempt-scoped transfer tracking row created/updated as chunks arrive, interrupted partials cleaned up or marked INTERRUPTED.",
        tradeoff_note="WAL allows startup recovery to inspect interrupted transfers without blocking staging.",
        crash_assumption_boundary="Interrupted chunk streams never promote partial files to canonical targets because final rename requires SHA-256 match.",
    ),
    "operational_events": DurabilityProfile(
        domain="operational_events",
        store_name="TaskLifecycleStore",
        tables=("operational_events", "ipc_sessions", "provenance_events"),
        journal_mode="WAL",
        synchronous="FULL",
        busy_timeout_ms=5000,
        foreign_keys=True,
        wal_autocheckpoint=100,
        transaction_boundary="BEGIN IMMEDIATE hash-linked insert for provenance_events; committed event rows for recovery, auth failures, and sessions.",
        tradeoff_note="Serialized provenance chain guarantees deterministic ordering and tamper detection across concurrent threads/processes.",
        crash_assumption_boundary="Local hash chain detects partial DB corruption or missing records; cannot defend against attacker rewriting entire DB + anchor.",
    ),
}


RECOVERY_MATRIX: List[Dict[str, str]] = [
    {
        "domain": "task_lifecycle",
        "boundary": "Task creation or state transition commit",
        "pre_commit_crash": "Prior task status preserved cleanly; partial transition rolled back by SQLite.",
        "post_commit_crash": "New task status durable; startup transitions non-terminal active work to OUTCOME_UNKNOWN.",
        "recovery_action": "startup() inspects active tasks and initiates worker reconciliation.",
        "fail_closed_condition": "Corrupt control_plane.db or schema mismatch aborts startup instead of overwriting.",
    },
    {
        "domain": "dispatch_intent",
        "boundary": "BEFORE/AFTER_INTENT_COMMIT prior to IPC send",
        "pre_commit_crash": "Task remains QUEUED with zero attempt row.",
        "post_commit_crash": "Attempt recorded INTENT_PERSISTED; never transmitted.",
        "recovery_action": "startup() safely rolls intent back to QUEUED without risking duplicate execution.",
        "fail_closed_condition": "Conflicting dispatch_id or missing digest fails dispatch/recovery.",
    },
    {
        "domain": "transmission_state",
        "boundary": "BEFORE/AFTER_SOCKET_SEND (TRANSMISSION_ATTEMPTED)",
        "pre_commit_crash": "Intent rolled back if not yet marked TRANSMISSION_ATTEMPTED.",
        "post_commit_crash": "Attempt marked OUTCOME_UNKNOWN; never blindly re-queued.",
        "recovery_action": "reconcile_with_worker() queries WORKER_STATE_QUERY before retry or result adoption.",
        "fail_closed_condition": "Compaction horizon exceeded or unreachable worker keeps task OUTCOME_UNKNOWN.",
    },
    {
        "domain": "worker_execution_ledger",
        "boundary": "record_accepted / update_status / compaction",
        "pre_commit_crash": "Dispatch stays unseen/prior state; no torn JSON payload or split watermark.",
        "post_commit_crash": "Worker remembers dispatch_digest + result across CP crash and worker reconnect.",
        "recovery_action": "Worker replays deduplicated result or rejects conflicting digest deterministically.",
        "fail_closed_condition": "Corrupt worker ledger DB raises DatabaseIntegrityError on startup.",
    },
    {
        "domain": "result_records",
        "boundary": "RESULT_PERSISTENCE / BEFORE_FINAL_RESULT_COMMIT",
        "pre_commit_crash": "Artifacts may exist committed in staging, while task remains OUTCOME_UNKNOWN.",
        "post_commit_crash": "Result row and COMPLETED/FAILED task status durable; duplicate submissions idempotent.",
        "recovery_action": "reconcile_local_results() or worker replay validates staged SHA-256 and finalizes.",
        "fail_closed_condition": "Artifact digest mismatch or conflicting result digest triggers STALE/CONFLICTING rejection.",
    },
    {
        "domain": "artifact_quota_reservations",
        "boundary": "QUOTA_RESERVATION / QUOTA_RELEASE",
        "pre_commit_crash": "Reservation never inserted; total committed bytes unchanged.",
        "post_commit_crash": "Orphaned partial reservation retained until startup cleanup reclaims it.",
        "recovery_action": "recover_partial_transfers() deletes uncommitted .partial-* files and releases partial quota.",
        "fail_closed_condition": "Exhausted byte/file/transfer limit rejects incoming chunk with ResourceQuotaExceededError.",
    },
    {
        "domain": "artifact_transfer_state",
        "boundary": "MID_ARTIFACT_TRANSFER / BEFORE_STAGING_COMMIT",
        "pre_commit_crash": "Only .partial-* temp file exists; canonical artifact path remains clean.",
        "post_commit_crash": "Transfer marked INTERRUPTED in SQLite or staged atomically after SHA-256 verification.",
        "recovery_action": "Uncommitted partial temp files swept cleanly; committed artifacts preserved.",
        "fail_closed_condition": "SHA-256 or byte-length mismatch aborts commit and deletes temp file.",
    },
    {
        "domain": "operational_events",
        "boundary": "EVENT_RECORDING / provenance_events append",
        "pre_commit_crash": "Chain tip unchanged; prior seq_no and event_digest remain contiguous.",
        "post_commit_crash": "Contiguous hash-linked event durable with deterministic seq_no.",
        "recovery_action": "verify_provenance_chain() validates entire hash chain and semantic invariants on audit/startup.",
        "fail_closed_condition": "Broken prev_digest, edited row, missing predecessor, or stage downgrade fails verification.",
    },
]


def verify_sqlite_file_header(db_path: str | Path) -> None:
    """Fail-closed check that an existing non-empty SQLite file starts with SQLite format 3 header."""
    if str(db_path) == ":memory:" or str(db_path).startswith("file:"):
        return
    p = Path(db_path)
    if not p.exists():
        return
    size = p.stat().st_size
    if size == 0:
        return
    with p.open("rb") as fh:
        header = fh.read(16)
    if len(header) < 16 or header != SQLITE_MAGIC_HEADER:
        raise DatabaseIntegrityError(
            f"Existing database file '{p}' is corrupt or not a valid SQLite 3 database (invalid header)."
        )


def apply_sqlite_durability(
    conn: sqlite3.Connection,
    *,
    is_memory: bool = False,
    journal_mode: str = "WAL",
    synchronous: str = "FULL",
    busy_timeout_ms: int = 5000,
    foreign_keys: bool = True,
    wal_autocheckpoint: int = 100,
) -> Dict[str, Any]:
    """Applies standardized durability PRAGMAs in lock-safe order and returns effective values."""
    conn.execute(f"PRAGMA busy_timeout = {int(busy_timeout_ms)};")
    conn.execute(f"PRAGMA foreign_keys = {'ON' if foreign_keys else 'OFF'};")
    if not is_memory:
        try:
            conn.execute(f"PRAGMA journal_mode = {journal_mode};")
        except sqlite3.OperationalError:
            # Another connection already holds a transient lock switching mode; busy_timeout handled above
            pass
        conn.execute(f"PRAGMA synchronous = {synchronous};")
        conn.execute(f"PRAGMA wal_autocheckpoint = {int(wal_autocheckpoint)};")
    else:
        conn.execute(f"PRAGMA synchronous = {synchronous};")

    return inspect_sqlite_pragmas(conn)


def inspect_sqlite_pragmas(conn: sqlite3.Connection) -> Dict[str, Any]:
    """Returns effective PRAGMA durability settings from an open SQLite connection."""
    jm = conn.execute("PRAGMA journal_mode;").fetchone()
    syn = conn.execute("PRAGMA synchronous;").fetchone()
    bt = conn.execute("PRAGMA busy_timeout;").fetchone()
    fk = conn.execute("PRAGMA foreign_keys;").fetchone()
    ac = conn.execute("PRAGMA wal_autocheckpoint;").fetchone()
    uv = conn.execute("PRAGMA user_version;").fetchone()
    return {
        "journal_mode": str(jm[0]).upper() if jm else "UNKNOWN",
        "synchronous": int(syn[0]) if syn else -1,
        "busy_timeout_ms": int(bt[0]) if bt else 0,
        "foreign_keys": bool(fk[0]) if fk else False,
        "wal_autocheckpoint": int(ac[0]) if ac else -1,
        "user_version": int(uv[0]) if uv else 0,
    }


def checkpoint_wal(
    conn: sqlite3.Connection,
    *,
    mode: str = "TRUNCATE",
) -> Tuple[int, int, int]:
    """Triggers explicit SQLite WAL checkpoint and returns (busy, log_frames, checkpointed_frames)."""
    safe_mode = mode.upper()
    if safe_mode not in {"PASSIVE", "FULL", "RESTART", "TRUNCATE"}:
        raise ValueError(f"Unsupported WAL checkpoint mode: {mode}")
    row = conn.execute(f"PRAGMA wal_checkpoint({safe_mode});").fetchone()
    if not row:
        return (0, 0, 0)
    return (int(row[0]), int(row[1]), int(row[2]))


def check_sqlite_integrity(conn: sqlite3.Connection) -> None:
    """Runs PRAGMA quick_check and integrity_check; fails closed with DatabaseIntegrityError."""
    try:
        rows = conn.execute("PRAGMA integrity_check;").fetchall()
    except sqlite3.DatabaseError as exc:
        raise DatabaseIntegrityError(f"SQLite integrity_check failed: {exc}") from exc
    if not rows or len(rows) != 1 or str(rows[0][0]).lower() != "ok":
        details = "; ".join(str(r[0]) for r in (rows or [("unknown error",)])[:5])
        raise DatabaseIntegrityError(f"SQLite integrity_check reported corruption: {details}")


def validate_existing_schema(
    conn: sqlite3.Connection,
    *,
    expected_tables: Dict[str, set[str]],
    min_user_version: Optional[int] = None,
    version_table: Optional[str] = None,
    min_table_version: Optional[int] = None,
) -> None:
    """Validates an existing populated SQLite database against expected tables, columns, and versions."""
    existing_tables = {
        str(r[0])
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
    }
    if not existing_tables:
        return

    if min_user_version is not None:
        uv_row = conn.execute("PRAGMA user_version;").fetchone()
        uv = int(uv_row[0]) if uv_row else 0
        if uv < min_user_version:
            raise MissingMigrationError(
                f"Existing database user_version={uv} < required {min_user_version}"
            )

    if version_table is not None:
        if version_table not in existing_tables:
            raise MissingMigrationError(
                f"Existing database is missing migration version table '{version_table}'"
            )
        safe_vt = _validate_sql_identifier(version_table, "version_table")
        if min_table_version is not None:
            row = conn.execute(f"SELECT MAX(version) FROM {safe_vt}").fetchone()
            cur_v = int(row[0]) if row and row[0] is not None else 0
            if cur_v < min_table_version:
                raise MissingMigrationError(
                    f"Database schema version {cur_v} in '{version_table}' < required {min_table_version}"
                )

    for tbl, req_cols in expected_tables.items():
        if tbl not in existing_tables:
            raise SchemaMismatchError(
                f"Existing database is missing required table '{tbl}' (found: {sorted(existing_tables)})"
            )
        safe_tbl = _validate_sql_identifier(tbl, "table")
        actual_cols = {
            str(r[1]) for r in conn.execute(f"PRAGMA table_info({safe_tbl})").fetchall()
        }
        missing = sorted(req_cols - actual_cols)
        if missing:
            raise SchemaMismatchError(
                f"Existing table '{tbl}' is missing required columns: {missing}"
            )


def safe_existing_db_preflight(
    db_path: str | Path,
    conn: sqlite3.Connection,
    *,
    min_user_version: Optional[int] = None,
    version_table: Optional[str] = None,
    min_table_version: Optional[int] = None,
) -> bool:
    """Runs integrity check and migration-table preflight ONLY when opening a non-empty existing DB.

    Returns True if pre-existing tables were present before this connection initialized schema.
    """
    check_sqlite_integrity(conn)
    existing_tables = {
        str(r[0])
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
    }
    if not existing_tables:
        return False

    if version_table is not None:
        if version_table not in existing_tables:
            raise MissingMigrationError(
                f"Populated database '{db_path}' lacks required migration table '{version_table}'"
            )
        safe_vt = _validate_sql_identifier(version_table, "version_table")
        if min_table_version is not None:
            row = conn.execute(f"SELECT MAX(version) FROM {safe_vt}").fetchone()
            cur_v = int(row[0]) if row and row[0] is not None else 0
            if cur_v < min_table_version:
                raise MissingMigrationError(
                    f"Populated database '{db_path}' version {cur_v} < required {min_table_version}"
                )
    if min_user_version is not None:
        uv = int(conn.execute("PRAGMA user_version;").fetchone()[0])
        if uv < min_user_version:
            raise MissingMigrationError(
                f"Populated database '{db_path}' user_version={uv} < required {min_user_version}"
            )
    return True
