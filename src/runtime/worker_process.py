"""Standalone Worker OS Process Entrypoint (Stage 0.6.23 - 0.6.25).

Runs as an independent OS process communicating with AEO Control Plane exclusively
through the 24-byte wire framing loopback IPC transport.

STRICT CONFINEMENT & HONESTY INVARIANTS:
  - Does NOT import or access control-plane SQLite database, `src.tasks`, or `src.orchestration`.
  - Does NOT execute arbitrary task-supplied or candidate code.
  - Operates as a separate process (distinct PID) under the same unprivileged user.
  - Maintains its own worker-side bounded SQLite ledger (`--state-dir`) keyed by
    `dispatch_id` for idempotent deduplication, conflict rejection, cooperative
    cancellation truth, and `WORKER_STATE_QUERY` reconciliation.
"""

from __future__ import annotations

import argparse
import base64
import datetime
import hashlib
import json
import os
from pathlib import Path
import select
import sqlite3
import sys
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from src.bridge.fault_injection import FaultCheckpoint, FaultInjector, PersistenceFaultCheckpoint
from src.bridge.messages import (
    AppMessageType,
    DispatchPayload,
    compute_dispatch_digest,
    compute_result_digest,
)
from src.bridge.session_auth import SessionAuthenticationError, sanitize_secret_free
from src.bridge.transport import TransportClosedError, TransportTimeoutError
from src.persistence.durability import (
    apply_sqlite_durability,
    check_sqlite_integrity,
    checkpoint_wal,
    inspect_sqlite_pragmas,
    verify_sqlite_file_header,
)
from src.runtime.ipc_client import WorkerIpcClient
from src.runtime.simulated_worker import SimulationMode
from src.runtime.worker_interface import WorkerStatus


CHUNK_SIZE: int = 16384  # 16 KB chunks serialized as Base64 JSON inside BridgeFrame.DATA


TERMINAL_LEDGER_STATUSES = frozenset({"COMPLETED", "FAILED", "TIMEOUT", "CANCELLED"})


class WorkerExecutionLedger:
    """Isolated worker-side bounded SQLite ledger with durable compaction & tombstones (Stage 0.6.25.1)."""

    def __init__(
        self,
        db_path: str | Path = ":memory:",
        max_entries: int = 256,
        max_tombstones: int = 4096,
        tombstone_ttl_seconds: Optional[float] = 7 * 86400.0,
        fault_injector: Optional[FaultInjector] = None,
    ) -> None:
        self.db_path = str(db_path)
        self.max_entries = max(1, int(max_entries))
        self.max_tombstones = max(0, int(max_tombstones))
        self.tombstone_ttl_seconds = (
            None if tombstone_ttl_seconds is None else max(0.0, float(tombstone_ttl_seconds))
        )
        self._fault_injector = fault_injector
        self._lock = threading.RLock()
        is_mem = self.db_path == ":memory:"
        if not is_mem:
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
            verify_sqlite_file_header(self.db_path)
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        apply_sqlite_durability(self._conn, is_memory=is_mem, foreign_keys=False)
        check_sqlite_integrity(self._conn)
        self._seq_counter = 0
        self._init_schema()

    def verify_integrity(self) -> None:
        with self._lock:
            check_sqlite_integrity(self._conn)

    def checkpoint_wal(self, mode: str = "TRUNCATE") -> Tuple[int, int, int]:
        with self._lock:
            return checkpoint_wal(self._conn, mode=mode)

    def get_durability_status(self) -> Dict[str, Any]:
        with self._lock:
            return inspect_sqlite_pragmas(self._conn)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _init_schema(self) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS worker_dispatches (
                    dispatch_id TEXT PRIMARY KEY,
                    dispatch_digest TEXT NOT NULL,
                    task_id TEXT NOT NULL,
                    attempt_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    execution_count INTEGER NOT NULL DEFAULT 1,
                    cancel_request_id TEXT,
                    result_id TEXT,
                    result_digest TEXT,
                    result_payload_json TEXT,
                    artifacts_b64_json TEXT,
                    completed_at TEXT,
                    reconciled INTEGER NOT NULL DEFAULT 0,
                    seq_order INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            cols = {
                row["name"]
                for row in self._conn.execute("PRAGMA table_info(worker_dispatches)").fetchall()
            }
            if "completed_at" not in cols:
                self._conn.execute("ALTER TABLE worker_dispatches ADD COLUMN completed_at TEXT")
            if "reconciled" not in cols:
                self._conn.execute(
                    "ALTER TABLE worker_dispatches ADD COLUMN reconciled INTEGER NOT NULL DEFAULT 0"
                )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS worker_dispatch_tombstones (
                    dispatch_id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL,
                    attempt_id TEXT NOT NULL,
                    dispatch_digest TEXT NOT NULL,
                    terminal_status TEXT NOT NULL,
                    execution_count INTEGER NOT NULL DEFAULT 1,
                    completed_at TEXT NOT NULL,
                    result_id TEXT,
                    result_digest TEXT,
                    cancel_request_id TEXT,
                    reconciled INTEGER NOT NULL DEFAULT 1,
                    compacted_at TEXT NOT NULL,
                    compacted_epoch REAL NOT NULL,
                    tombstone_expires_at REAL,
                    seq_order INTEGER NOT NULL
                )
                """
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_wd_tomb_task ON worker_dispatch_tombstones(task_id)"
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_wd_tomb_seq ON worker_dispatch_tombstones(seq_order)"
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_wd_tomb_exp ON worker_dispatch_tombstones(tombstone_expires_at)"
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS worker_task_watermarks (
                    task_id TEXT PRIMARY KEY,
                    max_attempt_id INTEGER NOT NULL,
                    latest_dispatch_id TEXT NOT NULL,
                    attempt_text TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS worker_ledger_meta (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    horizon_pruned INTEGER NOT NULL DEFAULT 0,
                    pruned_tombstone_count INTEGER NOT NULL DEFAULT 0,
                    last_pruned_at TEXT,
                    min_retained_seq_order INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            self._conn.execute(
                """
                INSERT OR IGNORE INTO worker_ledger_meta (
                    id, horizon_pruned, pruned_tombstone_count, min_retained_seq_order
                ) VALUES (1, 0, 0, 0)
                """
            )
            # Backfill watermarks on reopen if needed
            for table in ("worker_dispatch_tombstones", "worker_dispatches"):
                existing_rows = self._conn.execute(
                    f"SELECT task_id, attempt_id, dispatch_id FROM {table} ORDER BY seq_order ASC"
                ).fetchall()
                for er in existing_rows:
                    self._upsert_watermark_locked(er["task_id"], er["attempt_id"], er["dispatch_id"])

            r1 = self._conn.execute(
                "SELECT COALESCE(MAX(seq_order), 0) AS mx FROM worker_dispatches"
            ).fetchone()
            r2 = self._conn.execute(
                "SELECT COALESCE(MAX(seq_order), 0) AS mx FROM worker_dispatch_tombstones"
            ).fetchone()
            r3 = self._conn.execute(
                "SELECT COALESCE(min_retained_seq_order, 0) AS mx FROM worker_ledger_meta WHERE id = 1"
            ).fetchone()
            self._seq_counter = max(
                int(r1["mx"]) if r1 else 0,
                int(r2["mx"]) if r2 else 0,
                int(r3["mx"]) if r3 else 0,
            )

    @staticmethod
    def _now() -> str:
        return datetime.datetime.now(datetime.timezone.utc).isoformat()

    @staticmethod
    def _now_epoch(now_epoch: Optional[float] = None) -> float:
        return time.time() if now_epoch is None else float(now_epoch)

    @staticmethod
    def _parse_int_attempt(attempt_id: int | str) -> Tuple[bool, int]:
        try:
            return True, int(attempt_id)
        except (TypeError, ValueError):
            return False, 0

    def _upsert_watermark_locked(
        self, task_id: str, attempt_id: int | str, dispatch_id: str
    ) -> None:
        now = self._now()
        is_int, att_num = self._parse_int_attempt(attempt_id)
        row = self._conn.execute(
            "SELECT max_attempt_id, latest_dispatch_id, attempt_text FROM worker_task_watermarks WHERE task_id = ?",
            (task_id,),
        ).fetchone()
        if row is None:
            self._conn.execute(
                """
                INSERT INTO worker_task_watermarks (
                    task_id, max_attempt_id, latest_dispatch_id, attempt_text, updated_at
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (task_id, att_num if is_int else 0, dispatch_id, str(attempt_id), now),
            )
            return
        cur_max = int(row["max_attempt_id"])
        if is_int:
            if att_num > cur_max:
                self._conn.execute(
                    """
                    UPDATE worker_task_watermarks
                    SET max_attempt_id = ?, latest_dispatch_id = ?, attempt_text = ?, updated_at = ?
                    WHERE task_id = ?
                    """,
                    (att_num, dispatch_id, str(attempt_id), now, task_id),
                )
        else:
            self._conn.execute(
                """
                UPDATE worker_task_watermarks
                SET latest_dispatch_id = ?, attempt_text = ?, updated_at = ?
                WHERE task_id = ?
                """,
                (dispatch_id, str(attempt_id), now, task_id),
            )

    def get_active_entry(self, dispatch_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM worker_dispatches WHERE dispatch_id = ?",
                (dispatch_id,),
            ).fetchone()
            return self._row_to_dict(row) if row else None

    def get_tombstone(
        self, dispatch_id: str, *, now_epoch: Optional[float] = None
    ) -> Optional[dict[str, Any]]:
        with self._lock:
            if self.tombstone_ttl_seconds is not None:
                with self._conn:
                    self._prune_expired_tombstones_locked(now_epoch=now_epoch)
            row = self._conn.execute(
                "SELECT * FROM worker_dispatch_tombstones WHERE dispatch_id = ?",
                (dispatch_id,),
            ).fetchone()
            return self._tombstone_to_dict(row) if row else None

    def get_entry(
        self, dispatch_id: str, *, now_epoch: Optional[float] = None
    ) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM worker_dispatches WHERE dispatch_id = ?",
                (dispatch_id,),
            ).fetchone()
            if row is not None:
                return self._row_to_dict(row)
            return self.get_tombstone(dispatch_id, now_epoch=now_epoch)

    def get_watermark(self, task_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM worker_task_watermarks WHERE task_id = ?",
                (task_id,),
            ).fetchone()
            if row is None:
                return None
            return {
                "task_id": row["task_id"],
                "max_attempt_id": int(row["max_attempt_id"]),
                "latest_dispatch_id": row["latest_dispatch_id"],
                "attempt_text": row["attempt_text"],
                "updated_at": row["updated_at"],
            }

    def get_latest_attempt_for_task(self, task_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM worker_dispatches WHERE task_id = ? ORDER BY seq_order DESC",
                (task_id,),
            ).fetchall()
            if rows:
                return self._row_to_dict(rows[0])
            if self.tombstone_ttl_seconds is not None:
                with self._conn:
                    self._prune_expired_tombstones_locked()
            trows = self._conn.execute(
                "SELECT * FROM worker_dispatch_tombstones WHERE task_id = ? ORDER BY seq_order DESC",
                (task_id,),
            ).fetchall()
            if trows:
                return self._tombstone_to_dict(trows[0])
            return None

    def has_conflicting_attempt(
        self, task_id: str, attempt_id: int | str, dispatch_id: str
    ) -> Optional[str]:
        """Checks monotonic/uniqueness invariant across active records, tombstones, and watermarks."""
        with self._lock:
            if self.tombstone_ttl_seconds is not None:
                with self._conn:
                    self._prune_expired_tombstones_locked()
            active_rows = self._conn.execute(
                "SELECT dispatch_id, attempt_id FROM worker_dispatches WHERE task_id = ?",
                (task_id,),
            ).fetchall()
            tomb_rows = self._conn.execute(
                "SELECT dispatch_id, attempt_id FROM worker_dispatch_tombstones WHERE task_id = ?",
                (task_id,),
            ).fetchall()
            inc_is_int, inc_num = self._parse_int_attempt(attempt_id)

            for r in (*active_rows, *tomb_rows):
                existing_disp = r["dispatch_id"]
                if existing_disp == dispatch_id:
                    continue
                existing_att = r["attempt_id"]
                if str(existing_att) == str(attempt_id):
                    return (
                        f"Attempt ({task_id}, #{attempt_id}) already accepted under "
                        f"different dispatch_id '{existing_disp}'"
                    )
                if inc_is_int:
                    try:
                        if inc_num < int(existing_att):
                            return (
                                f"Stale attempt {inc_num} rejected: worker already saw "
                                f"attempt {int(existing_att)} for task {task_id}"
                            )
                    except (TypeError, ValueError):
                        pass

            wm = self.get_watermark(task_id)
            if wm is not None:
                max_att = int(wm["max_attempt_id"])
                if inc_is_int:
                    if inc_num < max_att:
                        return (
                            f"Stale attempt {inc_num} rejected: worker watermark already reached "
                            f"attempt {max_att} for task {task_id}"
                        )
                    if inc_num == max_att and wm["latest_dispatch_id"] != dispatch_id:
                        return (
                            f"Attempt ({task_id}, #{attempt_id}) already recorded under "
                            f"different dispatch_id '{wm['latest_dispatch_id']}'"
                        )
                elif wm["attempt_text"] == str(attempt_id) and wm["latest_dispatch_id"] != dispatch_id:
                    return (
                        f"Attempt ({task_id}, #{attempt_id}) already recorded under "
                        f"different dispatch_id '{wm['latest_dispatch_id']}'"
                    )
            return None

    def check_dispatch_eligibility(
        self,
        task_id: str,
        attempt_id: int | str,
        dispatch_id: str,
        dispatch_digest: str,
        *,
        now_epoch: Optional[float] = None,
    ) -> Tuple[str, str, Optional[dict[str, Any]]]:
        """Evaluates incoming dispatch against active ledger, tombstones, watermarks, and retention horizon."""
        with self._lock:
            existing = self.get_entry(dispatch_id, now_epoch=now_epoch)
            if existing is not None:
                if existing["dispatch_digest"] != dispatch_digest:
                    return (
                        "DISPATCH_CONFLICT",
                        f"Conflicting payload digest for dispatch '{dispatch_id}'",
                        existing,
                    )
                if existing.get("compacted"):
                    return (
                        "ALREADY_EXECUTED_COMPACTED",
                        (
                            f"Dispatch '{dispatch_id}' already reached terminal status "
                            f"{existing['terminal_status']} and was compacted to tombstone"
                        ),
                        existing,
                    )
                return ("EXISTING_ACTIVE_OR_RETAINED", "ok", existing)

            conflict = self.has_conflicting_attempt(task_id, attempt_id, dispatch_id)
            if conflict is not None:
                err_code = "STALE_ATTEMPT" if "Stale attempt" in conflict else "DISPATCH_CONFLICT"
                return (err_code, conflict, None)

            wm = self.get_watermark(task_id)
            if wm is not None and self.is_horizon_exceeded():
                inc_is_int, inc_num = self._parse_int_attempt(attempt_id)
                same_dispatch_pruned = wm["latest_dispatch_id"] == dispatch_id
                older_or_equal_pruned = inc_is_int and inc_num <= int(wm["max_attempt_id"])
                if same_dispatch_pruned or older_or_equal_pruned:
                    return (
                        "COMPACTION_HORIZON_EXCEEDED",
                        (
                            f"Dispatch '{dispatch_id}' for task '{task_id}' exceeds finite "
                            f"tombstone retention horizon; failing closed without re-execution"
                        ),
                        wm,
                    )

            return ("ACCEPTABLE", "ok", None)

    def record_accepted(
        self,
        dispatch_id: str,
        dispatch_digest: str,
        task_id: str,
        attempt_id: int | str,
        *,
        now_epoch: Optional[float] = None,
    ) -> None:
        if self._fault_injector is not None:
            self._fault_injector.maybe_trigger(
                PersistenceFaultCheckpoint.WORKER_LEDGER_UPDATE,
                {"boundary": "BEFORE_COMMIT", "op": "record_accepted", "dispatch_id": dispatch_id, "task_id": task_id},
            )
        now = self._now()
        with self._lock, self._conn:
            self._seq_counter += 1
            self._conn.execute(
                """
                INSERT INTO worker_dispatches (
                    dispatch_id, dispatch_digest, task_id, attempt_id, status,
                    execution_count, reconciled, seq_order, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 'ACCEPTED', 1, 0, ?, ?, ?)
                """,
                (dispatch_id, dispatch_digest, task_id, str(attempt_id), self._seq_counter, now, now),
            )
            self._upsert_watermark_locked(task_id, attempt_id, dispatch_id)
            self._compact_if_over_capacity_locked(now_epoch=now_epoch)
        if self._fault_injector is not None:
            self._fault_injector.maybe_trigger(
                PersistenceFaultCheckpoint.WORKER_LEDGER_UPDATE,
                {"boundary": "AFTER_COMMIT", "op": "record_accepted", "dispatch_id": dispatch_id, "task_id": task_id},
            )

    def update_status(
        self,
        dispatch_id: str,
        status: str,
        *,
        cancel_request_id: Optional[str] = None,
        result_id: Optional[str] = None,
        result_digest: Optional[str] = None,
        result_payload: Optional[dict[str, Any]] = None,
        artifacts_b64: Optional[dict[str, str]] = None,
        completed_at: Optional[str] = None,
        reconciled: Optional[bool] = None,
        now_epoch: Optional[float] = None,
    ) -> None:
        if self._fault_injector is not None:
            self._fault_injector.maybe_trigger(
                PersistenceFaultCheckpoint.WORKER_LEDGER_UPDATE,
                {"boundary": "BEFORE_COMMIT", "op": "update_status", "dispatch_id": dispatch_id, "status": status},
            )
        now = self._now()
        eff_completed_at = completed_at or (now if status in TERMINAL_LEDGER_STATUSES else None)
        reconciled_int = None if reconciled is None else (1 if reconciled else 0)
        with self._lock, self._conn:
            self._conn.execute(
                """
                UPDATE worker_dispatches
                SET status = ?,
                    cancel_request_id = COALESCE(?, cancel_request_id),
                    result_id = COALESCE(?, result_id),
                    result_digest = COALESCE(?, result_digest),
                    result_payload_json = COALESCE(?, result_payload_json),
                    artifacts_b64_json = COALESCE(?, artifacts_b64_json),
                    completed_at = COALESCE(completed_at, ?),
                    reconciled = COALESCE(?, reconciled),
                    updated_at = ?
                WHERE dispatch_id = ?
                """,
                (
                    status,
                    cancel_request_id,
                    result_id,
                    result_digest,
                    json.dumps(result_payload) if result_payload is not None else None,
                    json.dumps(artifacts_b64) if artifacts_b64 is not None else None,
                    eff_completed_at,
                    reconciled_int,
                    now,
                    dispatch_id,
                ),
            )
            if status in TERMINAL_LEDGER_STATUSES:
                self._compact_if_over_capacity_locked(now_epoch=now_epoch)
        if self._fault_injector is not None:
            self._fault_injector.maybe_trigger(
                PersistenceFaultCheckpoint.WORKER_LEDGER_UPDATE,
                {"boundary": "AFTER_COMMIT", "op": "update_status", "dispatch_id": dispatch_id, "status": status},
            )

    def mark_reconciled(
        self,
        dispatch_ids: str | list[str] | tuple[str, ...] | set[str],
        *,
        now_epoch: Optional[float] = None,
    ) -> int:
        ids = [dispatch_ids] if isinstance(dispatch_ids, str) else [str(d) for d in dispatch_ids if d]
        if not ids:
            return 0
        now = self._now()
        updated = 0
        with self._lock, self._conn:
            placeholders = ",".join("?" for _ in ids)
            cur1 = self._conn.execute(
                f"""
                UPDATE worker_dispatches
                SET reconciled = 1, updated_at = ?
                WHERE dispatch_id IN ({placeholders}) AND reconciled = 0
                """,
                (now, *ids),
            )
            updated += cur1.rowcount
            cur2 = self._conn.execute(
                f"""
                UPDATE worker_dispatch_tombstones
                SET reconciled = 1
                WHERE dispatch_id IN ({placeholders}) AND reconciled = 0
                """,
                tuple(ids),
            )
            updated += cur2.rowcount
            self._compact_if_over_capacity_locked(now_epoch=now_epoch)
        return updated

    def compact_reconciled(
        self,
        *,
        force: bool = False,
        now_epoch: Optional[float] = None,
    ) -> int:
        """Compacts eligible terminal + reconciled entries into durable tombstones."""
        with self._lock, self._conn:
            return self._compact_if_over_capacity_locked(force=force, now_epoch=now_epoch)

    def prune_expired_tombstones(self, *, now_epoch: Optional[float] = None) -> int:
        with self._lock, self._conn:
            return self._prune_expired_tombstones_locked(now_epoch=now_epoch)

    def _prune_expired_tombstones_locked(self, *, now_epoch: Optional[float] = None) -> int:
        if self.tombstone_ttl_seconds is None:
            return 0
        eff_now = self._now_epoch(now_epoch)
        rows = self._conn.execute(
            """
            SELECT dispatch_id, seq_order FROM worker_dispatch_tombstones
            WHERE tombstone_expires_at IS NOT NULL AND tombstone_expires_at <= ?
            ORDER BY seq_order ASC
            """,
            (eff_now,),
        ).fetchall()
        if not rows:
            return 0
        max_seq = max(int(r["seq_order"]) for r in rows)
        for r in rows:
            self._conn.execute(
                "DELETE FROM worker_dispatch_tombstones WHERE dispatch_id = ?",
                (r["dispatch_id"],),
            )
        self._conn.execute(
            """
            UPDATE worker_ledger_meta
            SET horizon_pruned = 1,
                pruned_tombstone_count = pruned_tombstone_count + ?,
                last_pruned_at = ?,
                min_retained_seq_order = MAX(min_retained_seq_order, ?)
            WHERE id = 1
            """,
            (len(rows), self._now(), max_seq),
        )
        return len(rows)

    def _prune_tombstone_horizon_if_needed_locked(self) -> int:
        row = self._conn.execute(
            "SELECT COUNT(*) AS cnt FROM worker_dispatch_tombstones"
        ).fetchone()
        cnt = int(row["cnt"]) if row else 0
        if cnt <= self.max_tombstones:
            return 0
        excess = cnt - self.max_tombstones
        rows = self._conn.execute(
            "SELECT dispatch_id, seq_order FROM worker_dispatch_tombstones ORDER BY seq_order ASC LIMIT ?",
            (excess,),
        ).fetchall()
        if not rows:
            return 0
        max_seq = max(int(r["seq_order"]) for r in rows)
        for r in rows:
            self._conn.execute(
                "DELETE FROM worker_dispatch_tombstones WHERE dispatch_id = ?",
                (r["dispatch_id"],),
            )
        self._conn.execute(
            """
            UPDATE worker_ledger_meta
            SET horizon_pruned = 1,
                pruned_tombstone_count = pruned_tombstone_count + ?,
                last_pruned_at = ?,
                min_retained_seq_order = MAX(min_retained_seq_order, ?)
            WHERE id = 1
            """,
            (len(rows), self._now(), max_seq),
        )
        return len(rows)

    def _compact_if_over_capacity_locked(
        self,
        *,
        force: bool = False,
        now_epoch: Optional[float] = None,
    ) -> int:
        if self.tombstone_ttl_seconds is not None:
            self._prune_expired_tombstones_locked(now_epoch=now_epoch)
        cnt = self.count_active_entries()
        if not force and cnt <= self.max_entries:
            return 0
        limit_clause = "" if force else f"LIMIT {max(0, cnt - self.max_entries)}"
        rows = self._conn.execute(
            f"""
            SELECT * FROM worker_dispatches
            WHERE status IN ('COMPLETED', 'FAILED', 'TIMEOUT', 'CANCELLED')
              AND reconciled = 1
            ORDER BY seq_order ASC
            {limit_clause}
            """
        ).fetchall()
        if not rows:
            return 0
        eff_now = self._now_epoch(now_epoch)
        compacted_at = self._now()
        expires_at = None if self.tombstone_ttl_seconds is None else (eff_now + self.tombstone_ttl_seconds)
        compacted = 0
        for r in rows:
            completed_at = r["completed_at"] or r["updated_at"] or compacted_at
            self._conn.execute(
                """
                INSERT OR REPLACE INTO worker_dispatch_tombstones (
                    dispatch_id, task_id, attempt_id, dispatch_digest, terminal_status,
                    execution_count, completed_at, result_id, result_digest, cancel_request_id,
                    reconciled, compacted_at, compacted_epoch, tombstone_expires_at, seq_order
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?)
                """,
                (
                    r["dispatch_id"],
                    r["task_id"],
                    r["attempt_id"],
                    r["dispatch_digest"],
                    r["status"],
                    int(r["execution_count"]),
                    completed_at,
                    r["result_id"],
                    r["result_digest"],
                    r["cancel_request_id"],
                    compacted_at,
                    eff_now,
                    expires_at,
                    int(r["seq_order"]),
                ),
            )
            self._conn.execute(
                "DELETE FROM worker_dispatches WHERE dispatch_id = ?",
                (r["dispatch_id"],),
            )
            compacted += 1
        self._prune_tombstone_horizon_if_needed_locked()
        return compacted

    def is_horizon_exceeded(self) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT horizon_pruned FROM worker_ledger_meta WHERE id = 1"
            ).fetchone()
            return bool(row and int(row["horizon_pruned"]) != 0)

    def get_horizon_stats(self) -> dict[str, Any]:
        with self._lock:
            meta = self._conn.execute("SELECT * FROM worker_ledger_meta WHERE id = 1").fetchone()
            unrec = self._conn.execute(
                """
                SELECT COUNT(*) AS cnt FROM worker_dispatches
                WHERE status IN ('COMPLETED', 'FAILED', 'TIMEOUT', 'CANCELLED') AND reconciled = 0
                """
            ).fetchone()
            nonterm = self._conn.execute(
                """
                SELECT COUNT(*) AS cnt FROM worker_dispatches
                WHERE status NOT IN ('COMPLETED', 'FAILED', 'TIMEOUT', 'CANCELLED')
                """
            ).fetchone()
            return {
                "compaction_horizon_exceeded": bool(meta and int(meta["horizon_pruned"]) != 0),
                "active_entry_count": self.count_active_entries(),
                "tombstone_count": self.count_tombstones(),
                "pruned_tombstone_count": int(meta["pruned_tombstone_count"]) if meta else 0,
                "max_entries": self.max_entries,
                "max_tombstones": self.max_tombstones,
                "tombstone_ttl_seconds": self.tombstone_ttl_seconds,
                "min_retained_seq_order": int(meta["min_retained_seq_order"]) if meta else 0,
                "last_pruned_at": meta["last_pruned_at"] if meta else None,
                "unreconciled_terminal_count": int(unrec["cnt"]) if unrec else 0,
                "nonterminal_count": int(nonterm["cnt"]) if nonterm else 0,
            }

    def snapshot_watermarks(self, *, task_ids: Optional[list[str]] = None) -> dict[str, dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM worker_task_watermarks").fetchall()
            t_filter = set(task_ids) if task_ids else None
            out: dict[str, dict[str, Any]] = {}
            for r in rows:
                if t_filter and r["task_id"] not in t_filter:
                    continue
                out[r["task_id"]] = {
                    "task_id": r["task_id"],
                    "max_attempt_id": int(r["max_attempt_id"]),
                    "latest_dispatch_id": r["latest_dispatch_id"],
                    "attempt_text": r["attempt_text"],
                    "updated_at": r["updated_at"],
                }
            return out

    def snapshot_entries(
        self,
        *,
        task_ids: Optional[list[str]] = None,
        dispatch_ids: Optional[list[str]] = None,
        include_tombstones: bool = True,
        now_epoch: Optional[float] = None,
    ) -> dict[str, dict[str, Any]]:
        with self._lock:
            if include_tombstones and self.tombstone_ttl_seconds is not None:
                with self._conn:
                    self._prune_expired_tombstones_locked(now_epoch=now_epoch)
            t_filter = set(task_ids) if task_ids else None
            d_filter = set(dispatch_ids) if dispatch_ids else None
            out: dict[str, dict[str, Any]] = {}

            def _keep(d: dict[str, Any]) -> bool:
                if d_filter and d["dispatch_id"] not in d_filter:
                    if not t_filter or d["task_id"] not in t_filter:
                        return False
                elif t_filter and d["task_id"] not in t_filter:
                    return False
                return True

            if include_tombstones:
                trows = self._conn.execute(
                    "SELECT * FROM worker_dispatch_tombstones ORDER BY seq_order ASC"
                ).fetchall()
                for r in trows:
                    d = self._tombstone_to_dict(r)
                    if _keep(d):
                        out[d["dispatch_id"]] = d

            rows = self._conn.execute(
                "SELECT * FROM worker_dispatches ORDER BY seq_order ASC"
            ).fetchall()
            for r in rows:
                d = self._row_to_dict(r)
                if _keep(d):
                    out[d["dispatch_id"]] = d
            return out

    def count_entries(self) -> int:
        return self.count_active_entries()

    def count_active_entries(self) -> int:
        with self._lock:
            row = self._conn.execute("SELECT COUNT(*) AS cnt FROM worker_dispatches").fetchone()
            return int(row["cnt"]) if row else 0

    def count_tombstones(self) -> int:
        with self._lock:
            row = self._conn.execute("SELECT COUNT(*) AS cnt FROM worker_dispatch_tombstones").fetchone()
            return int(row["cnt"]) if row else 0

    def _evict_if_over_capacity(self) -> None:
        with self._lock, self._conn:
            self._compact_if_over_capacity_locked()

    @staticmethod
    def _tombstone_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "dispatch_id": row["dispatch_id"],
            "dispatch_digest": row["dispatch_digest"],
            "task_id": row["task_id"],
            "attempt_id": int(row["attempt_id"]) if str(row["attempt_id"]).isdigit() else row["attempt_id"],
            "status": row["terminal_status"],
            "terminal_status": row["terminal_status"],
            "execution_count": int(row["execution_count"]),
            "cancel_request_id": row["cancel_request_id"],
            "result_id": row["result_id"],
            "result_digest": row["result_digest"],
            "result_payload": None,
            "artifacts_b64": None,
            "completed_at": row["completed_at"],
            "reconciled": bool(row["reconciled"]),
            "compacted": True,
            "is_tombstone": True,
            "compacted_at": row["compacted_at"],
            "compacted_epoch": float(row["compacted_epoch"]),
            "tombstone_expires_at": row["tombstone_expires_at"],
            "seq_order": int(row["seq_order"]),
        }

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "dispatch_id": row["dispatch_id"],
            "dispatch_digest": row["dispatch_digest"],
            "task_id": row["task_id"],
            "attempt_id": int(row["attempt_id"]) if str(row["attempt_id"]).isdigit() else row["attempt_id"],
            "status": row["status"],
            "execution_count": int(row["execution_count"]),
            "cancel_request_id": row["cancel_request_id"],
            "result_id": row["result_id"],
            "result_digest": row["result_digest"],
            "result_payload": (
                json.loads(row["result_payload_json"]) if row["result_payload_json"] else None
            ),
            "artifacts_b64": (
                json.loads(row["artifacts_b64_json"]) if row["artifacts_b64_json"] else {}
            ),
            "completed_at": row["completed_at"] if "completed_at" in row.keys() else None,
            "reconciled": bool(row["reconciled"]) if "reconciled" in row.keys() else False,
            "compacted": False,
            "is_tombstone": False,
            "terminal_status": row["status"] if row["status"] in TERMINAL_LEDGER_STATUSES else None,
            "seq_order": int(row["seq_order"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def close(self) -> None:
        try:
            self._conn.close()
        except Exception:
            pass


def _poll_control_message(
    client: WorkerIpcClient,
) -> Optional[tuple[AppMessageType, dict[str, Any]]]:
    """Non-blocking check for incoming IPC control frames (TASK_CANCEL, WORKER_STATE_QUERY, CLOSE)."""
    if not client.transport or not client.transport.sock:
        return None
    try:
        readable, _, _ = select.select([client.transport.sock], [], [], 0.0)
    except (OSError, ValueError):
        return None
    if not readable:
        return None
    try:
        return client.receive_message(timeout=1.0)
    except TransportTimeoutError:
        return None


def _handle_state_query(
    client: WorkerIpcClient,
    ledger: WorkerExecutionLedger,
    payload: dict[str, Any],
    active_task_id: Optional[str],
    active_dispatch_id: Optional[str],
) -> None:
    ack_ids = [str(d) for d in (payload.get("ack_dispatch_ids") or []) if d]
    if ack_ids:
        ledger.mark_reconciled(ack_ids)
    task_ids = payload.get("task_ids") or None
    dispatch_ids = payload.get("dispatch_ids") or None
    entries = ledger.snapshot_entries(
        task_ids=task_ids,
        dispatch_ids=dispatch_ids,
        include_tombstones=True,
    )
    stats = ledger.get_horizon_stats()
    watermarks = ledger.snapshot_watermarks(task_ids=task_ids)
    client.send_worker_state_response(
        query_id=str(payload.get("query_id", "")),
        active_task_id=active_task_id,
        active_dispatch_id=active_dispatch_id,
        entries=entries,
        compaction_horizon_exceeded=stats["compaction_horizon_exceeded"],
        active_entry_count=stats["active_entry_count"],
        tombstone_count=stats["tombstone_count"],
        pruned_tombstone_count=stats["pruned_tombstone_count"],
        max_entries=stats["max_entries"],
        max_tombstones=stats["max_tombstones"],
        tombstone_ttl_seconds=stats["tombstone_ttl_seconds"],
        watermarks=watermarks,
    )


def _handle_cancel_request(
    client: WorkerIpcClient,
    ledger: WorkerExecutionLedger,
    injector: FaultInjector,
    cancel_payload: dict[str, Any],
    active_dispatch_id: Optional[str],
) -> bool:
    """Processes TASK_CANCEL accurately. Returns True if an active dispatch should abort."""
    target_dispatch = str(cancel_payload.get("dispatch_id", ""))
    target_task = str(cancel_payload.get("task_id", ""))
    target_attempt = cancel_payload.get("attempt_id", 1)
    cancel_request_id = str(cancel_payload.get("cancel_request_id", ""))
    reason = str(cancel_payload.get("reason", "Cancelled by control plane"))

    entry = ledger.get_entry(target_dispatch) if target_dispatch else None
    if entry is None:
        client.send_cancellation_ack(
            task_id=target_task,
            attempt_id=target_attempt,
            dispatch_id=target_dispatch,
            cancel_request_id=cancel_request_id,
            worker_state="UNKNOWN_DISPATCH",
            reason="Dispatch ID not found in worker ledger",
        )
        return False

    st = entry["status"]
    if st in {"COMPLETED", "FAILED", "TIMEOUT"}:
        # Cancel arrived after completion: do NOT falsely confirm TASK_CANCELLED!
        client.send_cancellation_ack(
            task_id=entry["task_id"],
            attempt_id=entry["attempt_id"],
            dispatch_id=target_dispatch,
            cancel_request_id=cancel_request_id,
            worker_state="ALREADY_COMPLETED",
            reason=f"Task already concluded with status {st}",
        )
        return False

    if st == "CANCELLED":
        client.send_cancellation_ack(
            task_id=entry["task_id"],
            attempt_id=entry["attempt_id"],
            dispatch_id=target_dispatch,
            cancel_request_id=cancel_request_id,
            worker_state="CANCELLED",
            reason=reason,
        )
        client.send_cancellation_confirmed(
            task_id=entry["task_id"],
            attempt_id=entry["attempt_id"],
            dispatch_id=target_dispatch,
            cancel_request_id=cancel_request_id,
            reason=reason,
        )
        return target_dispatch == active_dispatch_id

    # In-flight (ACCEPTED / EXECUTING): acknowledge immediately, then confirm stop
    client.send_cancellation_ack(
        task_id=entry["task_id"],
        attempt_id=entry["attempt_id"],
        dispatch_id=target_dispatch,
        cancel_request_id=cancel_request_id,
        worker_state="CANCELLING",
        reason=reason,
    )
    injector.maybe_trigger(
        FaultCheckpoint.AFTER_CANCELLATION_ACK,
        {"task_id": entry["task_id"], "dispatch_id": target_dispatch, "cancel_request_id": cancel_request_id},
    )
    ledger.update_status(target_dispatch, "CANCELLED", cancel_request_id=cancel_request_id)
    try:
        client.send_cancellation_confirmed(
            task_id=entry["task_id"],
            attempt_id=entry["attempt_id"],
            dispatch_id=target_dispatch,
            cancel_request_id=cancel_request_id,
            reason=reason,
        )
    except (TransportClosedError, ConnectionResetError, BrokenPipeError, OSError):
        client.close()
    return True


def _stream_artifacts(
    client: WorkerIpcClient,
    injector: FaultInjector,
    *,
    task_id: str,
    attempt_id: int | str,
    dispatch_id: str,
    artifacts: dict[str, bytes],
) -> None:
    for path, data in artifacts.items():
        total_len = len(data)
        final_sha = hashlib.sha256(data).hexdigest()
        total_chunks = max(1, (total_len + CHUNK_SIZE - 1) // CHUNK_SIZE) if total_len > 0 else 1

        if total_len == 0:
            injector.maybe_trigger(
                FaultCheckpoint.BEFORE_ARTIFACT_CHUNK_SEND,
                {"task_id": task_id, "dispatch_id": dispatch_id, "path": path, "chunk_index": 0},
            )
            client.send_artifact_chunk(
                task_id=task_id,
                attempt_id=attempt_id,
                artifact_path=path,
                chunk_index=0,
                total_chunks=1,
                chunk_bytes=b"",
                total_size=0,
                final_sha256=final_sha,
                dispatch_id=dispatch_id,
            )
        else:
            for c_idx in range(total_chunks):
                offset = c_idx * CHUNK_SIZE
                chunk_data = data[offset : offset + CHUNK_SIZE]
                injector.maybe_trigger(
                    FaultCheckpoint.BEFORE_ARTIFACT_CHUNK_SEND,
                    {"task_id": task_id, "dispatch_id": dispatch_id, "path": path, "chunk_index": c_idx},
                )
                client.send_artifact_chunk(
                    task_id=task_id,
                    attempt_id=attempt_id,
                    artifact_path=path,
                    chunk_index=c_idx,
                    total_chunks=total_chunks,
                    chunk_bytes=chunk_data,
                    total_size=total_len,
                    final_sha256=final_sha,
                    dispatch_id=dispatch_id,
                )


def _read_port_from_file(port_file: Optional[str | Path], fallback_port: int) -> int:
    if port_file:
        p = Path(port_file)
        if p.exists():
            try:
                raw = p.read_text(encoding="utf-8").strip()
                if raw.startswith("{"):
                    parsed = json.loads(raw)
                    cand = int(parsed.get("port", 0))
                    if cand > 0:
                        return cand
                elif raw:
                    cand = int(raw)
                    if cand > 0:
                        return cand
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                pass
    return int(fallback_port)


def _consume_bootstrap_capability(
    explicit_cap: Optional[str | bytes] = None,
    auth_cap_file: Optional[str | Path] = None,
) -> Optional[str | bytes]:
    """Loads session capability from explicit arg, ephemeral cap file (immediately unlinked), or env."""
    if explicit_cap is not None:
        return explicit_cap
    if auth_cap_file:
        p = Path(auth_cap_file)
        try:
            raw = p.read_text(encoding="utf-8").strip()
        finally:
            try:
                if p.exists():
                    p.unlink()
            except OSError:
                pass
        return raw if raw else None
    env_cap = os.environ.pop("AEO_IPC_SESSION_CAPABILITY", None)
    return env_cap.strip() if env_cap else None


def run_worker_loop(
    port: int,
    worker_id: str = "worker-proc-01",
    mode: str = "SUCCESS",
    host: str = "127.0.0.1",
    oneshot: bool = False,
    max_tasks: int = 1,
    state_dir: Optional[str | Path] = None,
    max_ledger_entries: int = 256,
    heartbeat_interval: float = 0.4,
    step_delay: float = 0.05,
    fault_injector: Optional[FaultInjector] = None,
    *,
    max_tombstones: int = 4096,
    tombstone_ttl_seconds: Optional[float] = 7 * 86400.0,
    reconnect: bool = False,
    reconnect_delay: float = 0.1,
    max_reconnects: int = 100,
    port_file: Optional[str | Path] = None,
    session_capability: Optional[str | bytes] = None,
    auth_cap_file: Optional[str | Path] = None,
    require_session_auth: Optional[bool] = None,
) -> int:
    """Main worker process loop: connects, handshakes, deduplicates dispatches, executes, and reports outcomes."""
    sim_mode = SimulationMode(mode)
    injector = fault_injector if fault_injector is not None else FaultInjector.from_env()
    resolved_cap = _consume_bootstrap_capability(session_capability, auth_cap_file)
    eff_require_auth = bool(require_session_auth) if require_session_auth is not None else (resolved_cap is not None)
    db_path: str | Path = ":memory:"
    if state_dir:
        db_path = Path(state_dir) / f"worker_ledger_{worker_id}.db"
    ledger = WorkerExecutionLedger(
        db_path=db_path,
        max_entries=max_ledger_entries,
        max_tombstones=max_tombstones,
        tombstone_ttl_seconds=tombstone_ttl_seconds,
    )

    hb_seq = 0
    last_hb_mono = time.monotonic()
    client: Optional[WorkerIpcClient] = None
    active_session_id: Optional[str] = None

    def _connect_and_handshake(*, is_reconnect: bool = False, active_task_id: Optional[str] = None) -> bool:
        nonlocal client, last_hb_mono, active_session_id
        attempts = max(1, int(max_reconnects)) if (reconnect or is_reconnect) else 1
        for _ in range(attempts):
            target_port = _read_port_from_file(port_file, port)
            if target_port <= 0:
                if not reconnect and not is_reconnect:
                    return False
                time.sleep(max(0.02, float(reconnect_delay)))
                continue
            cand = WorkerIpcClient(
                worker_id=worker_id,
                host=host,
                port=target_port,
                session_capability=resolved_cap,
                require_session_auth=eff_require_auth,
            )
            try:
                cand.connect(timeout=5.0)
                msg_type, ack_payload = cand.complete_handshake(
                    capabilities={
                        "mode": sim_mode.value,
                        "pid": os.getpid(),
                        "dedup_ledger": True,
                        "state_query": True,
                        "cancel_ack": True,
                        "tombstone_compaction": True,
                        "result_ack": True,
                        "session_auth": True,
                        "reconnecting": bool(is_reconnect),
                        "active_task_id": active_task_id,
                    },
                    timeout=5.0,
                    is_reconnect=bool(is_reconnect and active_session_id),
                    previous_session_id=active_session_id or "",
                )
                if msg_type != AppMessageType.HELLO_ACK:
                    sys.stderr.write(f"[{worker_id}] Unexpected handshake response: {msg_type}\n")
                    cand.close()
                    if not reconnect and not is_reconnect:
                        return False
                    time.sleep(max(0.02, float(reconnect_delay)))
                    continue
                if client is not None:
                    client.close()
                client = cand
                if cand.session_id:
                    active_session_id = cand.session_id
                elif ack_payload.get("session_id"):
                    active_session_id = str(ack_payload["session_id"])
                last_hb_mono = time.monotonic()
                return True
            except SessionAuthenticationError as exc:
                safe_msg = sanitize_secret_free(str(exc), resolved_cap)
                sys.stderr.write(f"[{worker_id}] Session auth failure ({exc.error_code}): {safe_msg}\n")
                cand.close()
                if not reconnect and not is_reconnect:
                    return False
                if exc.error_code in {
                    "INVALID_CAPABILITY",
                    "EXPIRED_IDENTITY_RECONNECT",
                    "INVALIDATED_IDENTITY_RECONNECT",
                    "MISSING_WORKER_CAPABILITY",
                }:
                    return False
                time.sleep(max(0.02, float(reconnect_delay)))
            except (TransportClosedError, TransportTimeoutError, OSError):
                cand.close()
                if not reconnect and not is_reconnect:
                    raise
                time.sleep(max(0.02, float(reconnect_delay)))
        return False

    def _emit_hb(cur_task: Optional[str] = None, cur_att: Optional[int | str] = None, cur_disp: Optional[str] = None) -> None:
        nonlocal hb_seq, last_hb_mono
        assert client is not None
        hb_seq += 1
        client.send_heartbeat(
            current_task_id=cur_task,
            attempt_id=cur_att,
            state="BUSY" if cur_task else "IDLE",
            dispatch_id=cur_disp,
            monotonic_seq=hb_seq,
        )
        last_hb_mono = time.monotonic()

    try:
        if not _connect_and_handshake(is_reconnect=False):
            ledger.close()
            return 1
    except Exception:
        if client is not None:
            client.close()
        ledger.close()
        raise

    assert client is not None
    tasks_processed = 0

    try:
        while True:
            # 3. Wait for incoming commands while sending periodic idle heartbeats
            poll_timeout = max(0.05, min(float(heartbeat_interval), 5.0))
            try:
                msg_type, msg_payload = client.receive_message(timeout=poll_timeout)
            except TransportTimeoutError:
                if (time.monotonic() - last_hb_mono) >= heartbeat_interval:
                    try:
                        _emit_hb()
                    except (TransportClosedError, ConnectionResetError, BrokenPipeError, OSError):
                        if reconnect and _connect_and_handshake(is_reconnect=True):
                            continue
                        break
                continue
            except (TransportClosedError, ConnectionResetError, BrokenPipeError, OSError):
                if reconnect and _connect_and_handshake(is_reconnect=True):
                    continue
                break

            if msg_type == AppMessageType.CLOSE:
                break

            if msg_type == AppMessageType.RESULT_ACK:
                ledger.mark_reconciled(msg_payload.get("dispatch_ids") or [])
                continue

            if msg_type == AppMessageType.WORKER_STATE_QUERY:
                _handle_state_query(client, ledger, msg_payload, None, None)
                continue

            if msg_type == AppMessageType.TASK_CANCEL:
                _handle_cancel_request(client, ledger, injector, msg_payload, None)
                continue

            if msg_type != AppMessageType.TASK_SUBMIT:
                continue

            disp = DispatchPayload.from_dict(msg_payload)
            task_id = disp.task_id
            attempt_id = disp.attempt_id
            dispatch_id = disp.dispatch_id or f"legacy_{task_id}_{attempt_id}"
            objective = disp.objective

            # Verify digest integrity against payload fields
            expected_digest = compute_dispatch_digest(
                task_id=task_id,
                attempt_id=attempt_id,
                dispatch_id=dispatch_id,
                objective=objective,
                parameters=disp.parameters,
                timeout_seconds=disp.timeout_seconds,
            )
            incoming_digest = str(msg_payload.get("dispatch_digest", "") or expected_digest)
            if incoming_digest != expected_digest:
                client.send_dispatch_rejected(
                    task_id=task_id,
                    attempt_id=attempt_id,
                    dispatch_id=dispatch_id,
                    reason="Incoming dispatch_digest does not match canonical TASK_SUBMIT payload",
                    error_code="DIGEST_MISMATCH",
                    incoming_digest=incoming_digest,
                )
                continue

            # Evaluate against active entries, compacted tombstones, watermarks, and horizon
            elig_code, elig_reason, elig_entry = ledger.check_dispatch_eligibility(
                task_id, attempt_id, dispatch_id, expected_digest
            )
            if elig_code == "DISPATCH_CONFLICT":
                client.send_dispatch_rejected(
                    task_id=task_id,
                    attempt_id=attempt_id,
                    dispatch_id=dispatch_id,
                    reason=elig_reason,
                    error_code="DISPATCH_CONFLICT",
                    existing_digest=str((elig_entry or {}).get("dispatch_digest", "")),
                    incoming_digest=expected_digest,
                )
                continue

            if elig_code == "STALE_ATTEMPT":
                client.send_dispatch_rejected(
                    task_id=task_id,
                    attempt_id=attempt_id,
                    dispatch_id=dispatch_id,
                    reason=elig_reason,
                    error_code="STALE_OR_CONFLICTING_ATTEMPT",
                    incoming_digest=expected_digest,
                )
                continue

            if elig_code == "COMPACTION_HORIZON_EXCEEDED":
                client.send_dispatch_rejected(
                    task_id=task_id,
                    attempt_id=attempt_id,
                    dispatch_id=dispatch_id,
                    reason=elig_reason,
                    error_code="COMPACTION_HORIZON_EXCEEDED",
                    incoming_digest=expected_digest,
                )
                continue

            if elig_code == "ALREADY_EXECUTED_COMPACTED":
                assert elig_entry is not None
                client.send_dispatch_rejected(
                    task_id=task_id,
                    attempt_id=attempt_id,
                    dispatch_id=dispatch_id,
                    reason=(
                        f"{elig_reason} (execution_count={elig_entry.get('execution_count')}, "
                        f"result_id={elig_entry.get('result_id')}, "
                        f"result_digest={elig_entry.get('result_digest')})"
                    ),
                    error_code="ALREADY_EXECUTED_COMPACTED",
                    existing_digest=str(elig_entry.get("dispatch_digest", "")),
                    incoming_digest=expected_digest,
                )
                continue

            if elig_code == "EXISTING_ACTIVE_OR_RETAINED":
                existing = elig_entry
                assert existing is not None
                # Idempotent duplicate replay: DO NOT re-execute!
                st = existing["status"]
                if st == "CANCELLED":
                    client.send_cancellation_confirmed(
                        task_id=task_id,
                        attempt_id=attempt_id,
                        dispatch_id=dispatch_id,
                        cancel_request_id=existing.get("cancel_request_id") or "",
                        reason="Idempotent replay of already-cancelled dispatch",
                    )
                elif st in {"COMPLETED", "FAILED", "TIMEOUT"} and existing.get("result_payload"):
                    client.send_task_accepted(
                        task_id=task_id,
                        attempt_id=attempt_id,
                        dispatch_id=dispatch_id,
                        dispatch_digest=expected_digest,
                        duplicate_replay=True,
                    )
                    replay_artifacts = {
                        p: base64.b64decode(b64_str.encode("ascii"))
                        for p, b64_str in (existing.get("artifacts_b64") or {}).items()
                    }
                    _stream_artifacts(
                        client,
                        injector,
                        task_id=existing["result_payload"]["task_id"],
                        attempt_id=attempt_id,
                        dispatch_id=dispatch_id,
                        artifacts=replay_artifacts,
                    )
                    rp = existing["result_payload"]
                    client.send_task_result(
                        task_id=rp["task_id"],
                        attempt_id=attempt_id,
                        status=rp["status"],
                        artifact_manifest=rp["artifact_manifest"],
                        exit_code=rp["exit_code"],
                        duration_seconds=rp["duration_seconds"],
                        stdout_summary=rp["stdout_summary"],
                        stderr_summary=rp["stderr_summary"],
                        dispatch_id=dispatch_id,
                        result_id=existing["result_id"] or rp.get("result_id", ""),
                        result_digest=existing["result_digest"] or rp.get("result_digest", ""),
                    )
                else:
                    client.send_task_accepted(
                        task_id=task_id,
                        attempt_id=attempt_id,
                        dispatch_id=dispatch_id,
                        dispatch_digest=expected_digest,
                        duplicate_replay=True,
                    )
                tasks_processed += 1
                if oneshot or (max_tasks > 0 and tasks_processed >= max_tasks):
                    break
                continue

            # 4. Commit acceptance to worker ledger, then send TASK_ACCEPTED
            injector.maybe_trigger(
                FaultCheckpoint.BEFORE_WORKER_ACCEPT_COMMIT,
                {"task_id": task_id, "dispatch_id": dispatch_id},
            )
            ledger.record_accepted(dispatch_id, expected_digest, task_id, attempt_id)
            ipc_connected = True
            try:
                client.send_task_accepted(
                    task_id=task_id,
                    attempt_id=attempt_id,
                    dispatch_id=dispatch_id,
                    dispatch_digest=expected_digest,
                    duplicate_replay=False,
                )
            except (TransportClosedError, ConnectionResetError, BrokenPipeError, OSError):
                if not reconnect:
                    raise
                ipc_connected = False

            injector.maybe_trigger(
                FaultCheckpoint.BEFORE_WORKER_EXECUTION,
                {"task_id": task_id, "dispatch_id": dispatch_id},
            )
            ledger.update_status(dispatch_id, "EXECUTING")

            # 5. Handle INTERRUPTED mode (simulate abrupt worker crash)
            if sim_mode == SimulationMode.INTERRUPTED:
                if ipc_connected:
                    client.send_progress(
                        task_id=task_id,
                        attempt_id=attempt_id,
                        step_name="ENVIRONMENT_PREPARATION",
                        percentage=25.0,
                        message="Simulated worker aborting execution due to injected crash",
                        dispatch_id=dispatch_id,
                    )
                if client.transport and client.transport.sock:
                    client.transport.sock.close()
                return 42

            # 6. Simulate progressive execution steps while remaining interruptible & heartbeating
            stages = [
                ("ENVIRONMENT_PREPARATION", 25.0, "Simulated clean isolated environment initialized"),
                ("SYNTHESIS_AND_INSPECTION", 50.0, f"Simulated analysis of objective: {objective}"),
                ("EXECUTION_SIMULATION", 75.0, "Simulating test execution and patch formulation"),
            ]
            cancelled_midrun = False
            close_requested = False

            for step_name, pct, msg_text in stages:
                if ipc_connected:
                    try:
                        client.send_progress(
                            task_id=task_id,
                            attempt_id=attempt_id,
                            step_name=step_name,
                            percentage=pct,
                            message=msg_text,
                            dispatch_id=dispatch_id,
                        )
                    except (TransportClosedError, ConnectionResetError, BrokenPipeError, OSError):
                        if not reconnect:
                            raise
                        ipc_connected = False
                # Sleep in small non-blocking slices checking socket control frames & heartbeats
                remaining = max(0.0, float(step_delay))
                while remaining > 0.0:
                    slice_t = min(0.02, remaining)
                    time.sleep(slice_t)
                    remaining -= slice_t
                    if not ipc_connected:
                        continue
                    try:
                        if (time.monotonic() - last_hb_mono) >= heartbeat_interval:
                            _emit_hb(task_id, attempt_id, dispatch_id)
                        ctrl = _poll_control_message(client)
                        if ctrl is not None:
                            c_type, c_pay = ctrl
                            if c_type == AppMessageType.CLOSE:
                                close_requested = True
                                break
                            elif c_type == AppMessageType.RESULT_ACK:
                                ledger.mark_reconciled(c_pay.get("dispatch_ids") or [])
                            elif c_type == AppMessageType.WORKER_STATE_QUERY:
                                _handle_state_query(client, ledger, c_pay, task_id, dispatch_id)
                            elif c_type == AppMessageType.TASK_CANCEL:
                                if _handle_cancel_request(client, ledger, injector, c_pay, dispatch_id):
                                    cancelled_midrun = True
                                    break
                    except (TransportClosedError, ConnectionResetError, BrokenPipeError, OSError):
                        if not reconnect:
                            raise
                        ipc_connected = False
                if cancelled_midrun or close_requested:
                    break

            if close_requested:
                break
            if cancelled_midrun:
                tasks_processed += 1
                transport_broken = (not ipc_connected) or (client is None) or (client.transport is None) or client.transport.is_closed
                if transport_broken and reconnect:
                    if not _connect_and_handshake(is_reconnect=True):
                        break
                    continue
                if transport_broken and not reconnect:
                    break
                if oneshot or (max_tasks > 0 and tasks_processed >= max_tasks):
                    break
                continue

            # Final pre-result cancel check
            if ipc_connected:
                try:
                    ctrl = _poll_control_message(client)
                    if ctrl is not None:
                        c_type, c_pay = ctrl
                        if c_type == AppMessageType.CLOSE:
                            break
                        elif c_type == AppMessageType.RESULT_ACK:
                            ledger.mark_reconciled(c_pay.get("dispatch_ids") or [])
                        elif c_type == AppMessageType.WORKER_STATE_QUERY:
                            _handle_state_query(client, ledger, c_pay, task_id, dispatch_id)
                        elif c_type == AppMessageType.TASK_CANCEL:
                            if _handle_cancel_request(client, ledger, injector, c_pay, dispatch_id):
                                tasks_processed += 1
                                if oneshot or (max_tasks > 0 and tasks_processed >= max_tasks):
                                    break
                                continue
                except (TransportClosedError, ConnectionResetError, BrokenPipeError, OSError):
                    if not reconnect:
                        raise
                    ipc_connected = False

            # 7. Formulate synthetic artifacts and deterministic result payload
            artifacts: dict[str, bytes] = {}
            artifact_hashes: dict[str, str] = {}
            status = WorkerStatus.COMPLETED.value
            exit_code = 0
            stdout_summary = "All simulated checks passed."
            stderr_summary = ""
            reported_task_id = task_id

            if sim_mode == SimulationMode.SUCCESS:
                patch_code = (
                    f"# Synthetic solution for {task_id}\n"
                    f"# Objective: {objective}\n"
                    "def execute():\n    return 'MULTI_PROCESS_OK'\n"
                ).encode("utf-8")
                test_report = b'{"status": "PASS", "tests_run": 8, "failures": 0}'
                artifacts["src/patch.py"] = patch_code
                artifacts["reports/test_output.json"] = test_report
                for path, data in artifacts.items():
                    artifact_hashes[path] = hashlib.sha256(data).hexdigest()

            elif sim_mode == SimulationMode.WORKER_FAILURE:
                err_text = b"AssertionError: Test failure on simulated target: expected 200, got 500"
                artifacts["reports/failure_log.txt"] = err_text
                artifact_hashes["reports/failure_log.txt"] = hashlib.sha256(err_text).hexdigest()
                status = WorkerStatus.FAILED.value
                exit_code = 1
                stdout_summary = "Test execution terminated with errors."
                stderr_summary = err_text.decode("utf-8")

            elif sim_mode == SimulationMode.TIMEOUT:
                status = WorkerStatus.TIMEOUT.value
                exit_code = 124
                stderr_summary = "Execution timed out."

            elif sim_mode == SimulationMode.MALFORMED_HASH:
                patch_code = b"def bad(): pass\n"
                artifacts["src/corrupt.py"] = patch_code
                artifact_hashes["src/corrupt.py"] = "0" * 64

            elif sim_mode == SimulationMode.MISMATCHED_TASK_ID:
                patch_code = b"def ok(): pass\n"
                artifacts["src/dummy.py"] = patch_code
                artifact_hashes["src/dummy.py"] = hashlib.sha256(patch_code).hexdigest()
                reported_task_id = "wrong_task_id_9999"

            result_id = f"res_{dispatch_id}"
            result_payload = {
                "worker_id": worker_id,
                "task_id": reported_task_id,
                "attempt_id": attempt_id,
                "dispatch_id": dispatch_id,
                "result_id": result_id,
                "status": status,
                "artifact_manifest": artifact_hashes,
                "artifact_hashes": artifact_hashes,
                "exit_code": exit_code,
                "duration_seconds": 0.25,
                "stdout_summary": stdout_summary,
                "stderr_summary": stderr_summary,
            }
            result_digest = compute_result_digest(result_payload)
            result_payload["result_digest"] = result_digest
            artifacts_b64 = {
                p: base64.b64encode(data).decode("ascii") for p, data in artifacts.items()
            }

            ledger.update_status(
                dispatch_id,
                status,
                result_id=result_id,
                result_digest=result_digest,
                result_payload=result_payload,
                artifacts_b64=artifacts_b64,
            )

            injector.maybe_trigger(
                FaultCheckpoint.AFTER_WORKER_EXECUTION,
                {"task_id": task_id, "dispatch_id": dispatch_id, "result_id": result_id},
            )

            # 8. Transmit Artifacts in Chunks (Base64 inside JSON inside FrameType.DATA)
            if ipc_connected:
                try:
                    _stream_artifacts(
                        client,
                        injector,
                        task_id=reported_task_id,
                        attempt_id=attempt_id,
                        dispatch_id=dispatch_id,
                        artifacts=artifacts,
                    )
                    # 9. Send TASK_RESULT metadata
                    client.send_task_result(
                        task_id=reported_task_id,
                        attempt_id=attempt_id,
                        status=status,
                        artifact_manifest=artifact_hashes,
                        exit_code=exit_code,
                        duration_seconds=0.25,
                        stdout_summary=stdout_summary,
                        stderr_summary=stderr_summary,
                        dispatch_id=dispatch_id,
                        result_id=result_id,
                        result_digest=result_digest,
                    )
                except (TransportClosedError, ConnectionResetError, BrokenPipeError, OSError):
                    if not reconnect:
                        raise
                    ipc_connected = False

            injector.maybe_trigger(
                FaultCheckpoint.AFTER_RESULT_SEND,
                {"task_id": task_id, "dispatch_id": dispatch_id, "result_id": result_id},
            )

            tasks_processed += 1
            if not ipc_connected and reconnect:
                if not _connect_and_handshake(is_reconnect=True):
                    break
                continue
            if oneshot or (max_tasks > 0 and tasks_processed >= max_tasks):
                break

    finally:
        if client is not None:
            client.close()
        ledger.close()

    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="AEO Standalone Worker Process")
    parser.add_argument("--port", type=int, default=0, help="AEO Control Plane IPC Port (or 0 with --port-file)")
    parser.add_argument("--port-file", type=str, default="", help="Optional path containing active CP IPC port")
    parser.add_argument("--host", type=str, default="127.0.0.1", help="Control Plane Host (127.0.0.1)")
    parser.add_argument("--worker-id", type=str, default="worker-proc-01", help="Worker identifier")
    parser.add_argument(
        "--mode",
        type=str,
        default="SUCCESS",
        choices=["SUCCESS", "WORKER_FAILURE", "TIMEOUT", "MALFORMED_HASH", "MISMATCHED_TASK_ID", "INTERRUPTED"],
        help="Simulation behavior mode",
    )
    parser.add_argument("--oneshot", action="store_true", help="Exit after processing one task")
    parser.add_argument("--max-tasks", type=int, default=1, help="Max tasks before exiting (0 = unlimited)")
    parser.add_argument("--state-dir", type=str, default="", help="Worker-side bounded SQLite ledger directory")
    parser.add_argument("--max-ledger-entries", type=int, default=256, help="Max retained active entries in worker ledger")
    parser.add_argument("--max-tombstones", type=int, default=4096, help="Max retained compacted tombstones")
    parser.add_argument(
        "--tombstone-ttl-seconds",
        type=float,
        default=7 * 86400.0,
        help="Tombstone retention TTL seconds (<0 disables TTL)",
    )
    parser.add_argument("--heartbeat-interval", type=float, default=0.4, help="Seconds between worker keepalive heartbeats")
    parser.add_argument("--step-delay", type=float, default=0.05, help="Simulated step duration seconds")
    parser.add_argument("--reconnect", action="store_true", help="Survive CP restart / IPC drops and reconnect")
    parser.add_argument("--reconnect-delay", type=float, default=0.1, help="Seconds between reconnect attempts")
    parser.add_argument("--max-reconnects", type=int, default=100, help="Max reconnect retries before exiting")
    parser.add_argument("--auth-cap-file", type=str, default="", help="Ephemeral bootstrap capability secret file path")
    parser.add_argument("--require-session-auth", action="store_true", help="Require challenge-response session auth")
    args = parser.parse_args()
    if args.port <= 0 and not args.port_file:
        parser.error("either --port > 0 or --port-file is required")

    ttl = None if args.tombstone_ttl_seconds < 0 else args.tombstone_ttl_seconds
    rc = run_worker_loop(
        port=args.port,
        worker_id=args.worker_id,
        mode=args.mode,
        host=args.host,
        oneshot=args.oneshot,
        max_tasks=args.max_tasks,
        state_dir=args.state_dir or None,
        max_ledger_entries=args.max_ledger_entries,
        heartbeat_interval=args.heartbeat_interval,
        step_delay=args.step_delay,
        max_tombstones=args.max_tombstones,
        tombstone_ttl_seconds=ttl,
        reconnect=args.reconnect,
        reconnect_delay=args.reconnect_delay,
        max_reconnects=args.max_reconnects,
        port_file=args.port_file or None,
        auth_cap_file=args.auth_cap_file or None,
        require_session_auth=True if args.require_session_auth else None,
    )
    sys.exit(rc)


if __name__ == "__main__":
    main()
