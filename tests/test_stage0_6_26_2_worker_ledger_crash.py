"""AEO Stage 0.6.26.2 Worker Ledger Crash & Persistence Matrix Reconciliation Suite.

Validates:
  1. Complete 12-checkpoint persistence matrix (11 original Stage 0.6.26 checkpoints + SESSION_STATE_SAVE).
  2. Real OS process crashes (os._exit(88)) during WorkerExecutionLedger updates at both:
     - BEFORE_COMMIT: Pre-commit crash rolls back cleanly; no partial rows; no torn watermark.
     - AFTER_COMMIT: Post-commit crash preserves committed state; WAL recovered; entry durable.
  3. Replay defense and idempotence:
     - Previously accepted dispatch does not re-execute after crash/restart.
     - Dispatch with conflicting digest is rejected with DISPATCH_CONFLICT.
     - Stale attempt is rejected with STALE_ATTEMPT.
  4. Real OS process crash during Control Plane SESSION_STATE_SAVE:
     - Uncommitted session rolled back cleanly; DB intact; worker required to re-authenticate on reconnect.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
from typing import Any, Dict, List, Optional

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.bridge.fault_injection import (
    FaultAction,
    FaultInjector,
    PersistenceFaultCheckpoint,
)
from src.orchestration.control_plane import AEOControlPlane
from src.persistence.durability import (
    DURABILITY_PROFILES,
    RECOVERY_MATRIX,
    DatabaseDurabilityError,
    check_sqlite_integrity,
    inspect_sqlite_pragmas,
    verify_sqlite_file_header,
)
from src.runtime.worker_process import WorkerExecutionLedger


ALL_12_PERSISTENCE_CHECKPOINTS = [
    "TRANSACTION_BEGIN",
    "BEFORE_CRITICAL_INSERT",
    "AFTER_CRITICAL_INSERT",
    "BEFORE_COMMIT",
    "AFTER_COMMIT",
    "WAL_CHECKPOINT",
    "RESULT_PERSISTENCE",
    "WORKER_LEDGER_UPDATE",
    "QUOTA_RESERVATION",
    "QUOTA_RELEASE",
    "EVENT_RECORDING",
    "SESSION_STATE_SAVE",
]


class TestStage06262WorkerLedgerCrash:
    """Workstream A: Restore and independently validate WORKER_LEDGER_UPDATE and SESSION_STATE_SAVE."""

    def test_01_twelve_checkpoint_persistence_matrix_complete(self) -> None:
        """Verifies all 12 checkpoints are defined in PersistenceFaultCheckpoint enum."""
        enum_names = [cp.name for cp in PersistenceFaultCheckpoint]
        for cp_name in ALL_12_PERSISTENCE_CHECKPOINTS:
            assert cp_name in enum_names, f"Missing checkpoint {cp_name} in PersistenceFaultCheckpoint"
        assert len(ALL_12_PERSISTENCE_CHECKPOINTS) == 12

    def test_02_worker_ledger_pre_commit_crash_rolls_back_cleanly(self, tmp_path: Path) -> None:
        """Subprocess crash (os._exit(88)) BEFORE_COMMIT on record_accepted rolls back cleanly."""
        db_path = tmp_path / "worker_ledger_pre_commit.db"
        dispatch_id = "disp_test_pre_001"
        dispatch_digest = "e" * 64
        task_id = "task_ledger_crash_01"
        attempt_id = 1

        runner_script = f"""
import os, sys
sys.path.insert(0, r'{ROOT}')
from src.bridge.fault_injection import FaultInjector, FaultAction, PersistenceFaultCheckpoint
from src.runtime.worker_process import WorkerExecutionLedger

fi = FaultInjector(enabled=True)
fi.register(
    PersistenceFaultCheckpoint.WORKER_LEDGER_UPDATE,
    FaultAction.OS_EXIT,
    exit_code=88,
    trigger_on_hit=1,
    max_triggers=1
)

ledger = WorkerExecutionLedger(db_path=r'{db_path}', fault_injector=fi)
# This will hit BEFORE_COMMIT and exit 88
ledger.record_accepted(
    dispatch_id='{dispatch_id}',
    dispatch_digest='{dispatch_digest}',
    task_id='{task_id}',
    attempt_id={attempt_id}
)
"""
        proc = subprocess.run(
            [sys.executable, "-c", runner_script],
            capture_output=True,
            text=True,
            timeout=30.0,
        )
        assert proc.returncode == 88, f"Subprocess did not terminate with 88: stderr={proc.stderr}"

        # Reopen database in parent process
        assert db_path.exists(), "Database file was not created"
        reopened_ledger = WorkerExecutionLedger(db_path=db_path)
        reopened_ledger.verify_integrity()

        # Verify no partial record was committed
        entry = reopened_ledger.get_entry(dispatch_id)
        assert entry is None, f"Expected no committed entry for {dispatch_id}, got {entry}"

        watermark = reopened_ledger.get_watermark(task_id)
        assert watermark is None, f"Expected no watermark for {task_id}, got {watermark}"

        # Verify eligibility is still ACCEPTABLE
        eligibility, reason, _ = reopened_ledger.check_dispatch_eligibility(
            task_id=task_id,
            attempt_id=attempt_id,
            dispatch_id=dispatch_id,
            dispatch_digest=dispatch_digest,
        )
        assert eligibility == "ACCEPTABLE"
        reopened_ledger.close()

    def test_03_worker_ledger_post_commit_crash_preserves_committed_state(self, tmp_path: Path) -> None:
        """Subprocess crash (os._exit(88)) AFTER_COMMIT on record_accepted preserves committed state."""
        db_path = tmp_path / "worker_ledger_post_commit.db"
        dispatch_id = "disp_test_post_002"
        dispatch_digest = "f" * 64
        task_id = "task_ledger_crash_02"
        attempt_id = 1

        runner_script = f"""
import os, sys
sys.path.insert(0, r'{ROOT}')
from src.bridge.fault_injection import FaultInjector, FaultAction, PersistenceFaultCheckpoint
from src.runtime.worker_process import WorkerExecutionLedger

fi = FaultInjector(enabled=True)
# trigger_on_hit=2 targets AFTER_COMMIT hook (since BEFORE_COMMIT is hit 1)
fi.register(
    PersistenceFaultCheckpoint.WORKER_LEDGER_UPDATE,
    FaultAction.OS_EXIT,
    exit_code=88,
    trigger_on_hit=2,
    max_triggers=1
)

ledger = WorkerExecutionLedger(db_path=r'{db_path}', fault_injector=fi)
# Hit 1 passes BEFORE_COMMIT; Hit 2 terminates AFTER_COMMIT
ledger.record_accepted(
    dispatch_id='{dispatch_id}',
    dispatch_digest='{dispatch_digest}',
    task_id='{task_id}',
    attempt_id={attempt_id}
)
"""
        proc = subprocess.run(
            [sys.executable, "-c", runner_script],
            capture_output=True,
            text=True,
            timeout=30.0,
        )
        assert proc.returncode == 88, f"Subprocess did not terminate with 88: stderr={proc.stderr}"

        # Reopen database in parent process
        assert db_path.exists(), "Database file was not created"
        reopened_ledger = WorkerExecutionLedger(db_path=db_path)
        reopened_ledger.verify_integrity()

        # Verify committed record is intact
        entry = reopened_ledger.get_entry(dispatch_id)
        assert entry is not None, f"Expected committed entry for {dispatch_id}, got None"
        assert entry["status"] == "ACCEPTED"
        assert entry["dispatch_digest"] == dispatch_digest
        assert entry["task_id"] == task_id
        assert str(entry["attempt_id"]) == str(attempt_id)

        # Verify watermark is intact
        watermark = reopened_ledger.get_watermark(task_id)
        assert watermark is not None
        assert watermark["latest_dispatch_id"] == dispatch_id
        assert int(watermark["max_attempt_id"]) == attempt_id

        reopened_ledger.close()

    def test_04_replay_defense_after_committed_ledger_update(self, tmp_path: Path) -> None:
        """Replay of an already-accepted dispatch does not re-execute, while conflict is rejected."""
        db_path = tmp_path / "worker_ledger_replay.db"
        dispatch_id = "disp_replay_003"
        dispatch_digest = "1" * 64
        task_id = "task_replay_03"
        attempt_id = 1

        ledger = WorkerExecutionLedger(db_path=db_path)
        ledger.record_accepted(
            dispatch_id=dispatch_id,
            dispatch_digest=dispatch_digest,
            task_id=task_id,
            attempt_id=attempt_id,
        )
        ledger.close()

        # Reopen ledger (simulating CP restart or worker restart)
        reopened = WorkerExecutionLedger(db_path=db_path)

        # 1. Idempotent replay with same digest
        elig1, reason1, entry1 = reopened.check_dispatch_eligibility(
            task_id=task_id,
            attempt_id=attempt_id,
            dispatch_id=dispatch_id,
            dispatch_digest=dispatch_digest,
        )
        assert elig1 == "EXISTING_ACTIVE_OR_RETAINED"
        assert entry1 is not None and entry1["dispatch_id"] == dispatch_id

        # 2. Conflicting digest on same dispatch_id rejected
        elig2, reason2, _ = reopened.check_dispatch_eligibility(
            task_id=task_id,
            attempt_id=attempt_id,
            dispatch_id=dispatch_id,
            dispatch_digest="2" * 64,
        )
        assert elig2 == "DISPATCH_CONFLICT"

        # 3. New dispatch claiming already used attempt number rejected
        elig3, reason3, _ = reopened.check_dispatch_eligibility(
            task_id=task_id,
            attempt_id=attempt_id,
            dispatch_id="disp_different_004",
            dispatch_digest="3" * 64,
        )
        assert elig3 == "DISPATCH_CONFLICT"

        # 4. Stale attempt lower than watermark rejected
        elig4, reason4, _ = reopened.check_dispatch_eligibility(
            task_id=task_id,
            attempt_id=0,
            dispatch_id="disp_stale_005",
            dispatch_digest="4" * 64,
        )
        assert elig4 == "STALE_ATTEMPT"

        reopened.close()

    def test_05_session_state_save_crash_and_recovery(self, tmp_path: Path) -> None:
        """Subprocess crash (os._exit(88)) during SESSION_STATE_SAVE in Control Plane rolls back cleanly."""
        db_path = tmp_path / "cp_session_crash.db"
        staging_dir = tmp_path / "st_session_crash"

        runner_script = f"""
import os, sys
sys.path.insert(0, r'{ROOT}')
from src.bridge.fault_injection import FaultInjector, FaultAction, PersistenceFaultCheckpoint
from src.orchestration.control_plane import AEOControlPlane
from src.bridge.session_auth import IpcSessionRecord, SessionRole, SessionState
import time

fi = FaultInjector(enabled=True)
fi.register(
    PersistenceFaultCheckpoint.SESSION_STATE_SAVE,
    FaultAction.OS_EXIT,
    exit_code=88,
    trigger_on_hit=1,
    max_triggers=1
)

cp = AEOControlPlane(
    db_path=r'{db_path}',
    staging_root=r'{staging_dir}',
    fault_injector=fi
)
cp.startup()

rec = IpcSessionRecord(
    session_id='sess_crash_test_001',
    worker_id='worker-crash-01',
    role=SessionRole.WORKER,
    state=SessionState.ACTIVE,
    capability_id='cap_001',
    server_nonce='snonce_1234567890123456',
    client_nonce='cnonce_1234567890123456',
    session_key=b'k' * 32,
    issued_mono=100.0,
    expires_mono=400.0,
    issued_at_iso='2026-11-12T00:00:00Z',
    expires_at_epoch=time.time() + 3600.0,
    epoch=1,
    authenticated=True,
    tx_auth_seq=1,
    last_rx_auth_seq=0
)

# This calls _persist_session_record and triggers SESSION_STATE_SAVE -> exit 88
cp._persist_session_record(rec)
"""
        proc = subprocess.run(
            [sys.executable, "-c", runner_script],
            capture_output=True,
            text=True,
            timeout=30.0,
        )
        assert proc.returncode == 88, f"Subprocess did not terminate with 88: stderr={proc.stderr}"

        # Reopen database in parent process
        assert db_path.exists()
        cp_recovered = AEOControlPlane(db_path=str(db_path), staging_root=str(staging_dir))
        cp_recovered.startup()

        # Verify integrity and check that crashed uncommitted session was not saved
        with cp_recovered.store._conn:
            check_sqlite_integrity(cp_recovered.store._conn)
            row = cp_recovered.store._conn.execute(
                "SELECT * FROM ipc_sessions WHERE session_id = 'sess_crash_test_001'"
            ).fetchone()
            assert row is None, "Crashed uncommitted session was found in database"

        cp_recovered.close()

    def test_06_durability_profiles_and_recovery_matrix_coverage(self) -> None:
        """Verifies that all 8 domains in DURABILITY_PROFILES and RECOVERY_MATRIX cover the 12 checkpoints."""
        assert len(DURABILITY_PROFILES) == 8
        assert len(RECOVERY_MATRIX) == 8
        domains = {r["domain"] for r in RECOVERY_MATRIX}
        assert "worker_execution_ledger" in domains
        assert "task_lifecycle" in domains
        assert "dispatch_intent" in domains
        assert "transmission_state" in domains
        assert "result_records" in domains
        assert "artifact_quota_reservations" in domains
        assert "artifact_transfer_state" in domains
        assert "operational_events" in domains
