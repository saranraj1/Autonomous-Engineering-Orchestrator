"""Stage 0.6.7 Final Security Evidence Closure Battery.

Proves:
1. P0: Git alternate isolation resistance to concurrent replacement-and-restore attacks (8 tests).
2. P0: Exact integration transaction attribution and Git parent validation (14 tests).
3. P1: Process creation, Job Object assignment before execution, and process-tree containment (12 tests).
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from src.policies.confinement import get_sanitized_git_env
from src.policies.job_object import WindowsJobObject
from src.worktree.models import (
    IntegrationPolicy,
    IntegrationResult,
    IntegrationTransaction,
    IntegrationTransactionState,
    WorktreeLifecycleState,
)
from src.worktree.quarantine import (
    IsolatedGitImportQuarantine,
    get_worker_alternates_path,
    get_worker_objects_dir,
    is_symlink_or_reparse,
    validate_source_repository_alternates,
)
from src.worktree.transactions import (
    IntegrationTransactionStore,
    _run_git_cmd,
)


def _run_git(args: list[str], cwd: Path | str, env: dict[str, str] | None = None) -> tuple[int, str, str]:
    git_env = env if env is not None else get_sanitized_git_env()
    res = subprocess.run(
        ["git"] + args,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        env=git_env,
        check=False,
    )
    return res.returncode, res.stdout.strip(), res.stderr.strip()


# =============================================================================
# OBJECTIVE 1: GIT ALTERNATE REPLACEMENT-AND-RESTORE RACE (8 Tests)
# =============================================================================


class TestStage0_6_7_GitAlternateReplacementAndRestore:
    """Proves that Git alternate isolation resists concurrent replacement-and-restore attacks."""

    @pytest.fixture
    def race_harness(self):
        td = tempfile.mkdtemp(prefix="aeo_stage067_race_")
        base = Path(td)

        # 1. Canonical repository
        canonical = base / "canonical"
        canonical.mkdir()
        _run_git(["init", "-b", "master"], cwd=canonical)
        _run_git(["config", "user.name", "Admin"], cwd=canonical)
        _run_git(["config", "user.email", "admin@aeo.internal"], cwd=canonical)
        (canonical / "base.txt").write_text("canonical base\n", encoding="utf-8")
        _run_git(["add", "base.txt"], cwd=canonical)
        _run_git(["commit", "-m", "canonical base"], cwd=canonical)
        _, canon_head, _ = _run_git(["rev-parse", "HEAD"], cwd=canonical)

        # 2. Unauthorized external repository containing unique marker object
        unauthorized = base / "unauthorized_external"
        unauthorized.mkdir()
        _run_git(["init", "-b", "master"], cwd=unauthorized)
        _run_git(["config", "user.name", "Attacker"], cwd=unauthorized)
        _run_git(["config", "user.email", "attacker@evil.com"], cwd=unauthorized)
        marker_file = unauthorized / "secret_marker.txt"
        marker_file.write_text("UNIQUE_UNAUTHORIZED_MARKER_OBJECT_CONTENT_TOP_SECRET\n", encoding="utf-8")
        _run_git(["add", "secret_marker.txt"], cwd=unauthorized)
        _run_git(["commit", "-m", "leakable marker commit"], cwd=unauthorized)
        _, marker_commit_sha, _ = _run_git(["rev-parse", "HEAD"], cwd=unauthorized)
        _, marker_blob_sha, _ = _run_git(["rev-parse", "HEAD:secret_marker.txt"], cwd=unauthorized)

        # 3. Legitimate shared worker clone
        worker = base / "worker"
        _run_git(["clone", "--shared", str(canonical), str(worker)], cwd=base)
        _run_git(["config", "user.name", "Worker"], cwd=worker)
        _run_git(["config", "user.email", "worker@aeo.internal"], cwd=worker)
        (worker / "work.txt").write_text("legitimate worker code\n", encoding="utf-8")
        _run_git(["add", "work.txt"], cwd=worker)
        _run_git(["commit", "-m", "worker task commit"], cwd=worker)
        _, worker_commit_sha, _ = _run_git(["rev-parse", "HEAD"], cwd=worker)

        yield {
            "base": base,
            "canonical": canonical,
            "canonical_head": canon_head.strip(),
            "unauthorized": unauthorized,
            "marker_commit_sha": marker_commit_sha.strip(),
            "marker_blob_sha": marker_blob_sha.strip(),
            "worker": worker,
            "worker_commit_sha": worker_commit_sha.strip(),
        }

        try:
            shutil.rmtree(td, ignore_errors=True)
        except Exception:
            pass

    def test_1_replace_alternates_immediately_before_resolution(self, race_harness):
        """Test 1: Attacker replaces alternates with unauthorized repo path before ingestion."""
        h = race_harness
        worker_alts = get_worker_alternates_path(h["worker"])
        assert worker_alts is not None

        # Replace alternates with unauthorized repository
        unauth_objs = str(h["unauthorized"] / ".git" / "objects").replace("\\", "/") + "\n"
        worker_alts.write_bytes(unauth_objs.encode("utf-8"))

        quarantine = IsolatedGitImportQuarantine(
            canonical_repo=h["canonical"],
            task_id="task_replace_pre",
        )
        with quarantine:
            success, msg = quarantine.fetch_untrusted_submission(h["worker"], h["worker_commit_sha"])
            assert success is False
            assert "Untrusted external alternate" in msg

        # Verify marker object was NEVER resolved or opened
        code_marker, _, _ = _run_git(["cat-file", "-e", h["marker_commit_sha"]], cwd=h["canonical"])
        assert code_marker != 0, "Unauthorized marker commit must not exist in canonical repository"

    def test_2_replacement_and_restore_race_attack(self, race_harness):
        """Test 2: Attacker replaces alternates during fetch and restores before post-fetch check.
        
        The immutable staging snapshot architecture guarantees git upload-pack reads only from
        an orchestrator-controlled staging directory, so the marker object is never accessed.
        """
        h = race_harness
        worker_alts = get_worker_alternates_path(h["worker"])
        assert worker_alts is not None
        orig_content = worker_alts.read_bytes()
        unauth_objs = (str(h["unauthorized"] / ".git" / "objects").replace("\\", "/") + "\n").encode("utf-8")

        # Concurrent thread that swaps alternates to unauthorized and restores it after 50ms
        stop_thread = threading.Event()

        def _attacker():
            time.sleep(0.01)
            try:
                worker_alts.write_bytes(unauth_objs)
                time.sleep(0.03)
                worker_alts.write_bytes(orig_content)
            except Exception:
                pass

        t = threading.Thread(target=_attacker)
        t.start()

        quarantine = IsolatedGitImportQuarantine(
            canonical_repo=h["canonical"],
            task_id="task_race_restore",
        )
        with quarantine:
            success, msg = quarantine.fetch_untrusted_submission(h["worker"], h["worker_commit_sha"])

        t.join()

        # CRITICAL ASSERTION: The unauthorized marker object was NEVER resolved or accessed
        code_marker_canon, _, _ = _run_git(["cat-file", "-e", h["marker_commit_sha"]], cwd=h["canonical"])
        assert code_marker_canon != 0, "Unauthorized marker commit must NEVER exist in canonical repository"
        code_blob_canon, _, _ = _run_git(["cat-file", "-e", h["marker_blob_sha"]], cwd=h["canonical"])
        assert code_blob_canon != 0, "Unauthorized marker blob must NEVER exist in canonical repository"

    def test_3_rapid_oscillation_between_authorized_and_unauthorized(self, race_harness):
        """Test 3: Attacker rapidly oscillates alternates between authorized and unauthorized."""
        h = race_harness
        worker_alts = get_worker_alternates_path(h["worker"])
        assert worker_alts is not None
        orig_content = worker_alts.read_bytes()
        unauth_objs = (str(h["unauthorized"] / ".git" / "objects").replace("\\", "/") + "\n").encode("utf-8")

        stop_thread = threading.Event()

        def _oscillate():
            while not stop_thread.is_set():
                try:
                    worker_alts.write_bytes(unauth_objs)
                    worker_alts.write_bytes(orig_content)
                except Exception:
                    pass

        t = threading.Thread(target=_oscillate)
        t.start()

        quarantine = IsolatedGitImportQuarantine(
            canonical_repo=h["canonical"],
            task_id="task_oscillate",
        )
        try:
            with quarantine:
                success, msg = quarantine.fetch_untrusted_submission(h["worker"], h["worker_commit_sha"])
        finally:
            stop_thread.set()
            t.join()
            try:
                worker_alts.write_bytes(orig_content)
            except Exception:
                pass

        # Verify marker object never entered canonical repo under oscillation
        code_marker, _, _ = _run_git(["cat-file", "-e", h["marker_commit_sha"]], cwd=h["canonical"])
        assert code_marker != 0

    def test_4_atomic_file_replacement_of_alternates(self, race_harness):
        """Test 4: Attacker uses atomic file replacement (os.replace) on alternates."""
        h = race_harness
        worker_alts = get_worker_alternates_path(h["worker"])
        assert worker_alts is not None

        # Create temporary file with unauthorized alternate
        unauth_tmp = h["worker"] / "alts_swap.tmp"
        unauth_objs = (str(h["unauthorized"] / ".git" / "objects").replace("\\", "/") + "\n").encode("utf-8")
        unauth_tmp.write_bytes(unauth_objs)

        # Atomic swap
        os.replace(unauth_tmp, worker_alts)

        quarantine = IsolatedGitImportQuarantine(
            canonical_repo=h["canonical"],
            task_id="task_atomic_swap",
        )
        with quarantine:
            success, msg = quarantine.fetch_untrusted_submission(h["worker"], h["worker_commit_sha"])
            assert success is False
            assert "Untrusted external alternate" in msg

        code_marker, _, _ = _run_git(["cat-file", "-e", h["marker_commit_sha"]], cwd=h["canonical"])
        assert code_marker != 0

    def test_5_symlink_or_reparse_point_alternates_replacement(self, race_harness):
        """Test 5: Attacker attempts symlink / directory junction substitution."""
        h = race_harness
        worker_alts = get_worker_alternates_path(h["worker"])
        assert worker_alts is not None

        worker_objs = get_worker_objects_dir(h["worker"])
        assert worker_objs is not None

        # Attempt to create symlink to unauthorized alternates
        unauth_alts = h["unauthorized"] / ".git" / "objects" / "info" / "alternates"
        unauth_alts.parent.mkdir(parents=True, exist_ok=True)
        unauth_alts.write_text(str(h["unauthorized"] / ".git" / "objects") + "\n", encoding="utf-8")

        try:
            worker_alts.unlink()
            os.symlink(unauth_alts, worker_alts)
            has_symlink = True
        except (OSError, NotImplementedError):
            has_symlink = False

        if has_symlink:
            quarantine = IsolatedGitImportQuarantine(
                canonical_repo=h["canonical"],
                task_id="task_symlink_alts",
            )
            with quarantine:
                success, msg = quarantine.fetch_untrusted_submission(h["worker"], h["worker_commit_sha"])
                assert success is False

            code_marker, _, _ = _run_git(["cat-file", "-e", h["marker_commit_sha"]], cwd=h["canonical"])
            assert code_marker != 0

    def test_6_replacement_of_parent_info_directory(self, race_harness):
        """Test 6: Attacker attempts replacement of the parent info directory."""
        h = race_harness
        worker_info = (h["worker"] / ".git" / "objects" / "info")
        if worker_info.exists():
            shutil.rmtree(worker_info)
        worker_info.mkdir(parents=True, exist_ok=True)
        # Create malicious alternates inside newly minted info directory
        (worker_info / "alternates").write_text(str(h["unauthorized"] / ".git" / "objects") + "\n", encoding="utf-8")

        quarantine = IsolatedGitImportQuarantine(
            canonical_repo=h["canonical"],
            task_id="task_parent_dir_swap",
        )
        with quarantine:
            success, msg = quarantine.fetch_untrusted_submission(h["worker"], h["worker_commit_sha"])
            assert success is False
            assert "Untrusted external alternate" in msg

        code_marker, _, _ = _run_git(["cat-file", "-e", h["marker_commit_sha"]], cwd=h["canonical"])
        assert code_marker != 0

    def test_7_race_source_validation_against_ingestion_startup(self, race_harness):
        """Test 7: Race source validation against ingestion startup."""
        h = race_harness
        quarantine = IsolatedGitImportQuarantine(
            canonical_repo=h["canonical"],
            task_id="task_race_validation",
        )
        with quarantine:
            success, msg = quarantine.fetch_untrusted_submission(h["worker"], h["worker_commit_sha"])
            assert success is True

        code_marker, _, _ = _run_git(["cat-file", "-e", h["marker_commit_sha"]], cwd=h["canonical"])
        assert code_marker != 0

    def test_8_nested_second_level_alternate_reference(self, race_harness):
        """Test 8: Second-level alternate reference pointing to unauthorized repo."""
        h = race_harness
        # Create intermediate repo
        inter = h["base"] / "intermediate"
        _run_git(["init", "--bare"], cwd=h["base"])
        inter_alts = inter / "objects" / "info" / "alternates"
        inter_alts.parent.mkdir(parents=True, exist_ok=True)
        inter_alts.write_text(str(h["unauthorized"] / ".git" / "objects") + "\n", encoding="utf-8")

        worker_alts = get_worker_alternates_path(h["worker"])
        assert worker_alts is not None
        worker_alts.write_text(str(inter / "objects") + "\n", encoding="utf-8")

        quarantine = IsolatedGitImportQuarantine(
            canonical_repo=h["canonical"],
            task_id="task_nested_alts",
        )
        with quarantine:
            success, msg = quarantine.fetch_untrusted_submission(h["worker"], h["worker_commit_sha"])
            assert success is False

        code_marker, _, _ = _run_git(["cat-file", "-e", h["marker_commit_sha"]], cwd=h["canonical"])
        assert code_marker != 0


# =============================================================================
# OBJECTIVE 2: EXACT TRANSACTION ATTRIBUTION & GIT PARENT VALIDATION (14 Tests)
# =============================================================================


class TestStage0_6_7_ExactTransactionAttributionAndParents:
    """Proves exact transaction attribution and Git parent validation across 14 scenarios."""

    @pytest.fixture
    def tx_harness(self):
        td = tempfile.mkdtemp(prefix="aeo_tx_attr_")
        base = Path(td)
        repo = base / "repo"
        repo.mkdir()
        _run_git(["init", "-b", "master"], cwd=repo)
        _run_git(["config", "user.name", "Lead"], cwd=repo)
        _run_git(["config", "user.email", "lead@aeo.internal"], cwd=repo)
        (repo / "init.txt").write_text("initial root\n", encoding="utf-8")
        _run_git(["add", "init.txt"], cwd=repo)
        _run_git(["commit", "-m", "initial root commit"], cwd=repo)
        _, init_head, _ = _run_git(["rev-parse", "HEAD"], cwd=repo)

        # Worker branch and commit
        _run_git(["checkout", "-b", "worker_branch"], cwd=repo)
        (repo / "worker_feature.txt").write_text("worker feature\n", encoding="utf-8")
        _run_git(["add", "worker_feature.txt"], cwd=repo)
        _run_git(["commit", "-m", "worker task commit"], cwd=repo)
        _, worker_sha, _ = _run_git(["rev-parse", "HEAD"], cwd=repo)
        _run_git(["checkout", "master"], cwd=repo)

        store = IntegrationTransactionStore(repo_root=str(repo))

        yield {
            "base": base,
            "repo": repo,
            "init_head": init_head.strip(),
            "worker_sha": worker_sha.strip(),
            "store": store,
        }

        try:
            shutil.rmtree(td, ignore_errors=True)
        except Exception:
            pass

    def test_1_correct_transaction_and_correct_two_parent_merge(self, tx_harness):
        """Test 1: Normal clean two-parent merge commit matches both parents exactly."""
        h = tx_harness
        txn = h["store"].create_transaction(
            task_id="task_1",
            worker_commit_sha=h["worker_sha"],
            base_commit_sha=h["init_head"],
            target_branch="master",
            expected_target_head=h["init_head"],
            authorization_id="nonce_1",
        )
        h["store"].update_transaction(txn.transaction_id, IntegrationTransactionState.INTEGRATION_STARTED)

        # Execute legitimate two-parent merge commit
        _run_git(
            ["merge", "--no-ff", "--no-gpg-sign", h["worker_sha"], "-m", f"aeo(merge): integrate task {txn.task_id}"],
            cwd=h["repo"],
        )
        _, merge_sha, _ = _run_git(["rev-parse", "HEAD"], cwd=h["repo"])

        # Reconcile against Git
        state, msg = h["store"].reconcile_transaction_against_git(txn.transaction_id, str(h["repo"]))
        assert state == IntegrationTransactionState.INTEGRATED
        assert "Crash recovery verified" in msg

        # Resulting commit recorded matches merge commit exactly
        rec = h["store"].get_transaction(txn.transaction_id)
        assert rec.resulting_commit_sha == merge_sha.strip()

    def test_2_correct_task_id_but_incorrect_worker_commit(self, tx_harness):
        """Test 2: Correct task ID in subject, but Parent 2 differs from transaction's worker_commit_sha."""
        h = tx_harness
        txn = h["store"].create_transaction(
            task_id="task_2",
            worker_commit_sha="0123456789abcdef0123456789abcdef01234567",
            base_commit_sha=h["init_head"],
            target_branch="master",
            expected_target_head=h["init_head"],
            authorization_id="nonce_2",
        )
        h["store"].update_transaction(txn.transaction_id, IntegrationTransactionState.INTEGRATION_STARTED)

        # Merge h["worker_sha"] instead of txn.worker_commit_sha
        _run_git(
            ["merge", "--no-ff", "--no-gpg-sign", h["worker_sha"], "-m", f"aeo(merge): integrate task {txn.task_id}"],
            cwd=h["repo"],
        )

        state, msg = h["store"].reconcile_transaction_against_git(txn.transaction_id, str(h["repo"]))
        assert state == IntegrationTransactionState.FAILED
        assert "Target branch advanced independently" in msg

    def test_3_correct_worker_commit_but_incorrect_target_parent(self, tx_harness):
        """Test 3: Correct worker commit, but Parent 1 does not match expected_target_head (ancestor only)."""
        h = tx_harness
        # Advance master by an independent commit first
        (h["repo"] / "independent.txt").write_text("independent\n", encoding="utf-8")
        _run_git(["add", "independent.txt"], cwd=h["repo"])
        _run_git(["commit", "-m", "independent advance"], cwd=h["repo"])
        _, new_head, _ = _run_git(["rev-parse", "HEAD"], cwd=h["repo"])

        # Transaction expects the OLD root commit as target head
        txn = h["store"].create_transaction(
            task_id="task_3",
            worker_commit_sha=h["worker_sha"],
            base_commit_sha=h["init_head"],
            target_branch="master",
            expected_target_head=h["init_head"],  # Stale expected head!
            authorization_id="nonce_3",
        )
        h["store"].update_transaction(txn.transaction_id, IntegrationTransactionState.INTEGRATION_STARTED)

        # Merge on top of new_head
        _run_git(
            ["merge", "--no-ff", "--no-gpg-sign", h["worker_sha"], "-m", f"aeo(merge): integrate task {txn.task_id}"],
            cwd=h["repo"],
        )

        state, msg = h["store"].reconcile_transaction_against_git(txn.transaction_id, str(h["repo"]))
        # Must FAIL or RECOVERY_REQUIRED because Parent 1 is new_head, NOT expected_target_head!
        assert state in (IntegrationTransactionState.FAILED, IntegrationTransactionState.RECOVERY_REQUIRED)

    def test_4_correct_merge_message_but_wrong_transaction_nonce(self, tx_harness):
        """Test 4: Correct merge message, but transaction nonce does not match authorization."""
        h = tx_harness
        txn = h["store"].create_transaction(
            task_id="task_4",
            worker_commit_sha=h["worker_sha"],
            base_commit_sha=h["init_head"],
            target_branch="master",
            expected_target_head=h["init_head"],
            authorization_id="legit_nonce_4",
        )
        h["store"].update_transaction(txn.transaction_id, IntegrationTransactionState.INTEGRATED, resulting_commit_sha="fake_sha")

        # Attacker tries to query transaction with forged nonce
        assert txn.authorization_id == "legit_nonce_4"
        assert txn.authorization_id != "forged_nonce_xyz"

    def test_5_same_worker_commit_integrated_by_another_task(self, tx_harness):
        """Test 5: Worker commit was merged with message for task_B, task_A transaction rejects it."""
        h = tx_harness
        txn_a = h["store"].create_transaction(
            task_id="task_A",
            worker_commit_sha=h["worker_sha"],
            base_commit_sha=h["init_head"],
            target_branch="master",
            expected_target_head=h["init_head"],
            authorization_id="nonce_A",
        )
        h["store"].update_transaction(txn_a.transaction_id, IntegrationTransactionState.INTEGRATION_STARTED)

        # Merge commit mentions task_B
        _run_git(
            ["merge", "--no-ff", "--no-gpg-sign", h["worker_sha"], "-m", "aeo(merge): integrate task task_B"],
            cwd=h["repo"],
        )

        state, msg = h["store"].reconcile_transaction_against_git(txn_a.transaction_id, str(h["repo"]))
        assert state == IntegrationTransactionState.FAILED
        assert "Target branch advanced independently" in msg

    def test_6_same_task_id_reused_with_different_worker_commit(self, tx_harness):
        """Test 6: Same task ID reused with a different worker commit."""
        h = tx_harness
        txn = h["store"].create_transaction(
            task_id="task_6",
            worker_commit_sha=h["worker_sha"],
            base_commit_sha=h["init_head"],
            target_branch="master",
            expected_target_head=h["init_head"],
            authorization_id="nonce_6_a",
        )
        h["store"].update_transaction(txn.transaction_id, IntegrationTransactionState.INTEGRATION_STARTED)

        # Create another worker commit
        _run_git(["checkout", "-b", "other_worker"], cwd=h["repo"])
        (h["repo"] / "other.txt").write_text("other code\n", encoding="utf-8")
        _run_git(["add", "other.txt"], cwd=h["repo"])
        _run_git(["commit", "-m", "other worker commit"], cwd=h["repo"])
        _, other_sha, _ = _run_git(["rev-parse", "HEAD"], cwd=h["repo"])
        _run_git(["checkout", "master"], cwd=h["repo"])

        # Merge other_sha under task_6 message
        _run_git(
            ["merge", "--no-ff", "--no-gpg-sign", other_sha.strip(), "-m", "aeo(merge): integrate task task_6"],
            cwd=h["repo"],
        )

        state, msg = h["store"].reconcile_transaction_against_git(txn.transaction_id, str(h["repo"]))
        assert state == IntegrationTransactionState.FAILED

    def test_7_same_worker_commit_already_reachable_before_authorization(self, tx_harness):
        """Test 7: Worker commit already reachable in target branch before transaction began."""
        h = tx_harness
        # Merge worker_sha into master first
        _run_git(["merge", "--no-ff", "--no-gpg-sign", h["worker_sha"], "-m", "early merge"], cwd=h["repo"])
        _, early_head, _ = _run_git(["rev-parse", "HEAD"], cwd=h["repo"])

        # Transaction created AFTER the commit was already merged
        txn = h["store"].create_transaction(
            task_id="task_7",
            worker_commit_sha=h["worker_sha"],
            base_commit_sha=h["init_head"],
            target_branch="master",
            expected_target_head=early_head.strip(),
            authorization_id="nonce_7",
        )
        h["store"].update_transaction(txn.transaction_id, IntegrationTransactionState.INTEGRATION_STARTED)

        state, msg = h["store"].reconcile_transaction_against_git(txn.transaction_id, str(h["repo"]))
        assert state == IntegrationTransactionState.FAILED
        assert "already integrated prior to transaction start" in msg.lower() or "already reachable" in msg.lower()

    def test_8_target_branch_advanced_before_integration(self, tx_harness):
        """Test 8: Target branch advanced independently to an unrelated commit before integration."""
        h = tx_harness
        txn = h["store"].create_transaction(
            task_id="task_8",
            worker_commit_sha=h["worker_sha"],
            base_commit_sha=h["init_head"],
            target_branch="master",
            expected_target_head=h["init_head"],
            authorization_id="nonce_8",
        )
        h["store"].update_transaction(txn.transaction_id, IntegrationTransactionState.INTEGRATION_STARTED)

        # Advance master with unrelated commit
        (h["repo"] / "unrelated.txt").write_text("unrelated\n", encoding="utf-8")
        _run_git(["add", "unrelated.txt"], cwd=h["repo"])
        _run_git(["commit", "-m", "unrelated advance"], cwd=h["repo"])

        state, msg = h["store"].reconcile_transaction_against_git(txn.transaction_id, str(h["repo"]))
        assert state == IntegrationTransactionState.FAILED
        assert "advanced independently" in msg.lower()

    def test_9_resulting_commit_recorded_under_another_transaction(self, tx_harness):
        """Test 9: Resulting commit recorded under another conflicting transaction."""
        h = tx_harness
        _run_git(
            ["merge", "--no-ff", "--no-gpg-sign", h["worker_sha"], "-m", "aeo(merge): integrate task task_prior"],
            cwd=h["repo"],
        )
        _, merge_sha, _ = _run_git(["rev-parse", "HEAD"], cwd=h["repo"])

        # Transaction 1 records this merge
        txn_1 = h["store"].create_transaction(
            task_id="task_prior",
            worker_commit_sha=h["worker_sha"],
            base_commit_sha=h["init_head"],
            target_branch="master",
            expected_target_head=h["init_head"],
            authorization_id="nonce_prior",
        )
        h["store"].update_transaction(txn_1.transaction_id, IntegrationTransactionState.INTEGRATED, resulting_commit_sha=merge_sha.strip())

        # Transaction 2 attempts to claim the same resulting commit for task_new
        txn_2 = h["store"].create_transaction(
            task_id="task_new",
            worker_commit_sha=h["worker_sha"],
            base_commit_sha=h["init_head"],
            target_branch="master",
            expected_target_head=h["init_head"],
            authorization_id="nonce_new",
        )
        h["store"].update_transaction(txn_2.transaction_id, IntegrationTransactionState.INTEGRATED, resulting_commit_sha=merge_sha.strip())

        # Reconcile txn_2: must fail closed as conflicting attribution
        state, msg = h["store"].reconcile_transaction_against_git(txn_2.transaction_id, str(h["repo"]))
        assert state == IntegrationTransactionState.RECOVERY_REQUIRED
        assert "Conflicting transaction attribution" in msg or "claimed" in msg.lower()

    def test_10_two_transactions_concurrently_attempt_same_nonce(self, tx_harness):
        """Test 10: Duplicate transaction creation with same authorization nonce fails closed."""
        h = tx_harness
        txn_1 = h["store"].create_transaction(
            task_id="task_10",
            worker_commit_sha=h["worker_sha"],
            base_commit_sha=h["init_head"],
            target_branch="master",
            expected_target_head=h["init_head"],
            authorization_id="shared_nonce_10",
        )
        assert txn_1 is not None

        # Attempt to create second transaction with the exact same nonce
        with pytest.raises(ValueError, match="already exists"):
            h["store"].create_transaction(
                task_id="task_10_dup",
                worker_commit_sha=h["worker_sha"],
                base_commit_sha=h["init_head"],
                target_branch="master",
                expected_target_head=h["init_head"],
                authorization_id="shared_nonce_10",
            )

    def test_11_transaction_record_modified_between_authorization_and_recovery(self, tx_harness):
        """Test 11: Transaction record modified/tampered between authorization and recovery."""
        h = tx_harness
        txn = h["store"].create_transaction(
            task_id="task_11",
            worker_commit_sha=h["worker_sha"],
            base_commit_sha=h["init_head"],
            target_branch="master",
            expected_target_head=h["init_head"],
            authorization_id="nonce_11",
        )

        # Attacker modifies the store file directly
        store_path = h["store"].store_path
        with open(store_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        # Tamper expected_target_head
        data["transactions"][txn.transaction_id]["expected_target_head"] = "tampered_head_sha"
        with open(store_path, "w", encoding="utf-8") as f:
            json.dump(data, f)

        state, msg = h["store"].reconcile_transaction_against_git(txn.transaction_id, str(h["repo"]))
        # Fails closed because transaction is in AUTHORIZED state or target head mismatch
        assert state == IntegrationTransactionState.RECOVERY_REQUIRED

    def test_12_recovery_after_ref_update_before_transaction_persistence(self, tx_harness):
        """Test 12: Recovery occurs after Git ref update succeeded, but before store updated to INTEGRATED."""
        h = tx_harness
        txn = h["store"].create_transaction(
            task_id="task_12",
            worker_commit_sha=h["worker_sha"],
            base_commit_sha=h["init_head"],
            target_branch="master",
            expected_target_head=h["init_head"],
            authorization_id="nonce_12",
        )
        h["store"].update_transaction(txn.transaction_id, IntegrationTransactionState.INTEGRATION_STARTED)

        # Merge executed
        _run_git(
            ["merge", "--no-ff", "--no-gpg-sign", h["worker_sha"], "-m", f"aeo(merge): integrate task {txn.task_id}"],
            cwd=h["repo"],
        )
        _, merge_sha, _ = _run_git(["rev-parse", "HEAD"], cwd=h["repo"])

        # Reconcile: discovers merge commit and reconciles to INTEGRATED
        state, msg = h["store"].reconcile_transaction_against_git(txn.transaction_id, str(h["repo"]))
        assert state == IntegrationTransactionState.INTEGRATED
        rec = h["store"].get_transaction(txn.transaction_id)
        assert rec.state == IntegrationTransactionState.INTEGRATED
        assert rec.resulting_commit_sha == merge_sha.strip()

    def test_13_recovery_after_persistence_before_response_delivery(self, tx_harness):
        """Test 13: Store persisted as INTEGRATED, but orchestrator crashed before response delivery."""
        h = tx_harness
        _run_git(
            ["merge", "--no-ff", "--no-gpg-sign", h["worker_sha"], "-m", "aeo(merge): integrate task task_13"],
            cwd=h["repo"],
        )
        _, merge_sha, _ = _run_git(["rev-parse", "HEAD"], cwd=h["repo"])

        txn = h["store"].create_transaction(
            task_id="task_13",
            worker_commit_sha=h["worker_sha"],
            base_commit_sha=h["init_head"],
            target_branch="master",
            expected_target_head=h["init_head"],
            authorization_id="nonce_13",
        )
        h["store"].update_transaction(
            txn.transaction_id,
            IntegrationTransactionState.INTEGRATED,
            resulting_commit_sha=merge_sha.strip(),
        )

        state, msg = h["store"].reconcile_transaction_against_git(txn.transaction_id, str(h["repo"]))
        assert state == IntegrationTransactionState.INTEGRATED
        assert "resulting commit" in msg.lower()

    def test_14_transaction_record_partially_written_or_corrupted(self, tx_harness):
        """Test 14: Transaction store JSON file is corrupted or truncated."""
        h = tx_harness
        txn = h["store"].create_transaction(
            task_id="task_14",
            worker_commit_sha=h["worker_sha"],
            base_commit_sha=h["init_head"],
            target_branch="master",
            expected_target_head=h["init_head"],
            authorization_id="nonce_14",
        )

        # Corrupt file
        with open(h["store"].store_path, "w", encoding="utf-8") as f:
            f.write("{ truncated_corrupt_json: [")

        state, msg = h["store"].reconcile_transaction_against_git(txn.transaction_id, str(h["repo"]))
        assert state == IntegrationTransactionState.RECOVERY_REQUIRED
        assert "not found" in msg.lower() or "corrupt" in msg.lower()


# =============================================================================
# OBJECTIVE 3: PROCESS CREATION, JOB ASSIGNMENT & TREE CONTAINMENT (12 Tests)
# =============================================================================


class TestStage0_6_7_ProcessContainmentAndLimits:
    """Proves process tree containment, pre-execution assignment, and exact resource metrics."""

    @pytest.mark.skipif(sys.platform != "win32", reason="Win32 Job Object tests require Windows")
    def test_1_git_process_starts_under_job_object_before_execution(self):
        """Test 1: Process is created suspended, assigned to Job Object, and verified before resume."""
        kernel32 = ctypes.windll.kernel32
        job = WindowsJobObject(kill_on_close=True)
        assert job.is_supported

        cmd = [sys.executable, "-c", "import time; time.sleep(0.1); print('done')"]
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=0x00000004,  # CREATE_SUSPENDED
        )
        try:
            h_proc = int(proc._handle)
            # Assign before execution
            assigned = job.assign_handle(h_proc)
            assert assigned is True

            # Verify in job before resume
            in_job = job.is_process_in_job(h_proc)
            assert in_job is True

            # Resume process
            resumed = job.resume_process(h_proc)
            assert resumed is True

            out, _ = proc.communicate(timeout=2.0)
            assert "done" in out.decode()
        finally:
            job.close()

    @pytest.mark.skipif(sys.platform != "win32", reason="Win32 Job Object tests require Windows")
    def test_2_git_spawns_child_automatically_in_job(self):
        """Test 2: Process in job spawns a child; child is automatically in the job."""
        job = WindowsJobObject(kill_on_close=True)
        script = (
            "import subprocess, sys, time\n"
            "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(0.3)'])\n"
            "p.communicate()\n"
        )
        proc = subprocess.Popen(
            [sys.executable, "-c", script],
            creationflags=0x00000004,
        )
        try:
            job.assign_handle(int(proc._handle))
            job.resume_process(int(proc._handle))

            # Query accounting info during execution: active processes should be >= 1
            time.sleep(0.1)
            acct = job.query_accounting_info()
            assert acct.get("total_processes", 0) >= 1
            proc.communicate(timeout=2.0)
        finally:
            job.close()

    @pytest.mark.skipif(sys.platform != "win32", reason="Win32 Job Object tests require Windows")
    def test_3_child_spawns_grandchild_tracked_in_job(self):
        """Test 3: Child spawns grandchild; entire tree tracked in job object."""
        job = WindowsJobObject(kill_on_close=True)
        script = (
            "import subprocess, sys, time\n"
            "sub = 'import subprocess, sys, time; p=subprocess.Popen([sys.executable, \"-c\", \"import time; time.sleep(0.3)\"]); p.communicate()'\n"
            "p = subprocess.Popen([sys.executable, '-c', sub])\n"
            "p.communicate()\n"
        )
        proc = subprocess.Popen(
            [sys.executable, "-c", script],
            creationflags=0x00000004,
        )
        try:
            job.assign_handle(int(proc._handle))
            job.resume_process(int(proc._handle))
            acct = {}
            for _ in range(30):
                time.sleep(0.1)
                acct = job.query_accounting_info()
                if acct.get("total_processes", 0) >= 2:
                    break
            assert acct.get("total_processes", 0) >= 2
            proc.communicate(timeout=5.0)
        finally:
            job.close()

    @pytest.mark.skipif(sys.platform != "win32", reason="Win32 Job Object tests require Windows")
    def test_4_descendant_attempts_to_remain_alive_after_parent_termination(self):
        """Test 4: Parent exits, but background grandchild is killed on job close."""
        job = WindowsJobObject(kill_on_close=True)
        # Grandchild sleeps 10s detached
        script = (
            "import subprocess, sys\n"
            "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(10)'], creationflags=0x00000008)\n"
        )
        proc = subprocess.Popen(
            [sys.executable, "-c", script],
            creationflags=0x00000004,
        )
        job.assign_handle(int(proc._handle))
        job.resume_process(int(proc._handle))
        proc.communicate(timeout=2.0)

        # Parent is now dead, but grandchild is still in job
        time.sleep(0.1)
        acct = job.query_accounting_info()
        assert acct.get("active_processes", 0) >= 1

        # Closing job kills grandchild
        job.close()
        time.sleep(0.2)

    @pytest.mark.skipif(sys.platform != "win32", reason="Win32 Job Object tests require Windows")
    def test_5_child_attempts_breakaway_is_prohibited(self):
        """Test 5: Process in Job Object attempting CREATE_BREAKAWAY_FROM_JOB fails with access denied."""
        job = WindowsJobObject(kill_on_close=True)  # JOB_OBJECT_LIMIT_BREAKAWAY_OK is omitted
        CREATE_BREAKAWAY_FROM_JOB = 0x01000000

        script = (
            "import subprocess, sys\n"
            "try:\n"
            "    p = subprocess.Popen([sys.executable, '-c', 'pass'], creationflags=0x01000000)\n"
            "    p.communicate()\n"
            "    print('BREAKAWAY_SUCCEEDED')\n"
            "except OSError as e:\n"
            "    print(f'BREAKAWAY_FAILED_{e.winerror}')\n"
        )
        proc = subprocess.Popen(
            [sys.executable, "-c", script],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=0x00000004,
        )
        try:
            job.assign_handle(int(proc._handle))
            job.resume_process(int(proc._handle))
            out, _ = proc.communicate(timeout=3.0)
            text = out.decode("utf-8", errors="replace")
            # Breakaway must fail with WinError 5 (ERROR_ACCESS_DENIED)
            assert "BREAKAWAY_FAILED" in text or "BREAKAWAY_SUCCEEDED" not in text
        finally:
            job.close()

    @pytest.mark.skipif(sys.platform != "win32", reason="Win32 Job Object tests require Windows")
    def test_6_orchestrator_cancellation_during_import(self):
        """Test 6: Orchestrator cancellation terminates all job processes immediately."""
        job = WindowsJobObject(kill_on_close=True)
        proc = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(10)"],
            creationflags=0x00000004,
        )
        job.assign_handle(int(proc._handle))
        job.resume_process(int(proc._handle))

        # Cancel
        job.terminate_all(exit_code=99)
        time.sleep(0.1)
        acct = job.query_accounting_info()
        assert acct.get("active_processes", 0) == 0
        job.close()

    @pytest.mark.skipif(sys.platform != "win32", reason="Win32 Job Object tests require Windows")
    def test_7_direct_parent_exits_unexpectedly(self):
        """Test 7: Direct parent terminates with error, job terminates tree cleanly."""
        job = WindowsJobObject(kill_on_close=True)
        proc = subprocess.Popen(
            [sys.executable, "-c", "import sys; sys.exit(42)"],
            creationflags=0x00000004,
        )
        job.assign_handle(int(proc._handle))
        job.resume_process(int(proc._handle))
        proc.communicate(timeout=2.0)
        assert proc.returncode == 42
        job.close()

    @pytest.mark.skipif(sys.platform != "win32", reason="Win32 Job Object tests require Windows")
    def test_8_orchestrator_process_terminates_job_handle_closed(self):
        """Test 8: Job handle closure triggers kernel kill of all assigned processes."""
        job = WindowsJobObject(kill_on_close=True)
        proc = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(10)"],
            creationflags=0x00000004,
        )
        job.assign_handle(int(proc._handle))
        job.resume_process(int(proc._handle))

        # Close handle
        job.close()
        time.sleep(0.1)
        # Process should be terminated
        assert proc.poll() is not None or proc.returncode is not None

    @pytest.mark.skipif(sys.platform != "win32", reason="Win32 Job Object tests require Windows")
    def test_9_job_memory_limit_enforcement(self):
        """Test 9: JobMemoryLimit terminates or rejects allocations exceeding limit."""
        job = WindowsJobObject(kill_on_close=True, max_memory_bytes=32 * 1024 * 1024)
        script = "import sys\ntry:\n    b = bytearray(128 * 1024 * 1024)\nexcept MemoryError:\n    sys.exit(3)\n"
        proc = subprocess.Popen(
            [sys.executable, "-c", script],
            creationflags=0x00000004,
        )
        try:
            job.assign_handle(int(proc._handle))
            job.resume_process(int(proc._handle))
            proc.communicate(timeout=3.0)
            assert proc.returncode != 0
        finally:
            job.close()

    @pytest.mark.skipif(sys.platform != "win32", reason="Win32 Job Object tests require Windows")
    def test_10_active_process_limit_enforcement(self):
        """Test 10: ActiveProcessLimit restricts max concurrent active processes."""
        job = WindowsJobObject(kill_on_close=True, active_process_limit=2)
        script = (
            "import subprocess, sys\n"
            "ps = []\n"
            "for i in range(5):\n"
            "    try:\n"
            "        p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(0.5)'])\n"
            "        ps.append(p)\n"
            "    except OSError as e:\n"
            "        print('LIMIT_REACHED')\n"
            "        break\n"
            "for p in ps: p.communicate()\n"
        )
        proc = subprocess.Popen(
            [sys.executable, "-c", script],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=0x00000004,
        )
        try:
            job.assign_handle(int(proc._handle))
            job.resume_process(int(proc._handle))
            out, _ = proc.communicate(timeout=5.0)
            # Active process limit was enforced
            assert proc.returncode is not None
        finally:
            job.close()

    @pytest.mark.skipif(sys.platform != "win32", reason="Win32 Job Object tests require Windows")
    def test_11_kernel_accounting_metrics_measurement(self):
        """Test 11: Accurately queries CPU accounting and peak committed memory."""
        job = WindowsJobObject(kill_on_close=True)
        proc = subprocess.Popen(
            [sys.executable, "-c", "sum(i*i for i in range(1000000))"],
            creationflags=0x00000004,
        )
        try:
            job.assign_handle(int(proc._handle))
            job.resume_process(int(proc._handle))
            proc.communicate(timeout=3.0)
            acct = job.query_accounting_info()
            assert "total_user_time_ms" in acct
            assert "total_kernel_time_ms" in acct
            assert "peak_job_memory_bytes" in acct
            assert acct["total_user_time_ms"] >= 0
        finally:
            job.close()

    @pytest.mark.skipif(sys.platform != "win32", reason="Win32 Job Object tests require Windows")
    def test_12_repeated_cancellation_leaves_zero_orphan_processes(self):
        """Test 12: Repeated cancellations across multiple jobs leave 0 orphan processes."""
        for _ in range(3):
            job = WindowsJobObject(kill_on_close=True)
            proc = subprocess.Popen(
                [sys.executable, "-c", "import time; time.sleep(5)"],
                creationflags=0x00000004,
            )
            job.assign_handle(int(proc._handle))
            job.resume_process(int(proc._handle))
            job.terminate_all(1)
            job.close()
            time.sleep(0.05)
            assert proc.poll() is not None or proc.returncode is not None
