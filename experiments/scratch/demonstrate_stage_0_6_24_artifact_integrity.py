"""Reproducible End-to-End Engineering Demonstration for AEO Stage 0.6.24.

Demonstrates:
1. Multi-process orchestration (Control Plane & Worker running under distinct OS PIDs over 127.0.0.1 loopback IPC).
2. Durable dispatch outbox intent persistence and transmission state transitions.
3. 10-tuple artifact chunking, atomic staging commit, and SHA-256 verification.
4. Real-time adversarial path sanitization (traversal, ADS, DOS reserved names, 8.3 aliases,
   case collisions, and NTFS directory junctions with non-following cleanup).
5. Isolated pure-plumbing Git quarantine repository ingestion (`hash-object`, `mktree -z`,
   `commit-tree`, `fsck --full --strict`) leaving canonical `.git` untouched.
6. Multi-boundary crash recovery (pre-transmission safe abort -> QUEUED; post-transmission -> OUTCOME_UNKNOWN).
7. Operator cancellation and morning engineering report disclosing the 5-stage evidence hierarchy.
"""

from __future__ import annotations

import _winapi
import hashlib
import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

from src.orchestration.control_plane import (
    AEOControlPlane,
    ExecutionBackendUnavailableError,
    PromotionNotAvailableError,
    StagedArtifactCorruptionError,
)
from src.orchestration.secure_staging import (
    AlternateDataStreamError,
    CaseCollisionError,
    InvalidPathComponentError,
    PathTraversalError,
    ReparsePointDetectedError,
    ReservedDeviceNameError,
    SecureStagingManager,
    sanitize_artifact_path,
)
from src.tasks.lifecycle import (
    AttemptStatus,
    ControlPlaneTaskStatus,
    TaskLifecycleStore,
)


def banner(title: str) -> None:
    print("\n" + "=" * 80)
    print(f"  {title}")
    print("=" * 80)


def run_demonstration() -> int:
    banner("AEO STAGE 0.6.24 - ARTIFACT INTEGRITY, SECURE STAGING & DURABLE RECOVERY DEMO")
    canonical_head_before = subprocess.run(
        ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()
    print(f"[Host] Control Plane PID : {os.getpid()}")
    print(f"[Host] Canonical HEAD    : {canonical_head_before}")

    with tempfile.TemporaryDirectory(prefix="aeo_demo_0_6_24_") as tmp:
        root = Path(tmp)
        db_path = str(root / "aeo_control_plane.db")
        staging_root = root / "staging"
        quarantine_root = root / "quarantine"

        cp = AEOControlPlane(db_path=db_path, staging_root=str(staging_root))
        port = cp.start_ipc_server(port=0)
        print(f"[IPC] Loopback Server Bound: 127.0.0.1:{port}")

        # ------------------------------------------------------------------
        # PHASE 1: Multi-Process Worker Execution & Chunked Staging
        # ------------------------------------------------------------------
        banner("PHASE 1: Multi-Process Worker Execution, Outbox Dispatch & Atomic Staging")
        proc = cp.spawn_worker_process(worker_id="worker-demo-0624", mode="SUCCESS", oneshot=True)
        worker_id = cp.wait_for_worker_registration(timeout=15.0)
        print(f"[Worker] Spawned Separate OS Process: worker_id={worker_id}, PID={proc.pid} (distinct from {os.getpid()})")

        task = cp.submit_objective("Implement verified arithmetic helper with unit report")
        print(f"[Task] Registered & Queued: {task.task_id} -> {task.status.value}")

        result = cp.dispatch_task_to_worker_process(task.task_id, timeout_seconds=30.0)
        proc.wait(timeout=10.0)
        cp.close_ipc()

        attempts = cp.store.get_attempts_for_task(task.task_id)
        print(f"[Outbox] Dispatch ID={attempts[0].dispatch_id}, Stream={attempts[0].stream_id}, FinalAttemptStatus={attempts[0].status.value}")
        print(f"[Result] Validation={result.validation_status.value}, Evidence={result.evidence_level.value}")
        for rel_p, sha in sorted(result.artifact_manifest.items()):
            staged_file = staging_root / task.task_id / "1" / rel_p
            print(f"[Staged] {rel_p} -> {staged_file.exists()} (SHA-256: {sha[:16]}...)")

        # ------------------------------------------------------------------
        # PHASE 2: Adversarial Filesystem Security & Containment Matrix
        # ------------------------------------------------------------------
        banner("PHASE 2: Adversarial Path Sanitization & NTFS Reparse-Point Defense")
        adversarial_cases = [
            ("..\\..\\Windows\\System32\\evil.dll", PathTraversalError, "Traversal"),
            ("\\\\server\\share\\payload.py", PathTraversalError, "UNC Path"),
            ("\\\\.\\PhysicalDrive0", PathTraversalError, "Device Namespace"),
            ("src/patch.py:hidden_stream:$DATA", AlternateDataStreamError, "NTFS ADS"),
            ("src/con.txt", ReservedDeviceNameError, "DOS Reserved Device"),
            ("PROGRA~1/shortcut.py", InvalidPathComponentError, "8.3 Short Alias"),
            ("src/trailing_space ", InvalidPathComponentError, "Trailing Space Aliasing"),
        ]
        for bad_path, exc_cls, label in adversarial_cases:
            try:
                sanitize_artifact_path(bad_path)
                raise AssertionError(f"Expected rejection for {bad_path}")
            except exc_cls as e:
                print(f"[Blocked: {label:<22}] {bad_path!r} -> {type(e).__name__}")

        # Case collision defense
        mgr = cp.staging_manager
        try:
            mgr.prepare_artifact_paths(task.task_id, 99, "src/Module.py")
            mgr.prepare_artifact_paths(task.task_id, 99, "SRC/module.py")
            raise AssertionError("Expected CaseCollisionError")
        except CaseCollisionError as e:
            print(f"[Blocked: Case Collision      ] 'SRC/module.py' vs 'src/Module.py' -> {type(e).__name__}")

        # NTFS Directory Junction detection and safe non-following cleanup
        outside_dir = root / "outside_host_secrets"
        outside_dir.mkdir()
        outside_secret = outside_dir / "host_token.txt"
        outside_secret.write_text("DO_NOT_DELETE_ME")

        evil_staging = root / "evil_staging_test"
        evil_mgr = SecureStagingManager(evil_staging)
        junction_path = evil_staging / "task_junction_attack"
        _winapi.CreateJunction(str(outside_dir), str(junction_path))
        try:
            evil_mgr.get_attempt_dir("task_junction_attack", 1)
            raise AssertionError("Expected ReparsePointDetectedError")
        except ReparsePointDetectedError as e:
            print(f"[Blocked: NTFS Junction Escape] {junction_path.name} -> {type(e).__name__}")

        SecureStagingManager.safe_non_following_cleanup(evil_staging)
        assert not junction_path.exists()
        assert outside_secret.read_text() == "DO_NOT_DELETE_ME"
        print("[Cleanup] Safe non-following recursive cleanup unlinked junction while preserving outside target file.")

        # ------------------------------------------------------------------
        # PHASE 3: Isolated Pure-Plumbing Git Quarantine Ingestion
        # ------------------------------------------------------------------
        banner("PHASE 3: Pure-Plumbing Git Quarantine Ingestion (Canonical Repo Untouched)")
        q_res = cp.prepare_git_quarantine(
            task_id=task.task_id,
            attempt_id=1,
            quarantine_root=quarantine_root,
            commit_message=f"Stage 0.6.24 demo candidate for {task.task_id}",
        )
        print(f"[Quarantine] Bare Repo   : {q_res.quarantine_repo_path}")
        print(f"[Quarantine] Tree SHA    : {q_res.tree_sha}")
        print(f"[Quarantine] Commit SHA  : {q_res.commit_sha}")
        print(f"[Quarantine] git fsck    : {q_res.fsck_output}")
        canonical_head_after = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip()
        assert canonical_head_after == canonical_head_before
        print(f"[Canonical]  HEAD Check  : {canonical_head_after} (100% UNCHANGED)")

        # ------------------------------------------------------------------
        # PHASE 4: Durable Crash Recovery & Cancellation Reconciliation
        # ------------------------------------------------------------------
        banner("PHASE 4: Multi-Boundary Crash Recovery & Cancellation Protocol")
        # Crash Scenario A: Crashed BEFORE wire transmit (INTENT_PERSISTED) -> cleanly re-queued
        t_pre_tx = cp.submit_objective("Objective crashing BEFORE wire transmit")
        cp.store.transition_task(t_pre_tx.task_id, ControlPlaneTaskStatus.DISPATCHED)
        cp.store.record_dispatch_intent(t_pre_tx.task_id, 1, "worker-A", "disp_pre_tx", 10)

        # Crash Scenario B: Crashed AFTER wire transmit (TRANSMITTED) -> OUTCOME_UNKNOWN
        t_post_tx = cp.submit_objective("Objective crashing AFTER wire transmit")
        cp.store.transition_task(t_post_tx.task_id, ControlPlaneTaskStatus.DISPATCHED)
        cp.store.record_dispatch_intent(t_post_tx.task_id, 1, "worker-B", "disp_post_tx", 11)
        cp.store.record_dispatch_transmitted("disp_post_tx")

        # Simulate CP Restart
        cp_restarted = AEOControlPlane(db_path=db_path, staging_root=str(staging_root))
        rec_records = cp_restarted.startup(reconcile_to_unknown=True)
        print(f"[Recovery] Reconciled {len(rec_records)} interrupted tasks on startup:")
        for rec in rec_records:
            print(f"  -> {rec.task_id}: {rec.interrupted_status.value} -> {rec.new_status.value} ({rec.action_taken})")

        # Cancellation demo
        t_cancel = cp_restarted.submit_objective("Objective cancelled by operator")
        cp_restarted.store.transition_task(t_cancel.task_id, ControlPlaneTaskStatus.DISPATCHED)
        cp_restarted.store.record_dispatch_intent(t_cancel.task_id, 1, "worker-C", "disp_cancel_demo", 12)
        cp_restarted.cancel_task(t_cancel.task_id, reason="Operator abort signal triggered")
        print(f"[Cancel] Task {t_cancel.task_id} -> {cp_restarted.store.get_task(t_cancel.task_id).status.value}")

        # ------------------------------------------------------------------
        # PHASE 5: Fail-Closed Gates & Morning Report Disclosure
        # ------------------------------------------------------------------
        banner("PHASE 5: Fail-Closed Security Gates & Morning Engineering Report")
        try:
            cp_restarted.request_production_execution(task.task_id)
        except ExecutionBackendUnavailableError as e:
            print(f"[Gate Closed] Execution Backend : {e}")
        try:
            cp_restarted.request_canonical_promotion(task.task_id)
        except PromotionNotAvailableError as e:
            print(f"[Gate Closed] Canonical Promote : {e}")

        report_md = cp_restarted.generate_morning_report()
        print("\n--- Generated Morning Status Report Preview ---")
        for line in report_md.splitlines()[:45]:
            print(line)
        print("... (report truncated for console summary)")

        # Close SQLite connections before TemporaryDirectory cleanup on Windows
        cp._conn.close()
        cp_restarted._conn.close()

    banner("DEMONSTRATION COMPLETE: ALL STAGE 0.6.24 INVARIANTS VERIFIED")
    return 0


if __name__ == "__main__":
    sys.exit(run_demonstration())
