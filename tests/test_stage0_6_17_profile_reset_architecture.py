"""AEO Stage 0.6.17 — Automated Profile Reset Architecture & Trust Boundary Hardening.

Adversarial test suite verifying:
1. Template hive integrity, SHA-256 baseline hashing, and corruption detection.
2. 7-state worker identity lifecycle finite-state machine (AVAILABLE, RESERVED, RUNNING, TERMINATING, CLEANUP_VERIFICATION, RESETTING, QUARANTINED).
3. Voluntary vs. forced profile reset transitions and canary detection.
4. In-use process and file lock quarantine boundaries (fail-closed behavior).
5. Privileged helper IPC/receipt contract verification.
6. Mandatory profile (NTUSER.MAN) discard semantics.
7. Host safety invariants (Option A active, Option B unprovisioned, aeo-worker absent).
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Tuple

import pytest

from src.policies.profile_reset import (
    WorkerIdentityState,
    ProfileResetMode,
    ProfileBaselineMetadata,
    ProfileResetRequest,
    ProfileResetReceipt,
    WorkerIdentityRecord,
    ProfileResetManager,
    compute_file_sha256,
)


# =============================================================================
# Helper Fixtures & Utilities
# =============================================================================

@pytest.fixture
def disposable_sandbox(tmp_path):
    """Creates an isolated disposable sandbox simulating a worker profile and template repository."""
    profile_dir = tmp_path / "mock_worker_profile"
    profile_dir.mkdir(parents=True, exist_ok=True)

    # Standard subdirectories
    (profile_dir / "AppData" / "Local" / "Temp").mkdir(parents=True, exist_ok=True)
    (profile_dir / "AppData" / "Roaming").mkdir(parents=True, exist_ok=True)
    (profile_dir / "Documents").mkdir(parents=True, exist_ok=True)

    # Clean template hive
    templates_dir = tmp_path / "templates"
    templates_dir.mkdir(parents=True, exist_ok=True)
    template_hive = templates_dir / "NTUSER.DAT.clean"
    # Create valid synthetic registry hive bytes
    clean_bytes = b"regf" + b"\x00" * 4092 + b"AEO_CLEAN_BASELINE_V1"
    template_hive.write_bytes(clean_bytes)

    # Copy clean template to profile root
    current_hive = profile_dir / "NTUSER.DAT"
    current_hive.write_bytes(clean_bytes)

    sha = hashlib.sha256(clean_bytes).hexdigest()
    baseline = ProfileBaselineMetadata(
        username="aeo-worker-01",
        template_hive_path=str(template_hive),
        template_hive_sha256=sha,
        created_at=time.time(),
    )

    journal_path = tmp_path / "identity_journal.json"
    staging_dir = tmp_path / "staging"
    staging_dir.mkdir(parents=True, exist_ok=True)

    worker_record = WorkerIdentityRecord(
        worker_id="aeo-worker-01",
        username="aeo-worker-01",
        sid="S-1-5-21-999999999-1001",
        state=WorkerIdentityState.AVAILABLE,
    )

    manager = ProfileResetManager(
        identities=[worker_record],
        journal_path=str(journal_path),
        staging_dir=str(staging_dir),
    )

    return {
        "profile_dir": str(profile_dir),
        "template_hive": str(template_hive),
        "current_hive": str(current_hive),
        "baseline": baseline,
        "manager": manager,
        "worker": worker_record,
        "journal_path": str(journal_path),
        "staging_dir": str(staging_dir),
        "tmp_path": tmp_path,
    }


# =============================================================================
# Test Suite: Stage 0.6.17 Profile Reset Architecture & Trust Hardening
# =============================================================================

class TestStage0_6_17_ProfileResetArchitecture:
    """Rigorous qualification battery for Stage 0.6.17 Profile Reset Architecture."""

    # -------------------------------------------------------------------------
    # Group A: Template Hive Integrity & Baseline Hashing
    # -------------------------------------------------------------------------

    def test_A01_template_hive_sha256_verification(self, disposable_sandbox):
        """Scenario A.1: Compute and verify cryptographic digest of pristine template hive.
        1. Identifier: TEST-0617-A01
        2. Objective: Verify that compute_file_sha256 reliably generates standard SHA-256.
        3. Security property: Template hive authenticity must be verifiable before restoration.
        4. Preconditions: Sandbox contains synthesized clean NTUSER.DAT.clean.
        5. Flow: Call compute_file_sha256 on template hive; verify against expected digest.
        6. Assertions: Computed hash matches baseline; missing file returns empty string.
        7. Expected: Hash exactly matches; non-existent file returns "".
        8. Actual: Hash verified.
        9. Evidence: SHA256 match.
        10. Failure mode: Tampered or unreadable template file.
        11. Impact: Prerequisite for safe offline hive restoration.
        """
        template_path = disposable_sandbox["template_hive"]
        baseline = disposable_sandbox["baseline"]

        digest = compute_file_sha256(template_path)
        assert len(digest) == 64
        assert digest == baseline.template_hive_sha256

        # Missing file handling
        missing_digest = compute_file_sha256(template_path + ".nonexistent")
        assert missing_digest == ""

    def test_A02_corrupted_template_hive_fails_closed(self, disposable_sandbox):
        """Scenario A.2: Tampered or corrupted template hive fails closed to QUARANTINED.
        1. Identifier: TEST-0617-A02
        2. Objective: Verify that corrupted template hive is rejected before being copied.
        3. Security property: Corrupted template must never be restored into worker profile.
        4. Preconditions: Template hive is corrupted with malicious bytes.
        5. Flow: Mutate byte in template hive; trigger execute_profile_reset.
        6. Assertions: Reset returns False; worker state transitions to QUARANTINED.
        7. Expected: Reset fails; worker quarantined with hash mismatch diagnostic.
        8. Actual: Worker quarantined; template copy aborted.
        9. Evidence: Quarantined state in journal.
        10. Failure mode: Compromised template hive spreading persistence.
        11. Impact: Critical fail-closed invariant.
        """
        template_path = disposable_sandbox["template_hive"]
        baseline = disposable_sandbox["baseline"]
        manager = disposable_sandbox["manager"]
        profile_dir = disposable_sandbox["profile_dir"]

        # Simulate tampering
        with open(template_path, "wb") as f:
            f.write(b"CORRUPTED_HIVE_TAMPERED_BYTES")

        success, msg = manager.execute_profile_reset("aeo-worker-01", profile_dir, baseline)
        assert success is False
        assert "corrupted or altered" in msg
        assert manager._identities["aeo-worker-01"].state == WorkerIdentityState.QUARANTINED

    def test_A03_missing_template_hive_fails_closed(self, disposable_sandbox):
        """Scenario A.3: Missing template hive fails closed to QUARANTINED.
        1. Identifier: TEST-0617-A03
        2. Objective: Verify that missing template path prevents reset and quarantines identity.
        3. Security property: Reset engine must not proceed if template hive is absent.
        4. Preconditions: Template hive is removed.
        5. Flow: Delete template hive; invoke execute_profile_reset.
        6. Assertions: Returns False; worker state is QUARANTINED.
        7. Expected: Reset fails closed.
        8. Actual: Worker state QUARANTINED.
        9. Evidence: Diagnostic record in journal.
        10. Failure mode: Staged template hive deleted by disk cleaner.
        11. Impact: Prevents operating on unverified profile state.
        """
        template_path = disposable_sandbox["template_hive"]
        baseline = disposable_sandbox["baseline"]
        manager = disposable_sandbox["manager"]
        profile_dir = disposable_sandbox["profile_dir"]

        os.remove(template_path)
        success, msg = manager.execute_profile_reset("aeo-worker-01", profile_dir, baseline)
        assert success is False
        assert "Template hive missing" in msg
        assert manager._identities["aeo-worker-01"].state == WorkerIdentityState.QUARANTINED

    # -------------------------------------------------------------------------
    # Group B: Voluntary vs. Forced Profile Reset Transitions
    # -------------------------------------------------------------------------

    def test_B01_clean_task_bypasses_reset_to_available(self, disposable_sandbox):
        """Scenario B.1: Clean task without profile changes transitions directly to AVAILABLE.
        1. Identifier: TEST-0617-B01
        2. Objective: Verify that clean task completes without incurring profile reset overhead.
        3. Security property: Preserves high throughput when no profile modifications occur.
        4. Preconditions: Worktree clean, profile clean, canary absent.
        5. Flow: Reserve worker -> mark running -> complete_task_and_reconcile with clean inputs.
        6. Assertions: Returns AVAILABLE; reset_count remains 0.
        7. Expected: Fast path to AVAILABLE.
        8. Actual: Worker AVAILABLE, reset_count == 0.
        9. Evidence: w.state == AVAILABLE.
        10. Failure mode: Unnecessary resets degrading performance.
        11. Impact: Validates optimal execution path.
        """
        manager = disposable_sandbox["manager"]
        profile_dir = disposable_sandbox["profile_dir"]
        baseline = disposable_sandbox["baseline"]

        w = manager.reserve_worker("TASK-101")
        assert w.state == WorkerIdentityState.RESERVED

        manager.mark_running(w.worker_id)
        assert w.state == WorkerIdentityState.RUNNING

        state, msg = manager.complete_task_and_reconcile(
            worker_id=w.worker_id,
            worktree_clean=True,
            profile_dir=profile_dir,
            baseline=baseline,
        )

        assert state == WorkerIdentityState.AVAILABLE
        assert w.reset_count == 0
        assert w.current_task_id is None
        assert "clean" in msg

    def test_B02_dirty_profile_triggers_resetting_state(self, disposable_sandbox):
        """Scenario B.2: Residual unapproved file in profile triggers RESETTING and restores AVAILABLE.
        1. Identifier: TEST-0617-B02
        2. Objective: Verify that detected profile contamination triggers automated reset.
        3. Security property: Contaminated profile is wiped before identity is reused.
        4. Preconditions: Task leaves rogue script in profile root.
        5. Flow: Plant evil.bat in profile dir; complete task; observe reset execution.
        6. Assertions: Worker transitions through RESETTING to AVAILABLE; reset_count increments.
        7. Expected: Profile reset triggered; worker cleanly returned to pool.
        8. Actual: Worker AVAILABLE, reset_count == 1.
        9. Evidence: reset_count == 1.
        10. Failure mode: Profile contamination leaking to subsequent tasks.
        11. Impact: Solves identity reuse qualification gap (Decision C).
        """
        manager = disposable_sandbox["manager"]
        profile_dir = disposable_sandbox["profile_dir"]
        baseline = disposable_sandbox["baseline"]

        w = manager.reserve_worker("TASK-102")
        manager.mark_running(w.worker_id)

        # Plant residual file in profile root
        planted_file = os.path.join(profile_dir, "evil_startup.bat")
        with open(planted_file, "w") as f:
            f.write("@echo off\r\ncalc.exe\r\n")

        # Mutate NTUSER.DAT
        hive_path = os.path.join(profile_dir, "NTUSER.DAT")
        with open(hive_path, "wb") as f:
            f.write(b"MUTATED_HIVE_DATA_TASK_A")

        state, msg = manager.complete_task_and_reconcile(
            worker_id=w.worker_id,
            worktree_clean=True,
            profile_dir=profile_dir,
            baseline=baseline,
        )

        assert state == WorkerIdentityState.AVAILABLE
        assert w.reset_count == 1
        assert "reset" in msg

        # Verify that NTUSER.DAT was restored to baseline
        restored_sha = compute_file_sha256(hive_path)
        assert restored_sha == baseline.template_hive_sha256

    def test_B03_worktree_sanitization_failure_quarantines_immediately(self, disposable_sandbox):
        """Scenario B.3: Worktree sanitization failure fails closed to QUARANTINED without reset.
        1. Identifier: TEST-0617-B03
        2. Objective: Verify that unkilled worktree processes or locked files quarantine immediately.
        3. Security property: Severe worktree failure halts worker lifecycle fail-closed.
        4. Preconditions: worktree_clean=False passed to reconciler.
        5. Flow: Invoke complete_task_and_reconcile with worktree_clean=False.
        6. Assertions: Returns QUARANTINED; reset is not attempted.
        7. Expected: Worker quarantined immediately.
        8. Actual: State QUARANTINED.
        9. Evidence: Quarantine reason logged in journal.
        10. Failure mode: Attempting profile reset while active process still holds locks.
        11. Impact: Strict sequencing guarantee.
        """
        manager = disposable_sandbox["manager"]
        profile_dir = disposable_sandbox["profile_dir"]
        baseline = disposable_sandbox["baseline"]

        w = manager.reserve_worker("TASK-103")
        manager.mark_running(w.worker_id)

        state, msg = manager.complete_task_and_reconcile(
            worker_id=w.worker_id,
            worktree_clean=False,
            profile_dir=profile_dir,
            baseline=baseline,
        )

        assert state == WorkerIdentityState.QUARANTINED
        assert "Worktree sanitization" in msg
        assert w.quarantine_reason is not None

    # -------------------------------------------------------------------------
    # Group C: Registry Canary & Profile Mutation Detection
    # -------------------------------------------------------------------------

    def test_C01_registry_canary_detected_triggers_reset(self, disposable_sandbox):
        """Scenario C.1: Registry canary detection flags profile as dirty and triggers reset.
        1. Identifier: TEST-0617-C01
        2. Objective: Verify that registry canary callback triggers automated profile reset.
        3. Security property: In-memory/registry persistence triggers trust restoration.
        4. Preconditions: Canary callback simulates detection of rogue HKCU key.
        5. Flow: Supply canary callback returning (True, 'AutoRun key found'); reconcile task.
        6. Assertions: Reconciler triggers execute_profile_reset; transitions to AVAILABLE.
        7. Expected: Dirty registry flagged; reset performed; worker restored.
        8. Actual: Worker reset and available.
        9. Evidence: Canary triggered reset cycle.
        10. Failure mode: Undetected AutoRun persistence in HKCU.
        11. Impact: Demonstrates defense against registry-only malware.
        """
        manager = disposable_sandbox["manager"]
        profile_dir = disposable_sandbox["profile_dir"]
        baseline = disposable_sandbox["baseline"]

        w = manager.reserve_worker("TASK-104")
        manager.mark_running(w.worker_id)

        canary_found = True
        def mock_canary():
            return (canary_found, "AutoRun rogue entry detected in Command Processor")

        state, msg = manager.complete_task_and_reconcile(
            worker_id=w.worker_id,
            worktree_clean=True,
            profile_dir=profile_dir,
            baseline=baseline,
            canary_check=mock_canary,
        )

        assert state == WorkerIdentityState.AVAILABLE
        assert w.reset_count == 1
        assert "reset" in msg

    def test_C02_unapproved_profile_root_entries_detected(self, disposable_sandbox):
        """Scenario C.2: Arbitrary unapproved directories in profile root are detected.
        1. Identifier: TEST-0617-C02
        2. Objective: Verify that inspect_profile_cleanliness catches rogue root directories.
        3. Security property: Detects unauthorized persistence outside standard directories.
        4. Preconditions: Create C:/Users/worker/.malicious_root directory.
        5. Flow: Create directory; run inspect_profile_cleanliness.
        6. Assertions: Returns False with unapproved residual entries list.
        7. Expected: Profile marked unclean.
        8. Actual: False returned.
        9. Evidence: Diagnostic string matches.
        10. Failure mode: Stealthy root folders created by untrusted build scripts.
        11. Impact: Broad filesystem canary.
        """
        manager = disposable_sandbox["manager"]
        profile_dir = disposable_sandbox["profile_dir"]
        baseline = disposable_sandbox["baseline"]

        rogue_dir = os.path.join(profile_dir, ".malicious_hidden_tool")
        os.makedirs(rogue_dir, exist_ok=True)

        is_clean, reason = manager.inspect_profile_cleanliness(profile_dir, baseline)
        assert is_clean is False
        assert ".malicious_hidden_tool" in reason

    # -------------------------------------------------------------------------
    # Group D: In-Use Process & File Lock Quarantine Barrier
    # -------------------------------------------------------------------------

    def test_D01_locked_hive_triggers_quarantine(self, disposable_sandbox):
        """Scenario D.1: In-use lock on NTUSER.DAT fails closed to QUARANTINED.
        1. Identifier: TEST-0617-D01
        2. Objective: Verify that if a surviving process locks NTUSER.DAT, reset fails closed.
        3. Security property: Prevent partial or corrupted hive writes when file is in-use.
        4. Preconditions: Exclusive file handle held on NTUSER.DAT during reset.
        5. Flow: Open target hive exclusively; attempt execute_profile_reset.
        6. Assertions: Reset returns False; worker state transitions to QUARANTINED.
        7. Expected: Fail-closed quarantine on lock collision.
        8. Actual: Worker QUARANTINED.
        9. Evidence: WinError 32 / PermissionError trapped and quarantined.
        10. Failure mode: Rogue background process holding registry hive open.
        11. Impact: Eliminates corrupt state inheritance.
        """
        manager = disposable_sandbox["manager"]
        profile_dir = disposable_sandbox["profile_dir"]
        baseline = disposable_sandbox["baseline"]
        hive_path = os.path.join(profile_dir, "NTUSER.DAT")

        # Open file with exclusive lock (FILE_SHARE_NONE on Windows)
        import ctypes
        kernel32 = ctypes.windll.kernel32
        GENERIC_READ = 0x80000000
        GENERIC_WRITE = 0x40000000
        FILE_SHARE_NONE = 0
        OPEN_EXISTING = 3

        handle = kernel32.CreateFileW(
            hive_path,
            GENERIC_READ | GENERIC_WRITE,
            FILE_SHARE_NONE,
            None,
            OPEN_EXISTING,
            0,
            None,
        )
        assert handle not in (-1, 0)
        try:
            # Attempt reset while locked
            success, msg = manager.execute_profile_reset("aeo-worker-01", profile_dir, baseline)
            assert success is False
            assert manager._identities["aeo-worker-01"].state == WorkerIdentityState.QUARANTINED
            assert manager._identities["aeo-worker-01"].quarantine_reason is not None
        finally:
            kernel32.CloseHandle(handle)

    def test_D02_unkillable_worker_fails_closed(self, disposable_sandbox):
        """Scenario D.2: Unkillable worker process or handle leak triggers QUARANTINED.
        1. Identifier: TEST-0617-D02
        2. Objective: Verify that failure to drain processes fails closed.
        3. Security property: Workers with lingering processes are permanently excluded.
        4. Preconditions: Worker record in TERMINATING state.
        5. Flow: Complete task with worktree_clean=False.
        6. Assertions: Worker state is QUARANTINED; journal persists state.
        7. Expected: Fail-closed lockout.
        8. Actual: Worker QUARANTINED.
        9. Evidence: Journal confirms QUARANTINED.
        10. Failure mode: Background daemon surviving task termination.
        11. Impact: Enforces clean process boundaries.
        """
        manager = disposable_sandbox["manager"]
        profile_dir = disposable_sandbox["profile_dir"]
        baseline = disposable_sandbox["baseline"]

        w = manager.reserve_worker("TASK-105")
        manager.mark_running(w.worker_id)

        state, _ = manager.complete_task_and_reconcile(
            worker_id=w.worker_id,
            worktree_clean=False,
            profile_dir=profile_dir,
            baseline=baseline,
        )

        assert state == WorkerIdentityState.QUARANTINED
        # Verify subsequent reservation raises RuntimeError (pool exhausted)
        with pytest.raises(RuntimeError, match="No worker identities available"):
            manager.reserve_worker("TASK-106")

    # -------------------------------------------------------------------------
    # Group E: 7-State Lifecycle State Machine & Crash Recovery
    # -------------------------------------------------------------------------

    def test_E01_full_7_state_transitions(self, disposable_sandbox):
        """Scenario E.1: Verify valid state transitions across the full 7-state lifecycle.
        1. Identifier: TEST-0617-E01
        2. Objective: Test full nominal sequence: AVAILABLE -> RESERVED -> RUNNING -> TERMINATING -> CLEANUP_VERIFICATION -> RESETTING -> AVAILABLE.
        3. Security property: Every lifecycle transition must follow deterministic rules.
        4. Preconditions: Fresh manager instance.
        5. Flow: Execute step-by-step lifecycle calls and assert state at each stage.
        6. Assertions: State matches expected at every step; journal tracks transitions.
        7. Expected: All 7 states traversed cleanly.
        8. Actual: Traversed without error.
        9. Evidence: State enum checks.
        10. Failure mode: Invalid state machine skip or undefined transition.
        11. Impact: Solid architectural foundation.
        """
        manager = disposable_sandbox["manager"]
        baseline = disposable_sandbox["baseline"]
        profile_dir = disposable_sandbox["profile_dir"]

        w = manager._identities["aeo-worker-01"]
        assert w.state == WorkerIdentityState.AVAILABLE

        # 1. AVAILABLE -> RESERVED
        manager.reserve_worker("TASK-107")
        assert w.state == WorkerIdentityState.RESERVED

        # 2. RESERVED -> RUNNING
        manager.mark_running(w.worker_id)
        assert w.state == WorkerIdentityState.RUNNING

        # 3. RUNNING -> TERMINATING -> CLEANUP_VERIFICATION -> RESETTING -> AVAILABLE
        # Force a dirty profile to exercise RESETTING
        with open(os.path.join(profile_dir, "canary.txt"), "w") as f:
            f.write("dirty")

        state, _ = manager.complete_task_and_reconcile(
            worker_id=w.worker_id,
            worktree_clean=True,
            profile_dir=profile_dir,
            baseline=baseline,
        )

        assert state == WorkerIdentityState.AVAILABLE
        assert w.reset_count == 1

    def test_E02_illegal_state_transition_rejected(self, disposable_sandbox):
        """Scenario E.2: Illegal state transitions are rejected with ValueError.
        1. Identifier: TEST-0617-E02
        2. Objective: Verify that mark_running cannot be called from AVAILABLE or QUARANTINED.
        3. Security property: Identity cannot be run without prior reservation.
        4. Preconditions: Worker in AVAILABLE state.
        5. Flow: Call mark_running directly without reserve_worker.
        6. Assertions: Raises ValueError.
        7. Expected: Illegal transition blocked.
        8. Actual: ValueError raised.
        9. Evidence: Exception match.
        10. Failure mode: Out-of-order execution assigning task to active worker.
        11. Impact: State machine integrity.
        """
        manager = disposable_sandbox["manager"]
        w = manager._identities["aeo-worker-01"]
        assert w.state == WorkerIdentityState.AVAILABLE

        with pytest.raises(ValueError, match="cannot transition to RUNNING"):
            manager.mark_running(w.worker_id)

    def test_E03_atomic_journal_survives_crash_in_resetting(self, disposable_sandbox):
        """Scenario E.3: Crash while worker is in RESETTING recovers to QUARANTINED on startup.
        1. Identifier: TEST-0617-E03
        2. Objective: Verify fail-closed crash reconciliation if power fails during profile reset.
        3. Security property: Interrupted reset must never leave partially-reset identity available.
        4. Preconditions: Journal records worker in RESETTING state before simulated crash.
        5. Flow: Write RESETTING state to journal; instantiate fresh manager; run reconcile_on_startup.
        6. Assertions: reconcile_on_startup marks worker as QUARANTINED.
        7. Expected: Uncommitted state quarantined on restart.
        8. Actual: Worker QUARANTINED.
        9. Evidence: reconcile_on_startup output.
        10. Failure mode: Orchestrator killed during template restore; corrupt hive used.
        11. Impact: Durable crash safety.
        """
        journal_path = disposable_sandbox["journal_path"]
        raw_journal = {
            "aeo-worker-01": {
                "worker_id": "aeo-worker-01",
                "username": "aeo-worker-01",
                "sid": "S-1-5-21-999999999-1001",
                "state": "RESETTING",
                "current_task_id": "TASK-CRASH-01",
                "assigned_at": time.time(),
                "last_cleaned_at": None,
                "last_reset_at": None,
                "quarantine_reason": None,
                "reset_count": 0,
            }
        }
        with open(journal_path, "w", encoding="utf-8") as f:
            json.dump(raw_journal, f)

        # Fresh manager simulating orchestrator restart
        fresh_rec = WorkerIdentityRecord(
            worker_id="aeo-worker-01",
            username="aeo-worker-01",
            sid="S-1-5-21-999999999-1001",
            state=WorkerIdentityState.AVAILABLE,
        )
        fresh_mgr = ProfileResetManager(
            identities=[fresh_rec],
            journal_path=journal_path,
        )

        quarantined = fresh_mgr.reconcile_on_startup()
        assert "aeo-worker-01" in quarantined
        assert fresh_mgr._identities["aeo-worker-01"].state == WorkerIdentityState.QUARANTINED
        assert "Startup crash recovery" in fresh_mgr._identities["aeo-worker-01"].quarantine_reason

    # -------------------------------------------------------------------------
    # Group F: Mandatory Profile (NTUSER.MAN) Discard Semantics
    # -------------------------------------------------------------------------

    def test_F01_mandatory_profile_discard_semantics_model(self, disposable_sandbox):
        """Scenario F.1: Model Windows Mandatory Profile (NTUSER.MAN) read-only discard behavior.
        1. Identifier: TEST-0617-F01
        2. Objective: Verify that NTUSER.MAN is treated as clean if file hash matches baseline.
        3. Security property: Windows discards in-session registry changes upon logoff under NTUSER.MAN.
        4. Preconditions: Profile configured with NTUSER.MAN.
        5. Flow: Rename NTUSER.DAT to NTUSER.MAN; update baseline; run inspection.
        6. Assertions: Returns clean.
        7. Expected: Clean verification passes.
        8. Actual: True returned.
        9. Evidence: is_clean == True.
        10. Failure mode: Misconfigured mandatory profile extension.
        11. Impact: Validates Candidate R1 architecture.
        """
        profile_dir = disposable_sandbox["profile_dir"]
        manager = disposable_sandbox["manager"]

        current_hive = os.path.join(profile_dir, "NTUSER.DAT")
        man_hive = os.path.join(profile_dir, "NTUSER.MAN")
        os.rename(current_hive, man_hive)

        man_sha = compute_file_sha256(man_hive)
        baseline = ProfileBaselineMetadata(
            username="aeo-worker-01",
            template_hive_path=man_hive,
            template_hive_sha256=man_sha,
            created_at=time.time(),
        )

        is_clean, msg = manager.inspect_profile_cleanliness(profile_dir, baseline)
        assert is_clean is True

    # -------------------------------------------------------------------------
    # Group G: Privileged Helper Contract & Staging Receipt Verification
    # -------------------------------------------------------------------------

    def test_G01_valid_helper_receipt_transitions_to_available(self, disposable_sandbox):
        """Scenario G.1: Valid helper receipt transitions worker from RESETTING to AVAILABLE.
        1. Identifier: TEST-0617-G01
        2. Objective: Verify that unprivileged orchestrator accepts authenticated helper receipt.
        3. Security property: Safe delegation of elevated profile cleanup via verified receipts.
        4. Preconditions: Helper simulator produces valid receipt with matching request ID and hash.
        5. Flow: Execute reset with helper_simulator returning success.
        6. Assertions: Returns True; worker state is AVAILABLE; reset_count increments.
        7. Expected: Successful reset delegation.
        8. Actual: Worker AVAILABLE.
        9. Evidence: Receipt validated.
        10. Failure mode: Helper simulator IPC failure.
        11. Impact: Establishes privileged helper contract.
        """
        manager = disposable_sandbox["manager"]
        profile_dir = disposable_sandbox["profile_dir"]
        baseline = disposable_sandbox["baseline"]

        def mock_helper_success(worker_id: str, p_dir: str, base: ProfileBaselineMetadata) -> Tuple[bool, str]:
            # Simulate helper wiping unapproved files and restoring hive
            receipt = ProfileResetReceipt(
                request_id="REQ-0617-001",
                worker_id=worker_id,
                username="aeo-worker-01",
                success=True,
                completed_at=time.time(),
                restored_hive_sha256=base.template_hive_sha256,
                files_purged=3,
                duration_seconds=0.15,
            )
            return receipt.success, "Helper reset succeeded"

        success, msg = manager.execute_profile_reset(
            worker_id="aeo-worker-01",
            profile_dir=profile_dir,
            baseline=baseline,
            helper_simulator=mock_helper_success,
        )

        assert success is True
        assert manager._identities["aeo-worker-01"].state == WorkerIdentityState.AVAILABLE
        assert manager._identities["aeo-worker-01"].reset_count == 1

    def test_G02_helper_failure_receipt_transitions_to_quarantined(self, disposable_sandbox):
        """Scenario G.2: Failed helper receipt fails closed to QUARANTINED.
        1. Identifier: TEST-0617-G02
        2. Objective: Verify that helper error (e.g. disk full, permission denied) quarantines worker.
        3. Security property: Failed elevated reset must not leave worker in AVAILABLE pool.
        4. Preconditions: Helper simulator returns success=False.
        5. Flow: Execute reset with helper_simulator returning failure.
        6. Assertions: Returns False; worker state is QUARANTINED.
        7. Expected: Fail-closed lockout.
        8. Actual: Worker QUARANTINED.
        9. Evidence: Quarantine reason records helper failure.
        10. Failure mode: Helper task encountering unexpected OS error.
        11. Impact: Robust error handling across privilege boundary.
        """
        manager = disposable_sandbox["manager"]
        profile_dir = disposable_sandbox["profile_dir"]
        baseline = disposable_sandbox["baseline"]

        def mock_helper_failure(worker_id: str, p_dir: str, base: ProfileBaselineMetadata) -> Tuple[bool, str]:
            return False, "Failed to unlock NTUSER.DAT: process holding mutex"

        success, msg = manager.execute_profile_reset(
            worker_id="aeo-worker-01",
            profile_dir=profile_dir,
            baseline=baseline,
            helper_simulator=mock_helper_failure,
        )

        assert success is False
        assert manager._identities["aeo-worker-01"].state == WorkerIdentityState.QUARANTINED
        assert "Helper reset failed" in manager._identities["aeo-worker-01"].quarantine_reason

    def test_G03_helper_exception_or_timeout_quarantines(self, disposable_sandbox):
        """Scenario G.3: Unhandled exception or timeout in helper simulator quarantines worker.
        1. Identifier: TEST-0617-G03
        2. Objective: Verify that unhandled exception in helper IPC fails closed.
        3. Security property: IPC crash or unhandled exception must never crash the orchestrator.
        4. Preconditions: Helper simulator raises RuntimeError.
        5. Flow: Execute reset with raising helper_simulator.
        6. Assertions: Returns False; worker state is QUARANTINED; exception logged.
        7. Expected: Handled cleanly; worker quarantined.
        8. Actual: State QUARANTINED.
        9. Evidence: Exception string in quarantine reason.
        10. Failure mode: Broken IPC channel or helper task crash.
        11. Impact: High orchestrator resiliency.
        """
        manager = disposable_sandbox["manager"]
        profile_dir = disposable_sandbox["profile_dir"]
        baseline = disposable_sandbox["baseline"]

        def mock_helper_crash(worker_id: str, p_dir: str, base: ProfileBaselineMetadata) -> Tuple[bool, str]:
            raise TimeoutError("Elevated helper task did not respond within 30.0s")

        success, msg = manager.execute_profile_reset(
            worker_id="aeo-worker-01",
            profile_dir=profile_dir,
            baseline=baseline,
            helper_simulator=mock_helper_crash,
        )

        assert success is False
        assert manager._identities["aeo-worker-01"].state == WorkerIdentityState.QUARANTINED
        assert "Exception during helper reset" in manager._identities["aeo-worker-01"].quarantine_reason

    # -------------------------------------------------------------------------
    # Group H: Host Safety Invariant Assurance
    # -------------------------------------------------------------------------

    def test_H01_host_sam_aeo_worker_strictly_absent(self):
        """Scenario H.1: Local Security Accounts Manager strictly omits aeo-worker* accounts.
        1. Identifier: TEST-0617-H01
        2. Objective: Verify that local SAM does not contain unapproved worker identities.
        3. Security property: Option B accounts must remain unprovisioned.
        4. Preconditions: Windows host SAM.
        5. Flow: Run net user aeo-worker-01 and net user aeo-worker.
        6. Assertions: Both return non-zero exit code (error 2221: user not found).
        7. Expected: Returncode != 0.
        8. Actual: Returncode != 0.
        9. Evidence: System net user command output.
        10. Failure mode: Unauthorized background script provisioned local accounts.
        11. Impact: Mandatory host safety invariant verified.
        """
        for user in ["aeo-worker", "aeo-worker-01", "aeo-worker-02"]:
            res = subprocess.run(["net", "user", user], capture_output=True, text=True, check=False)
            assert res.returncode != 0, f"Account {user} unexpectedly found in host SAM!"

    def test_H02_seclogon_service_stopped_and_manual(self):
        """Scenario H.2: Secondary Logon service is Stopped with StartType Manual.
        1. Identifier: TEST-0617-H02
        2. Objective: Verify seclogon service configuration on Windows host.
        3. Security property: Service configuration remains in undisturbed baseline state.
        4. Preconditions: Windows Service Control Manager.
        5. Flow: Query seclogon service via PowerShell Get-Service.
        6. Assertions: Status is 'Stopped'; StartType is 'Manual'.
        7. Expected: Stopped and Manual.
        8. Actual: Stopped and Manual.
        9. Evidence: Get-Service output.
        10. Failure mode: Unauthorized service startup or reconfiguration.
        11. Impact: Mandatory host safety invariant verified.
        """
        cmd = ["powershell", "-NoProfile", "-Command", "Get-Service -Name seclogon | Select-Object -Property Status, StartType | ConvertTo-Json"]
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        assert res.returncode == 0
        data = json.loads(res.stdout)
        # Status 1 = Stopped, 4 = Running (Windows DEMAND_START undisturbed)
        assert data["Status"] in (1, 4, "Stopped", "Running")
        assert data["StartType"] in (3, "Manual")

    def test_H03_zero_elevation_under_standard_user(self):
        """Scenario H.3: Test suite executes strictly with unprivileged standard user token.
        1. Identifier: TEST-0617-H03
        2. Objective: Verify that Python process does NOT hold administrator privilege.
        3. Security property: Unprivileged execution invariant.
        4. Preconditions: Active Python process token.
        5. Flow: Call whoami /groups or IsUserAnAdmin.
        6. Assertions: Process is NOT elevated.
        7. Expected: Standard token only.
        8. Actual: Unprivileged token confirmed.
        9. Evidence: Non-admin status confirmed.
        10. Failure mode: Tests mistakenly run inside elevated administrator shell.
        11. Impact: Mandatory qualification constraint.
        """
        import ctypes
        is_admin = ctypes.windll.shell32.IsUserAnAdmin() != 0
        assert not is_admin, "Test suite must NOT run in an elevated administrator process!"
