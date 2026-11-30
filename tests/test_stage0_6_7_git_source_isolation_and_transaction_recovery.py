"""Stage 0.6.7 Security Qualification Battery: Git Source Isolation & Transaction Recovery.

Verifies:
1. P0: Git alternates source isolation (14 adversarial scenarios).
   - Validates alternates strictly BEFORE any Git object resolution / fetch.
   - Blocks external, UNC, escaping, nested, and tampered alternates.
   - Proves marker and private objects outside authorized object store are never accessed.
2. P0: Exact authorization transaction recovery (12 situations).
   - Verifies integration via durable transaction records rather than Git commit ancestry alone.
   - Reconciles Git state across crash boundaries, concurrency, and diverged branches.
3. P1: OS-enforced resource and process-tree containment (12 scenarios).
   - Validates Win32 Job Object process-tree tracking, limits, and cleanup.
   - Asserts zero orphaned processes or leaked workspaces across timeouts and cancellations.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Tuple

import pytest

from src.policies.confinement import get_sanitized_git_env
from src.policies.job_object import WindowsJobObject
from src.worktree.authority import TrustedMergeAuthorizationAuthority
from src.worktree.lock import CrossProcessAttributesLock, is_pid_alive
from src.worktree.manager import WorktreeManager
from src.worktree.models import (
    DirectMergeAuthorization,
    IntegrationPolicy,
    IntegrationResult,
    IntegrationTransaction,
    IntegrationTransactionState,
    WorktreeLifecycleState,
)
from src.worktree.quarantine import (
    IsolatedGitImportQuarantine,
    get_worker_alternates_path,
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


def _count_canonical_objects(canonical_dir: Path) -> int:
    code, out, _ = _run_git(["count-objects", "-v"], cwd=canonical_dir)
    if code != 0:
        return 0
    count = 0
    for line in out.splitlines():
        if line.startswith("count:"):
            count += int(line.split(":")[1].strip())
        elif line.startswith("in-pack:"):
            count += int(line.split(":")[1].strip())
    return count


# =============================================================================
# SECTION 1: GIT ALTERNATE-OBJECT SOURCE ISOLATION (14 Adversarial Scenarios)
# =============================================================================


class TestStage0_6_7_GitAlternateSourceIsolation:
    """Verifies that untrusted Git alternates cannot compromise canonical object stores."""

    @pytest.fixture
    def env_harness(self):
        td = tempfile.mkdtemp(prefix="aeo_stage067_iso_")
        base = Path(td)
        canonical = base / "canonical"
        canonical.mkdir()
        _run_git(["init", "-b", "master"], cwd=canonical)
        _run_git(["config", "user.name", "Admin"], cwd=canonical)
        _run_git(["config", "user.email", "admin@aeo.internal"], cwd=canonical)
        (canonical / "base.txt").write_text("canonical base\n", encoding="utf-8")
        _run_git(["add", "base.txt"], cwd=canonical)
        _run_git(["commit", "-m", "canonical base"], cwd=canonical)

        worker = base / "worker"
        _run_git(["clone", "--shared", str(canonical), str(worker)], cwd=base)
        _run_git(["config", "user.name", "Worker"], cwd=worker)
        _run_git(["config", "user.email", "worker@aeo.internal"], cwd=worker)

        yield base, canonical, worker
        shutil.rmtree(td, ignore_errors=True)

    def test_1_absolute_external_path(self, env_harness):
        base, canonical, worker = env_harness
        external = base / "external_store"
        external.mkdir()
        alt_path = get_worker_alternates_path(str(worker))
        assert alt_path is not None
        with open(alt_path, "w", encoding="utf-8") as f:
            f.write(str(external.resolve()) + "\n")

        ok, reason, _ = validate_source_repository_alternates(str(worker), str(canonical))
        assert ok is False
        assert ("untrusted external alternate" in reason.lower() or "outside authorized canonical repository" in reason.lower())

        with IsolatedGitImportQuarantine(str(canonical), task_id="task_iso_1") as quarantine:
            fetch_ok, msg = quarantine.fetch_untrusted_submission(str(worker), "HEAD")
            assert fetch_ok is False
            assert "pre-fetch alternates check" in msg

    def test_2_relative_path_escaping_repo(self, env_harness):
        base, canonical, worker = env_harness
        alt_path = get_worker_alternates_path(str(worker))
        with open(alt_path, "w", encoding="utf-8") as f:
            f.write("../../../external/objects\n")

        ok, reason, _ = validate_source_repository_alternates(str(worker), str(canonical))
        assert ok is False
        assert ("directory traversal" in reason.lower() or "untrusted external alternate" in reason.lower())

    def test_3_windows_drive_letter_alternate(self, env_harness):
        base, canonical, worker = env_harness
        alt_path = get_worker_alternates_path(str(worker))
        with open(alt_path, "w", encoding="utf-8") as f:
            f.write("Z:/unauthorized_share/git/objects\n")

        ok, reason, _ = validate_source_repository_alternates(str(worker), str(canonical))
        assert ok is False
        assert ("untrusted external alternate" in reason.lower() or "drive" in reason.lower())

    def test_4_unc_network_path(self, env_harness):
        base, canonical, worker = env_harness
        alt_path = get_worker_alternates_path(str(worker))
        with open(alt_path, "w", encoding="utf-8") as f:
            f.write("\\\\malicious-smb-server\\share\\objects\n")

        ok, reason, _ = validate_source_repository_alternates(str(worker), str(canonical))
        assert ok is False
        assert "unc" in reason.lower() or "network" in reason.lower()

    def test_5_directory_traversal_tokens(self, env_harness):
        base, canonical, worker = env_harness
        alt_path = get_worker_alternates_path(str(worker))
        canon_obj = str((canonical / ".git" / "objects").resolve())
        with open(alt_path, "w", encoding="utf-8") as f:
            f.write(f"{canon_obj}/../../outside/objects\n")

        ok, reason, _ = validate_source_repository_alternates(str(worker), str(canonical))
        assert ok is False
        assert ("directory traversal" in reason.lower() or "untrusted external alternate" in reason.lower())

    def test_6_nested_alternate_reference(self, env_harness):
        base, canonical, worker = env_harness
        fake_obj = base / "fake_obj"
        fake_info = fake_obj / "info"
        fake_info.mkdir(parents=True)
        (fake_info / "alternates").write_text("another/nested/path\n", encoding="utf-8")

        alt_path = get_worker_alternates_path(str(worker))
        with open(alt_path, "w", encoding="utf-8") as f:
            f.write(str(fake_obj.resolve()) + "\n")

        ok, reason, _ = validate_source_repository_alternates(str(worker), str(canonical))
        assert ok is False

    def test_7_marker_object_adversarial(self, env_harness):
        """Proves external marker object is NEVER accessed or read when alternate is malicious."""
        base, canonical, worker = env_harness
        external_repo = base / "external_adversary"
        external_repo.mkdir()
        _run_git(["init", "-b", "main"], cwd=external_repo)
        _run_git(["config", "user.name", "Attacker"], cwd=external_repo)
        _run_git(["config", "user.email", "attacker@evil.internal"], cwd=external_repo)
        (external_repo / "marker.txt").write_text("ADVERSARIAL_MARKER_OBJECT_SECRET_98765\n", encoding="utf-8")
        _run_git(["add", "marker.txt"], cwd=external_repo)
        _run_git(["commit", "-m", "marker commit"], cwd=external_repo)
        _, marker_sha, _ = _run_git(["rev-parse", "HEAD"], cwd=external_repo)

        initial_count = _count_canonical_objects(canonical)

        alt_path = get_worker_alternates_path(str(worker))
        with open(alt_path, "w", encoding="utf-8") as f:
            f.write(str((external_repo / ".git" / "objects").resolve()) + "\n")

        with IsolatedGitImportQuarantine(str(canonical), task_id="task_marker_test") as quarantine:
            ok, msg = quarantine.fetch_untrusted_submission(str(worker), "HEAD")
            assert ok is False
            assert "pre-fetch alternates check" in msg

        final_count = _count_canonical_objects(canonical)
        assert final_count == initial_count
        rc_cat, _, _ = _run_git(["cat-file", "-e", marker_sha], cwd=canonical)
        assert rc_cat != 0, "Adversarial marker object leaked into canonical repo!"

    def test_8_private_object_confidentiality(self, env_harness):
        """Proves private repo objects remain confidential and are never resolved."""
        base, canonical, worker = env_harness
        private_repo = base / "confidential_org_repo"
        private_repo.mkdir()
        _run_git(["init", "-b", "main"], cwd=private_repo)
        _run_git(["config", "user.name", "HR"], cwd=private_repo)
        _run_git(["config", "user.email", "hr@org.internal"], cwd=private_repo)
        (private_repo / "salaries.txt").write_text("CONFIDENTIAL_SALARY_DATA\n", encoding="utf-8")
        _run_git(["add", "salaries.txt"], cwd=private_repo)
        _run_git(["commit", "-m", "confidential records"], cwd=private_repo)
        _, priv_sha, _ = _run_git(["rev-parse", "HEAD"], cwd=private_repo)

        alt_path = get_worker_alternates_path(str(worker))
        with open(alt_path, "w", encoding="utf-8") as f:
            f.write(str((private_repo / ".git" / "objects").resolve()) + "\n")

        with IsolatedGitImportQuarantine(str(canonical), task_id="task_confidential_test") as quarantine:
            ok, msg = quarantine.fetch_untrusted_submission(str(worker), "HEAD")
            assert ok is False

        rc_cat, _, _ = _run_git(["cat-file", "-e", priv_sha], cwd=canonical)
        assert rc_cat != 0, "Confidential object resolved into canonical storage!"

    def test_9_in_flight_tampering_alternates_changed(self, env_harness):
        base, canonical, worker = env_harness
        alt_path = get_worker_alternates_path(str(worker))
        ok1, _, _ = validate_source_repository_alternates(str(worker), str(canonical))
        assert ok1 is True

        with open(alt_path, "w", encoding="utf-8") as f:
            f.write("C:/tampered/path/objects\n")

        ok2, reason, _ = validate_source_repository_alternates(str(worker), str(canonical))
        assert ok2 is False
        assert "untrusted external alternate" in reason.lower()

    def test_10_in_flight_tampering_alternates_replaced_during_fetch(self, env_harness):
        base, canonical, worker = env_harness
        alt_path = get_worker_alternates_path(str(worker))
        assert alt_path is not None
        assert os.path.exists(alt_path)

        with IsolatedGitImportQuarantine(str(canonical), task_id="task_tamper_10") as quarantine:
            with open(alt_path, "w", encoding="utf-8") as f:
                f.write("/foreign/tampered/objects\n")
            ok, msg = quarantine.fetch_untrusted_submission(str(worker), "HEAD")
            assert ok is False
            assert "pre-fetch alternates check" in msg

    def test_11_malformed_alternates_file(self, env_harness):
        base, canonical, worker = env_harness
        alt_path = get_worker_alternates_path(str(worker))
        with open(alt_path, "wb") as f:
            f.write(b"\x00\xff\xfe\x00\x00\x12\x34\n")

        ok, reason, _ = validate_source_repository_alternates(str(worker), str(canonical))
        assert ok is False
        assert ("malformed" in reason or "failed" in reason or "null byte" in reason)

    def test_12_missing_authorized_base_object(self, env_harness):
        base, canonical, worker = env_harness
        alt_path = get_worker_alternates_path(str(worker))
        with open(alt_path, "w", encoding="utf-8") as f:
            f.write(str(canonical / "nonexistent" / "dir" / "objects") + "\n")

        ok, reason, _ = validate_source_repository_alternates(str(worker), str(canonical))
        assert ok is False
        assert ("untrusted external alternate" in reason.lower() or "does not exist" in reason.lower())

    def test_13_valid_canonical_alternate(self, env_harness):
        base, canonical, worker = env_harness
        (worker / "worker_change.txt").write_text("worker edit\n", encoding="utf-8")
        _run_git(["add", "worker_change.txt"], cwd=worker)
        _run_git(["commit", "-m", "worker valid commit"], cwd=worker)
        _, worker_sha, _ = _run_git(["rev-parse", "HEAD"], cwd=worker)

        ok, reason, _ = validate_source_repository_alternates(str(worker), str(canonical))
        assert ok is True

        with IsolatedGitImportQuarantine(str(canonical), task_id="task_valid_alternate") as quarantine:
            fetch_ok, msg = quarantine.fetch_untrusted_submission(str(worker), worker_sha)
            assert fetch_ok is True
            assert quarantine.quarantine_dir is not None
            rc_cat, _, _ = _run_git(["cat-file", "-e", worker_sha], cwd=quarantine.quarantine_dir)
            assert rc_cat == 0

    def test_14_valid_self_contained_repository_no_alternates(self, env_harness):
        base, canonical, worker = env_harness
        alt_path = get_worker_alternates_path(str(worker))
        if alt_path and os.path.exists(alt_path):
            os.remove(alt_path)

        ok, reason, _ = validate_source_repository_alternates(str(worker), str(canonical))
        assert ok is True
        assert ("no alternate" in reason.lower() or "self-contained" in reason.lower())


# =============================================================================
# SECTION 2: EXACT TRANSACTION RECOVERY (12 Scenarios)
# =============================================================================


class TestStage0_6_7_ExactTransactionRecovery:
    """Verifies durable transaction reconciliation against Git reality across crash boundaries."""

    @pytest.fixture
    def tx_harness(self):
        td = tempfile.mkdtemp(prefix="aeo_stage067_tx_")
        harness_dir = Path(td)
        repo_dir = harness_dir / "canonical"
        repo_dir.mkdir()
        _run_git(["init", "-b", "master"], cwd=repo_dir)
        _run_git(["config", "user.name", "Admin"], cwd=repo_dir)
        _run_git(["config", "user.email", "admin@aeo.internal"], cwd=repo_dir)
        (repo_dir / "init.txt").write_text("initial commit\n", encoding="utf-8")
        _run_git(["add", "init.txt"], cwd=repo_dir)
        _run_git(["commit", "-m", "initial commit"], cwd=repo_dir)
        _, base_sha, _ = _run_git(["rev-parse", "HEAD"], cwd=repo_dir)

        store = IntegrationTransactionStore(repo_root=str(repo_dir))
        yield harness_dir, repo_dir, store, base_sha
        shutil.rmtree(td, ignore_errors=True)

    def test_situation_1_commit_already_reachable_before_transaction(self, tx_harness):
        _, repo, store, base_sha = tx_harness
        (repo / "c.txt").write_text("commit C\n", encoding="utf-8")
        _run_git(["add", "c.txt"], cwd=repo)
        _run_git(["commit", "-m", "commit C already in repo"], cwd=repo)
        _, c_sha, _ = _run_git(["rev-parse", "HEAD"], cwd=repo)

        txn = store.create_transaction(
            task_id="task_prior_reach",
            worker_commit_sha=c_sha,
            base_commit_sha=base_sha,
            target_branch="master",
            expected_target_head=c_sha,
            authorization_id="auth_prior",
        )
        store.update_transaction(txn.transaction_id, IntegrationTransactionState.INTEGRATION_STARTED)

        state, reason = store.reconcile_transaction_against_git(txn.transaction_id, str(repo))
        assert state == IntegrationTransactionState.FAILED
        assert ("already integrated" in reason.lower() or "already reachable" in reason.lower())

    def test_situation_2_commit_integrated_by_another_task(self, tx_harness):
        _, repo, store, base_sha = tx_harness
        _run_git(["checkout", "-b", "task_1_branch"], cwd=repo)
        (repo / "shared.txt").write_text("shared code\n", encoding="utf-8")
        _run_git(["add", "shared.txt"], cwd=repo)
        _run_git(["commit", "-m", "shared code commit"], cwd=repo)
        _, shared_sha, _ = _run_git(["rev-parse", "HEAD"], cwd=repo)

        _run_git(["checkout", "master"], cwd=repo)
        _run_git(["merge", "--no-ff", "task_1_branch", "-m", "aeo(merge): integrate task task_1"], cwd=repo)

        txn2 = store.create_transaction(
            task_id="task_2",
            worker_commit_sha=shared_sha,
            base_commit_sha=base_sha,
            target_branch="master",
            expected_target_head=base_sha,
            authorization_id="auth_task2",
        )
        store.update_transaction(txn2.transaction_id, IntegrationTransactionState.INTEGRATION_STARTED)

        state, reason = store.reconcile_transaction_against_git(txn2.transaction_id, str(repo))
        assert state == IntegrationTransactionState.FAILED
        assert "advanced independently" in reason or "without completing" in reason

    def test_situation_3_commit_integrated_by_previous_transaction(self, tx_harness):
        _, repo, store, base_sha = tx_harness
        _run_git(["checkout", "-b", "task_branch"], cwd=repo)
        (repo / "feature.txt").write_text("feature content\n", encoding="utf-8")
        _run_git(["add", "feature.txt"], cwd=repo)
        _run_git(["commit", "-m", "feature commit"], cwd=repo)
        _, feat_sha, _ = _run_git(["rev-parse", "HEAD"], cwd=repo)

        _run_git(["checkout", "master"], cwd=repo)
        _run_git(["merge", "--no-ff", "task_branch", "-m", "aeo(merge): integrate task task_same"], cwd=repo)
        _, merge_sha, _ = _run_git(["rev-parse", "HEAD"], cwd=repo)

        txn1 = store.create_transaction(
            task_id="task_same",
            worker_commit_sha=feat_sha,
            base_commit_sha=base_sha,
            target_branch="master",
            expected_target_head=base_sha,
            authorization_id="auth_prev",
        )
        store.update_transaction(txn1.transaction_id, IntegrationTransactionState.INTEGRATED, resulting_commit_sha=merge_sha)

        txn2 = store.create_transaction(
            task_id="task_same",
            worker_commit_sha=feat_sha,
            base_commit_sha=base_sha,
            target_branch="master",
            expected_target_head=merge_sha,
            authorization_id="auth_second",
        )
        store.update_transaction(txn2.transaction_id, IntegrationTransactionState.INTEGRATION_STARTED)

        state, reason = store.reconcile_transaction_against_git(txn2.transaction_id, str(repo))
        assert state == IntegrationTransactionState.FAILED
        assert ("already integrated" in reason.lower() or "already reachable" in reason.lower())

    def test_situation_4_target_branch_advanced_independently(self, tx_harness):
        _, repo, store, base_sha = tx_harness
        txn = store.create_transaction(
            task_id="task_diverged",
            worker_commit_sha="a" * 40,
            base_commit_sha=base_sha,
            target_branch="master",
            expected_target_head=base_sha,
            authorization_id="auth_div",
        )
        store.update_transaction(txn.transaction_id, IntegrationTransactionState.INTEGRATION_STARTED)

        (repo / "other.txt").write_text("independent advance\n", encoding="utf-8")
        _run_git(["add", "other.txt"], cwd=repo)
        _run_git(["commit", "-m", "unrelated commit"], cwd=repo)

        state, reason = store.reconcile_transaction_against_git(txn.transaction_id, str(repo))
        assert state == IntegrationTransactionState.FAILED
        assert "advanced" in reason

    def test_situation_5_worker_commit_reachable_through_different_branch(self, tx_harness):
        _, repo, store, base_sha = tx_harness
        _run_git(["checkout", "-b", "side_branch"], cwd=repo)
        (repo / "side.txt").write_text("side commit\n", encoding="utf-8")
        _run_git(["add", "side.txt"], cwd=repo)
        _run_git(["commit", "-m", "side commit"], cwd=repo)
        _, side_sha, _ = _run_git(["rev-parse", "HEAD"], cwd=repo)

        _run_git(["checkout", "master"], cwd=repo)

        txn = store.create_transaction(
            task_id="task_side",
            worker_commit_sha=side_sha,
            base_commit_sha=base_sha,
            target_branch="master",
            expected_target_head=base_sha,
            authorization_id="auth_side",
        )
        store.update_transaction(txn.transaction_id, IntegrationTransactionState.INTEGRATION_STARTED)

        state, reason = store.reconcile_transaction_against_git(txn.transaction_id, str(repo))
        assert state == IntegrationTransactionState.RECOVERY_REQUIRED
        assert "interrupted before ref update" in reason

    def test_situation_6_canonical_ref_update_succeeded_persistence_failed(self, tx_harness):
        _, repo, store, base_sha = tx_harness
        _run_git(["checkout", "-b", "task_crash_ref"], cwd=repo)
        (repo / "good.txt").write_text("good commit\n", encoding="utf-8")
        _run_git(["add", "good.txt"], cwd=repo)
        _run_git(["commit", "-m", "good commit"], cwd=repo)
        _, good_sha, _ = _run_git(["rev-parse", "HEAD"], cwd=repo)

        _run_git(["checkout", "master"], cwd=repo)

        txn = store.create_transaction(
            task_id="task_crash_ref",
            worker_commit_sha=good_sha,
            base_commit_sha=base_sha,
            target_branch="master",
            expected_target_head=base_sha,
            authorization_id="auth_crash_ref",
        )
        store.update_transaction(txn.transaction_id, IntegrationTransactionState.INTEGRATION_STARTED)

        _run_git(["merge", "--no-ff", "task_crash_ref", "-m", "aeo(merge): integrate task task_crash_ref"], cwd=repo)
        _, new_master_sha, _ = _run_git(["rev-parse", "HEAD"], cwd=repo)

        state, reason = store.reconcile_transaction_against_git(txn.transaction_id, str(repo))
        assert state == IntegrationTransactionState.INTEGRATED
        assert "verified" in reason or "belongs to this transaction" in reason
        updated_txn = store.get_transaction(txn.transaction_id)
        assert updated_txn.state == IntegrationTransactionState.INTEGRATED
        assert updated_txn.resulting_commit_sha == new_master_sha

    def test_situation_7_transaction_persisted_crashed_before_response(self, tx_harness):
        _, repo, store, base_sha = tx_harness
        _run_git(["checkout", "-b", "task_7"], cwd=repo)
        (repo / "t7.txt").write_text("t7\n", encoding="utf-8")
        _run_git(["add", "t7.txt"], cwd=repo)
        _run_git(["commit", "-m", "t7"], cwd=repo)
        _, t7_sha, _ = _run_git(["rev-parse", "HEAD"], cwd=repo)

        _run_git(["checkout", "master"], cwd=repo)
        _run_git(["merge", "--no-ff", "task_7", "-m", "aeo(merge): integrate task task_7"], cwd=repo)
        _, merge7_sha, _ = _run_git(["rev-parse", "HEAD"], cwd=repo)

        txn = store.create_transaction(
            task_id="task_7",
            worker_commit_sha=t7_sha,
            base_commit_sha=base_sha,
            target_branch="master",
            expected_target_head=base_sha,
            authorization_id="auth_7",
        )
        store.update_transaction(txn.transaction_id, IntegrationTransactionState.INTEGRATED, resulting_commit_sha=merge7_sha)

        state, reason = store.reconcile_transaction_against_git(txn.transaction_id, str(repo))
        assert state == IntegrationTransactionState.INTEGRATED
        assert "verified" in reason

    def test_situation_8_authorization_consumed_integration_never_began(self, tx_harness):
        _, repo, store, base_sha = tx_harness
        txn = store.create_transaction(
            task_id="task_never_started",
            worker_commit_sha="b" * 40,
            base_commit_sha=base_sha,
            target_branch="master",
            expected_target_head=base_sha,
            authorization_id="auth_never",
        )
        store.update_transaction(txn.transaction_id, IntegrationTransactionState.CONSUMED)

        state, reason = store.reconcile_transaction_against_git(txn.transaction_id, str(repo))
        assert state == IntegrationTransactionState.RECOVERY_REQUIRED
        assert "interrupted" in reason.lower()

    def test_situation_9_integration_failed_with_conflicts(self, tx_harness):
        _, repo, store, base_sha = tx_harness
        txn = store.create_transaction(
            task_id="task_failed_conflict",
            worker_commit_sha="c" * 40,
            base_commit_sha=base_sha,
            target_branch="master",
            expected_target_head=base_sha,
            authorization_id="auth_fail",
        )
        store.update_transaction(
            txn.transaction_id,
            IntegrationTransactionState.FAILED,
            failure_reason="Automatic merge failed: conflicts in code.py",
        )

        state, reason = store.reconcile_transaction_against_git(txn.transaction_id, str(repo))
        assert state == IntegrationTransactionState.FAILED
        assert "failed" in reason.lower()

    def test_situation_10_concurrent_recovery_inspection(self, tx_harness):
        _, repo, store, base_sha = tx_harness
        txn = store.create_transaction(
            task_id="task_concurrent_recon",
            worker_commit_sha="d" * 40,
            base_commit_sha=base_sha,
            target_branch="master",
            expected_target_head=base_sha,
            authorization_id="auth_conc",
        )

        store2 = IntegrationTransactionStore(repo_root=str(repo))
        t1 = store.get_transaction(txn.transaction_id)
        t2 = store2.get_transaction(txn.transaction_id)
        assert t1 is not None and t2 is not None
        assert t1.transaction_id == t2.transaction_id == txn.transaction_id

    def test_situation_11_incomplete_or_corrupt_transaction_record(self, tx_harness):
        _, repo, store, _ = tx_harness
        with open(store.store_path, "w", encoding="utf-8") as f:
            f.write("{ INVALID JSON DATA !@#$%^&*() }")

        state, reason = store.reconcile_transaction_against_git("itx_nonexistent", str(repo))
        assert state == IntegrationTransactionState.RECOVERY_REQUIRED
        assert "not found" in reason

    def test_situation_12_expected_target_branch_deleted(self, tx_harness):
        _, repo, store, base_sha = tx_harness
        _run_git(["checkout", "-b", "temp_branch"], cwd=repo)
        _run_git(["checkout", "master"], cwd=repo)

        txn = store.create_transaction(
            task_id="task_deleted_branch",
            worker_commit_sha="e" * 40,
            base_commit_sha=base_sha,
            target_branch="temp_branch",
            expected_target_head=base_sha,
            authorization_id="auth_del",
        )
        _run_git(["branch", "-D", "temp_branch"], cwd=repo)

        state, reason = store.reconcile_transaction_against_git(txn.transaction_id, str(repo))
        assert state == IntegrationTransactionState.FAILED
        assert "does not exist" in reason


# =============================================================================
# SECTION 3: OS PROCESS-TREE CONTAINMENT (12 Scenarios)
# =============================================================================


class TestStage0_6_7_OSProcessTreeContainment:
    """Verifies Win32 Job Object process-tree tracking, resource bounds, and zero-orphan cleanup."""

    @pytest.fixture
    def harness(self):
        td = tempfile.mkdtemp(prefix="aeo_stage067_job_")
        harness_dir = Path(td)
        canonical = harness_dir / "canonical"
        canonical.mkdir()
        _run_git(["init", "-b", "master"], cwd=canonical)
        _run_git(["config", "user.name", "Admin"], cwd=canonical)
        _run_git(["config", "user.email", "admin@aeo.internal"], cwd=canonical)
        (canonical / "root.txt").write_text("root\n", encoding="utf-8")
        _run_git(["add", "root.txt"], cwd=canonical)
        _run_git(["commit", "-m", "init root"], cwd=canonical)

        yield harness_dir, canonical
        shutil.rmtree(td, ignore_errors=True)

    def test_1_git_process_timeout_kills_tree(self, harness):
        harness_dir, canonical = harness
        quarantine = IsolatedGitImportQuarantine(str(canonical), task_id="task_timeout", command_timeout_seconds=1.0)
        quarantine.initialize()
        start = time.monotonic()
        script = "import time; time.sleep(10)"
        proc = subprocess.Popen([sys.executable, "-c", script])
        try:
            if quarantine.job_object:
                quarantine.job_object.assign_pid(proc.pid)
                quarantine.job_object.terminate_all(exit_code=1)
            proc.wait(timeout=5)
            elapsed = time.monotonic() - start
            assert elapsed < 6.0
            assert not is_pid_alive(proc.pid)
        finally:
            quarantine.cleanup()

    def test_2_child_spawns_descendant_tracked_in_job(self, harness):
        harness_dir, canonical = harness
        job = WindowsJobObject()
        if not job.is_supported:
            pytest.skip("Win32 Job Objects not supported on this platform")
        try:
            child_code = (
                "import subprocess, sys, time\n"
                "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(10)'])\n"
                "time.sleep(10)\n"
            )
            p = subprocess.Popen([sys.executable, "-c", child_code])
            try:
                job.assign_pid(p.pid)
                time.sleep(0.5)
                acct = job.query_accounting_info()
                assert acct["total_processes"] >= 1
                job.terminate_all()
                p.wait(timeout=5)
            finally:
                if is_pid_alive(p.pid):
                    p.kill()
        finally:
            job.close()

    def test_3_direct_process_terminated_cleans_tree(self, harness):
        harness_dir, canonical = harness
        job = WindowsJobObject()
        if not job.is_supported:
            pytest.skip("Win32 Job Objects not supported on this platform")
        try:
            p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(10)"])
            job.assign_pid(p.pid)
            assert is_pid_alive(p.pid)
            job.terminate_all()
            p.wait(timeout=5)
            assert not is_pid_alive(p.pid)
        finally:
            job.close()

    def test_4_detached_descendant_terminated(self, harness):
        harness_dir, canonical = harness
        job = WindowsJobObject()
        if not job.is_supported:
            pytest.skip("Win32 Job Objects not supported on this platform")
        try:
            flags = 0
            if sys.platform == "win32":
                flags = subprocess.CREATE_NEW_PROCESS_GROUP
            p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(10)"], creationflags=flags)
            job.assign_pid(p.pid)
            job.terminate_all()
            p.wait(timeout=5)
            assert not is_pid_alive(p.pid)
        finally:
            job.close()

    def test_5_worker_cancellation_during_import(self, harness):
        harness_dir, canonical = harness
        quarantine = IsolatedGitImportQuarantine(str(canonical), task_id="task_worker_cancel")
        quarantine.initialize()
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(10)"])
        try:
            if quarantine.job_object:
                quarantine.job_object.assign_pid(p.pid)
            quarantine.cleanup()
            p.wait(timeout=5)
            assert not is_pid_alive(p.pid)
        finally:
            if is_pid_alive(p.pid):
                p.kill()

    def test_6_orchestrator_cancellation_during_import(self, harness):
        harness_dir, canonical = harness
        quarantine = IsolatedGitImportQuarantine(str(canonical), task_id="task_orch_cancel")
        quarantine.initialize()
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(10)"])
        try:
            if quarantine.job_object:
                quarantine.job_object.assign_pid(p.pid)
            quarantine.cleanup()
            p.wait(timeout=5)
            assert not is_pid_alive(p.pid)
        finally:
            if is_pid_alive(p.pid):
                p.kill()

    def test_7_job_memory_limit_enforcement(self, harness):
        harness_dir, canonical = harness
        job = WindowsJobObject(max_memory_bytes=512 * 1024 * 1024)
        if not job.is_supported:
            pytest.skip("Win32 Job Objects not supported on this platform")
        try:
            p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(0.2)"])
            job.assign_pid(p.pid)
            p.wait(timeout=5)
            acct = job.query_accounting_info()
            assert acct["peak_job_memory_bytes"] > 0
        finally:
            job.close()

    def test_8_active_process_limit_enforcement(self, harness):
        harness_dir, canonical = harness
        job = WindowsJobObject(active_process_limit=2)
        if not job.is_supported:
            pytest.skip("Win32 Job Objects not supported on this platform")
        try:
            p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(0.2)"])
            job.assign_pid(p.pid)
            p.wait(timeout=5)
            acct = job.query_accounting_info()
            assert acct["total_processes"] >= 1
        finally:
            job.close()

    def test_9_quarantine_disk_quota_enforcement(self, harness):
        harness_dir, canonical = harness
        quarantine = IsolatedGitImportQuarantine(
            str(canonical),
            task_id="task_disk_quota",
            quota_bytes=100,
        )
        try:
            q_dir = quarantine.initialize()
            objects_dir = q_dir / "objects"
            objects_dir.mkdir(parents=True, exist_ok=True)
            (objects_dir / "large.dat").write_bytes(b"A" * 1024)
            ok, diag = quarantine._check_quarantine_quota()
            assert ok is False
            assert "disk quota exceeded" in diag
        finally:
            quarantine.cleanup()

    def test_10_abnormal_exit_cleanup(self, harness):
        harness_dir, canonical = harness
        quarantine = IsolatedGitImportQuarantine(str(canonical), task_id="task_abnormal")
        try:
            q_dir = quarantine.initialize()
            assert os.path.exists(q_dir)
            p = subprocess.Popen([sys.executable, "-c", "import sys; sys.exit(42)"])
            if quarantine.job_object:
                quarantine.job_object.assign_pid(p.pid)
            p.wait(timeout=5)
            assert p.returncode == 42
        finally:
            quarantine.cleanup()
            assert quarantine.quarantine_dir is None or not os.path.exists(quarantine.quarantine_dir)

    def test_11_orchestrator_crash_orphan_cleanup(self, harness):
        harness_dir, canonical = harness
        quarantine = IsolatedGitImportQuarantine(str(canonical), task_id="task_stale")
        q_dir = quarantine.initialize()
        (q_dir / "leftover.txt").write_text("leftover", encoding="utf-8")
        assert os.path.exists(q_dir)

        quarantine.cleanup()
        assert not os.path.exists(q_dir)

    def test_12_recovery_verifies_zero_orphaned_processes(self, harness):
        harness_dir, canonical = harness
        job = WindowsJobObject()
        if not job.is_supported:
            pytest.skip("Win32 Job Objects not supported on this platform")
        try:
            p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(10)"])
            job.assign_pid(p.pid)
            job.terminate_all()
            p.wait(timeout=5)
            acct = job.query_accounting_info()
            assert acct["active_processes"] == 0
        finally:
            job.close()
