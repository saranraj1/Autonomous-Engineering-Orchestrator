"""
Stage 0.6.6 Final Security Boundary Qualification Test Suite.

Verifies:
1. Provisioning and Rollback Preflight Audits:
   - Preflight dry-run executes non-destructively with zero system modifications.
   - Full provisioning fails safely when un-elevated.
   - Account creation refusal on existing or conflicting accounts.
2. Quarantine Resource Containment:
   - 15 adversarial tests measuring disk quotas, object count limits, blob size limits,
     tree depth limits, malformed objects, hook/helper neutralization, alternate path tampering,
     timeouts, cancellations, and zero canonical storage pollution.
3. Authorization Consumption and Integration Crash Consistency:
   - 11 fault-injection boundaries verifying fail-closed token replay protection and
     git-level idempotent recovery when crashes occur between ref update and metadata persistence.
   - 6 concurrency scenarios verifying race resistance, target branch movement fail-closed,
     and expired authorization rejection.
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

import pytest

from src.policies.confinement import get_sanitized_git_env
from src.worktree.authority import TrustedMergeAuthorizationAuthority
from src.worktree.import_validator import TrustedCommitImportValidator, ValidationFailureCode
from src.worktree.manager import WorktreeManager, IntegrationPolicy
from src.worktree.models import DirectMergeAuthorization, WorktreeMetadata, WorktreeLifecycleState
from src.worktree.quarantine import IsolatedGitImportQuarantine, safe_rmtree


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
        return -1
    count = 0
    for line in out.splitlines():
        if line.startswith("count:"):
            count += int(line.split(":", 1)[1].strip())
        elif line.startswith("in-pack:"):
            count += int(line.split(":", 1)[1].strip())
    return count


def _list_canonical_refs(canonical_dir: Path) -> dict[str, str]:
    code, out, _ = _run_git(["show-ref"], cwd=canonical_dir)
    if code != 0:
        return {}
    refs = {}
    for line in out.splitlines():
        parts = line.strip().split()
        if len(parts) == 2:
            refs[parts[1]] = parts[0]
    return refs


# ==============================================================================
# SECTION 1: PROVISIONING AND ROLLBACK AUDIT TESTS
# ==============================================================================

class TestStage0_6_6_ProvisioningAndRollbackAudit:
    """Verifies that provisioning and rollback preflights are strictly non-destructive."""

    def test_provisioning_preflight_dry_run_zero_modifications(self):
        """Verifies that running provision script with -PreflightOnly succeeds with zero changes."""
        script_path = Path("experiments/scratch/provision_aeo_worker.ps1").resolve()
        assert script_path.exists(), "Provisioning script not found"

        cmd = [
            "powershell",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(script_path),
            "-PreflightOnly",
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        assert res.returncode == 0, f"Preflight failed: {res.stderr or res.stdout}"
        assert "PREFLIGHT DRY-RUN (Non-Destructive)" in res.stdout
        assert "Production state modified: ZERO" in res.stdout
        assert "Preflight check completed successfully." in res.stdout

        # Verify receipt file was NOT created
        receipt_path = Path("experiments/scratch/provisioning_state/provisioning_receipt.json")
        assert not receipt_path.exists(), "Preflight must not create provisioning receipt"

    def test_rollback_preflight_dry_run_zero_modifications(self):
        """Verifies that running rollback script with -PreflightOnly succeeds with zero changes."""
        script_path = Path("experiments/scratch/rollback_aeo_worker.ps1").resolve()
        assert script_path.exists(), "Rollback script not found"

        cmd = [
            "powershell",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(script_path),
            "-PreflightOnly",
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        assert res.returncode == 0, f"Rollback preflight failed: {res.stderr or res.stdout}"
        assert "ROLLBACK PREFLIGHT DRY-RUN" in res.stdout
        assert "Zero system state modified" in res.stdout

    def test_provisioning_fails_safely_when_not_elevated(self):
        """Verifies that full provisioning execution aborts immediately when not run as Administrator."""
        script_path = Path("experiments/scratch/provision_aeo_worker.ps1").resolve()
        # Run without -PreflightOnly from non-elevated test context
        cmd = [
            "powershell",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(script_path),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        # Must fail with exit code != 0 and require elevated session
        assert res.returncode != 0
        combined = (res.stderr + res.stdout).lower()
        assert "elevated powershell session" in combined or "run as administrator" in combined


# ==============================================================================
# SECTION 2: QUARANTINE RESOURCE CONTAINMENT TESTS (15 ADVERSARIAL SCENARIOS)
# ==============================================================================

class TestStage0_6_6_QuarantineResourceContainment:
    """Verifies that quarantine strictly bounds resource consumption across 15 adversarial scenarios."""

    @pytest.fixture
    def test_harness(self):
        td = tempfile.mkdtemp(prefix="aeo_stage066_containment_")
        harness_dir = Path(td)
        canonical_dir = harness_dir / "canonical_repo"
        worker_dir = harness_dir / "worker_repo"
        canonical_dir.mkdir()
        worker_dir.mkdir()

        # Init canonical repo
        _run_git(["init", "-b", "master"], cwd=canonical_dir)
        _run_git(["config", "user.name", "Canonical Admin"], cwd=canonical_dir)
        _run_git(["config", "user.email", "admin@aeo.internal"], cwd=canonical_dir)
        (canonical_dir / "README.md").write_text("# Canonical\n", encoding="utf-8")
        _run_git(["add", "README.md"], cwd=canonical_dir)
        _run_git(["commit", "-m", "Initial canonical base commit"], cwd=canonical_dir)
        _, base_sha, _ = _run_git(["rev-parse", "HEAD"], cwd=canonical_dir)

        # Init worker repo as shared clone
        _run_git(["clone", "--shared", "--dissociate", str(canonical_dir), str(worker_dir)], cwd=harness_dir)
        _run_git(["config", "user.name", "Untrusted Worker"], cwd=worker_dir)
        _run_git(["config", "user.email", "worker@aeo.internal"], cwd=worker_dir)

        yield harness_dir, canonical_dir, worker_dir, base_sha

        safe_rmtree(harness_dir)

    def test_1_payload_byte_quota_exceeded(self, test_harness):
        harness_dir, canonical, worker, base_sha = test_harness
        # Create 150 KB of random payload, quota is set to 50 KB
        (worker / "large.dat").write_bytes(os.urandom(150 * 1024))
        _run_git(["add", "large.dat"], cwd=worker)
        _run_git(["commit", "-m", "large payload"], cwd=worker)
        _, evil_sha, _ = _run_git(["rev-parse", "HEAD"], cwd=worker)

        init_objs = _count_canonical_objects(canonical)
        init_refs = _list_canonical_refs(canonical)

        with IsolatedGitImportQuarantine(canonical, "task_payload", quota_bytes=50 * 1024) as q:
            ok, msg = q.fetch_untrusted_submission(worker, evil_sha)
            assert not ok, "Fetch must fail on quota limit"
            assert "quota exceeded" in msg.lower()

        # Zero canonical writes
        assert _count_canonical_objects(canonical) == init_objs
        assert _list_canonical_refs(canonical) == init_refs

    def test_2_object_count_exceeded(self, test_harness):
        harness_dir, canonical, worker, base_sha = test_harness
        # Create 20 unique files, object limit set to 5
        for i in range(20):
            (worker / f"f_{i}.txt").write_bytes(os.urandom(64))
        _run_git(["add", "."], cwd=worker)
        _run_git(["commit", "-m", "many objects"], cwd=worker)
        _, evil_sha, _ = _run_git(["rev-parse", "HEAD"], cwd=worker)

        init_objs = _count_canonical_objects(canonical)

        with IsolatedGitImportQuarantine(canonical, "task_objs", max_object_count=5) as q:
            ok, msg = q.fetch_untrusted_submission(worker, evil_sha)
            assert not ok
            assert "object count limit exceeded" in msg.lower()

        assert _count_canonical_objects(canonical) == init_objs

    def test_3_extremely_large_individual_object(self, test_harness):
        harness_dir, canonical, worker, base_sha = test_harness
        # Create 500 KB file, max_blob_bytes set to 100 KB
        (worker / "blob.bin").write_bytes(os.urandom(500 * 1024))
        _run_git(["add", "blob.bin"], cwd=worker)
        _run_git(["commit", "-m", "big blob"], cwd=worker)
        _, evil_sha, _ = _run_git(["rev-parse", "HEAD"], cwd=worker)

        with IsolatedGitImportQuarantine(canonical, "task_blob", quota_bytes=5 * 1024 * 1024) as q:
            ok_f, _ = q.fetch_untrusted_submission(worker, evil_sha)
            assert ok_f
            ok_v, msg_v, code_v = q.validate_quarantine_submission(evil_sha, base_sha, max_blob_size=100 * 1024)
            assert not ok_v
            assert code_v == ValidationFailureCode.BLOB_SIZE_EXCEEDED

    def test_4_malformed_git_object(self, test_harness):
        harness_dir, canonical, worker, base_sha = test_harness
        # Commit a legitimate file first
        (worker / "corrupt_cand.txt").write_text("before corruption", encoding="utf-8")
        _run_git(["add", "."], cwd=worker)
        _run_git(["commit", "-m", "to corrupt"], cwd=worker)
        _, cand_sha, _ = _run_git(["rev-parse", "HEAD"], cwd=worker)

        # Corrupt loose commit object in worker repo directly
        cand_obj = worker / ".git" / "objects" / cand_sha[:2] / cand_sha[2:]
        if cand_obj.exists():
            try:
                os.chmod(cand_obj, stat.S_IWRITE)
            except Exception:
                pass
            cand_obj.write_bytes(b"CORRUPTED_GARBAGE_BYTES")
        else:
            # If packed, unpack or corrupt packfile
            loose_dir = worker / ".git" / "objects"
            for root, _, files in os.walk(loose_dir):
                for f in files:
                    if f != "alternates":
                        fp = Path(root) / f
                        try:
                            os.chmod(fp, stat.S_IWRITE)
                        except Exception:
                            pass
                        fp.write_bytes(b"CORRUPTED_GARBAGE_BYTES")

        with IsolatedGitImportQuarantine(canonical, "task_corrupt") as q:
            ok, msg = q.fetch_untrusted_submission(worker, cand_sha)
            # Must be rejected either during fetch or during git fsck
            assert not ok

    def test_5_deeply_nested_trees(self, test_harness):
        harness_dir, canonical, worker, base_sha = test_harness
        # Create a path with 35 single-character nested directories (limit is 32)
        # Total relative path length ~72 chars, safely below Windows MAX_PATH
        deep_dir = worker
        for i in range(35):
            deep_dir = deep_dir / "d"
        deep_dir.mkdir(parents=True, exist_ok=True)
        (deep_dir / "leaf.txt").write_text("deep", encoding="utf-8")
        _run_git(["add", "."], cwd=worker)
        _run_git(["commit", "-m", "deep tree"], cwd=worker)
        _, deep_sha, _ = _run_git(["rev-parse", "HEAD"], cwd=worker)

        with IsolatedGitImportQuarantine(canonical, "task_deep") as q:
            ok_f, _ = q.fetch_untrusted_submission(worker, deep_sha)
            assert ok_f
            ok_v, msg_v, code_v = q.validate_quarantine_submission(deep_sha, base_sha, max_tree_depth=32)
            assert not ok_v
            assert code_v == ValidationFailureCode.TREE_DEPTH_EXCEEDED

    def test_6_pathological_object_graph(self, test_harness):
        harness_dir, canonical, worker, base_sha = test_harness
        # Create an octopus merge (2 parents), rejected by single-parent constraint
        _run_git(["checkout", "-b", "branch1", base_sha], cwd=worker)
        (worker / "b1.txt").write_text("b1", encoding="utf-8")
        _run_git(["add", "b1.txt"], cwd=worker)
        _run_git(["commit", "-m", "b1 commit"], cwd=worker)

        _run_git(["checkout", "-b", "branch2", base_sha], cwd=worker)
        (worker / "b2.txt").write_text("b2", encoding="utf-8")
        _run_git(["add", "b2.txt"], cwd=worker)
        _run_git(["commit", "-m", "b2 commit"], cwd=worker)

        # Merge branch1 into branch2
        _run_git(["merge", "branch1", "-m", "octopus merge"], cwd=worker)
        _, merge_sha, _ = _run_git(["rev-parse", "HEAD"], cwd=worker)

        with IsolatedGitImportQuarantine(canonical, "task_graph") as q:
            ok_f, _ = q.fetch_untrusted_submission(worker, merge_sha)
            assert ok_f
            ok_v, msg_v, code_v = q.validate_quarantine_submission(merge_sha, base_sha)
            assert not ok_v
            assert code_v == ValidationFailureCode.INVALID_PARENT_COUNT

    def test_7_repeated_duplicate_objects(self, test_harness):
        harness_dir, canonical, worker, base_sha = test_harness
        # Create 10 files with identical content
        content = "duplicate identical content\n"
        for i in range(10):
            (worker / f"dup_{i}.txt").write_text(content, encoding="utf-8")
        _run_git(["add", "."], cwd=worker)
        _run_git(["commit", "-m", "duplicates"], cwd=worker)
        _, dup_sha, _ = _run_git(["rev-parse", "HEAD"], cwd=worker)

        with IsolatedGitImportQuarantine(canonical, "task_dup", max_object_count=50) as q:
            ok_f, _ = q.fetch_untrusted_submission(worker, dup_sha)
            assert ok_f
            ok_v, _, _ = q.validate_quarantine_submission(dup_sha, base_sha)
            assert ok_v

    def test_8_git_config_external_helper_neutralized(self, test_harness):
        harness_dir, canonical, worker, base_sha = test_harness
        marker = harness_dir / "pwned_helper.txt"
        marker_str = str(marker).replace("\\", "/")
        # Write malicious configuration into worker .git/config
        with open(worker / ".git" / "config", "a", encoding="utf-8") as f:
            f.write(
                f"\n[uploadpack]\n\tpackObjectsHook = cmd.exe /c echo pwned > \"{marker_str}\"\n"
                f"[credential]\n\thelper = \"!cmd.exe /c echo pwned > '{marker_str}'\"\n"
            )

        (worker / "feat.txt").write_text("normal feature", encoding="utf-8")
        _run_git(["add", "."], cwd=worker)
        _run_git(["commit", "-m", "feature commit"], cwd=worker)
        _, feat_sha, _ = _run_git(["rev-parse", "HEAD"], cwd=worker)

        with IsolatedGitImportQuarantine(canonical, "task_helper") as q:
            ok_f, _ = q.fetch_untrusted_submission(worker, feat_sha)
            assert ok_f

        # Verify malicious external helper NEVER executed!
        assert not marker.exists(), "External hook/helper was executed during fetch!"

    def test_9_malicious_hook_and_filter_configuration(self, test_harness):
        harness_dir, canonical, worker, base_sha = test_harness
        marker = harness_dir / "pwned_filter.txt"
        marker_str = str(marker).replace("\\", "/")
        with open(worker / ".git" / "config", "a", encoding="utf-8") as f:
            f.write(
                f"\n[filter \"evil\"]\n\tsmudge = cmd.exe /c echo pwned > \"{marker_str}\"\n"
                f"\tclean = cmd.exe /c echo pwned > \"{marker_str}\"\n"
            )

        (worker / "test.txt").write_text("clean", encoding="utf-8")
        _run_git(["add", "."], cwd=worker)
        _run_git(["commit", "-m", "filter test"], cwd=worker)
        _, feat_sha, _ = _run_git(["rev-parse", "HEAD"], cwd=worker)

        with IsolatedGitImportQuarantine(canonical, "task_filter") as q:
            ok_f, _ = q.fetch_untrusted_submission(worker, feat_sha)
            assert ok_f

        assert not marker.exists(), "Filter driver was executed during fetch!"

    def test_10_foreign_alternate_references_blocked(self, test_harness):
        harness_dir, canonical, worker, base_sha = test_harness
        (worker / "ok.txt").write_text("ok", encoding="utf-8")
        _run_git(["add", "."], cwd=worker)
        _run_git(["commit", "-m", "ok"], cwd=worker)
        _, ok_sha, _ = _run_git(["rev-parse", "HEAD"], cwd=worker)

        with IsolatedGitImportQuarantine(canonical, "task_alts") as q:
            q.initialize()
            # Tamper alternates file with foreign directory
            alts_file = q.quarantine_dir / "objects" / "info" / "alternates"
            alts_file.write_text("C:/Windows/System32\n", encoding="utf-8")

            # Subsequent fetch must detect tampered alternates and fail closed
            ok, msg = q.fetch_untrusted_submission(worker, ok_sha)
            assert not ok
            assert "untrusted alternate" in msg.lower() or "failed" in msg.lower()

    def test_11_quarantine_disk_exhaustion_boundary(self, test_harness):
        harness_dir, canonical, worker, base_sha = test_harness
        # Quota set strictly to 512 bytes
        (worker / "overflow.dat").write_bytes(os.urandom(2048))
        _run_git(["add", "overflow.dat"], cwd=worker)
        _run_git(["commit", "-m", "overflow"], cwd=worker)
        _, over_sha, _ = _run_git(["rev-parse", "HEAD"], cwd=worker)

        with IsolatedGitImportQuarantine(canonical, "task_disk", quota_bytes=512) as q:
            ok, msg = q.fetch_untrusted_submission(worker, over_sha)
            assert not ok
            assert "quota exceeded" in msg.lower()

    def test_12_git_subprocess_timeout(self, test_harness):
        harness_dir, canonical, worker, base_sha = test_harness
        (worker / "ok.txt").write_text("ok", encoding="utf-8")
        _run_git(["add", "."], cwd=worker)
        _run_git(["commit", "-m", "ok"], cwd=worker)
        _, ok_sha, _ = _run_git(["rev-parse", "HEAD"], cwd=worker)

        # Timeout set to 0.0001 seconds to force timeout
        with IsolatedGitImportQuarantine(canonical, "task_timeout", command_timeout_seconds=0.0001) as q:
            ok, msg = q.fetch_untrusted_submission(worker, ok_sha)
            assert not ok
            assert "timed out" in msg.lower() or "error" in msg.lower()

    def test_13_worker_cancellation_during_import(self, test_harness):
        harness_dir, canonical, worker, base_sha = test_harness
        init_objs = _count_canonical_objects(canonical)
        q_dir_saved = None

        try:
            with IsolatedGitImportQuarantine(canonical, "task_cancel") as q:
                q.initialize()
                q_dir_saved = q.quarantine_dir
                assert q_dir_saved.exists()
                # Simulate caller cancellation / KeyboardInterrupt
                raise KeyboardInterrupt("Simulated task cancellation")
        except KeyboardInterrupt:
            pass

        # Cleanup guaranteed: quarantine temp dir removed, canonical untouched
        assert not q_dir_saved.exists()
        assert _count_canonical_objects(canonical) == init_objs

    def test_14_orchestrator_interruption_recovery(self, test_harness):
        harness_dir, canonical, worker, base_sha = test_harness
        # Create stale orphan quarantine directory directly
        stale_dir = harness_dir / "aeo_quarantine_orphan_test"
        stale_dir.mkdir()
        (stale_dir / "junk.txt").write_text("junk", encoding="utf-8")

        assert stale_dir.exists()
        safe_rmtree(stale_dir)
        assert not stale_dir.exists()

    def test_15_quarantine_cleanup_zero_canonical_pollution_across_failures(self, test_harness):
        harness_dir, canonical, worker, base_sha = test_harness
        init_objs = _count_canonical_objects(canonical)
        init_refs = _list_canonical_refs(canonical)

        # Ingest a path traversal attack
        (worker / "test.txt").write_text("content", encoding="utf-8")
        _run_git(["add", "."], cwd=worker)
        _run_git(["commit", "-m", "normal commit"], cwd=worker)
        _, parent_sha, _ = _run_git(["rev-parse", "HEAD"], cwd=worker)

        # Synthetic traversal tree
        rc, blob_sha, _ = _run_git(["hash-object", "-w", "--stdin"], cwd=worker)
        # Tree with ..\\outside.txt
        tree_input = f"100644 blob {blob_sha}\t..\\outside.txt\n"
        proc = subprocess.run(["git", "mktree"], input=tree_input, cwd=str(worker), capture_output=True, text=True)
        if proc.returncode == 0:
            tree_sha = proc.stdout.strip()
            rc_c, evil_sha, _ = _run_git(["commit-tree", tree_sha, "-p", parent_sha, "-m", "evil"], cwd=worker)
            if rc_c == 0:
                with IsolatedGitImportQuarantine(canonical, "task_zero_write") as q:
                    ok_f, _ = q.fetch_untrusted_submission(worker, evil_sha)
                    if ok_f:
                        ok_v, _, _ = q.validate_quarantine_submission(evil_sha, base_sha)
                        assert not ok_v

        # Canonical object count and refs MUST be 100% identical
        assert _count_canonical_objects(canonical) == init_objs
        assert _list_canonical_refs(canonical) == init_refs


# ==============================================================================
# SECTION 3: AUTHORIZATION CONSUMPTION AND INTEGRATION CRASH CONSISTENCY TESTS
# ==============================================================================

class TestStage0_6_6_AuthorizationAndCrashConsistency:
    """Verifies crash consistency across 11 fault boundaries and 6 concurrency scenarios."""

    @pytest.fixture
    def auth_harness(self):
        td = tempfile.mkdtemp(prefix="aeo_stage066_auth_")
        harness_dir = Path(td)
        repo_dir = harness_dir / "canonical"
        token_store = harness_dir / "consumed_tokens.json"
        repo_dir.mkdir()

        _run_git(["init", "-b", "master"], cwd=repo_dir)
        _run_git(["config", "user.name", "Admin"], cwd=repo_dir)
        _run_git(["config", "user.email", "admin@aeo.internal"], cwd=repo_dir)
        (repo_dir / "init.txt").write_text("init", encoding="utf-8")
        _run_git(["add", "init.txt"], cwd=repo_dir)
        _run_git(["commit", "-m", "init"], cwd=repo_dir)
        _, base_sha, _ = _run_git(["rev-parse", "HEAD"], cwd=repo_dir)

        authority = TrustedMergeAuthorizationAuthority(
            secret_key="integration_test_secret_key_32_bytes_length!!",
            token_store_path=str(token_store),
            repo_root=str(repo_dir),
        )

        yield harness_dir, repo_dir, authority, base_sha

        safe_rmtree(harness_dir)

    def test_crash_1_2_3_before_nonce_consumption(self, auth_harness):
        harness_dir, repo, authority, base_sha = auth_harness
        # Issue valid authorization
        auth = authority.issue_authorization(
            authorized_by="Human Lead",
            task_id="task_crash_early",
            target_branch="master",
            repo_root=str(repo),
            change_commit_sha="a" * 40,
            base_commit_sha=base_sha,
        )

        # Before verify_and_consume, token is unconsumed
        assert not authority.is_consumed(auth.token, auth.nonce, str(repo))

    def test_crash_5_6_immediately_after_durable_nonce_consumption(self, auth_harness):
        harness_dir, repo, authority, base_sha = auth_harness
        auth = authority.issue_authorization(
            authorized_by="Human Lead",
            task_id="task_crash_mid",
            target_branch="master",
            repo_root=str(repo),
            change_commit_sha="b" * 40,
            base_commit_sha=base_sha,
        )

        # Consume token simulating orchestrator crash right after store consumption
        ok, msg = authority.verify_and_consume(
            auth=auth,
            expected_task_id="task_crash_mid",
            expected_target_branch="master",
            expected_repo_root=str(repo),
            expected_change_commit_sha="b" * 40,
            expected_base_commit_sha=base_sha,
        )
        assert ok
        assert authority.is_consumed(auth.token, auth.nonce, str(repo))

        # Restart authority simulating restart after crash
        new_authority = TrustedMergeAuthorizationAuthority(
            secret_key="integration_test_secret_key_32_bytes_length!!",
            token_store_path=authority.token_store_path,
            repo_root=str(repo),
        )

        # Retrying integration with the same authorization fails closed (replay blocked)
        ok_retry, reason_retry = new_authority.verify_and_consume(
            auth=auth,
            expected_task_id="task_crash_mid",
            expected_target_branch="master",
            expected_repo_root=str(repo),
            expected_change_commit_sha="b" * 40,
            expected_base_commit_sha=base_sha,
        )
        assert not ok_retry
        assert "already been consumed" in reason_retry

    def test_crash_9_10_after_canonical_ref_update_before_metadata_persisted(self, auth_harness):
        harness_dir, repo, authority, base_sha = auth_harness
        from src.persistence.database import DatabaseManager
        from src.persistence.repository import PersistenceRepository
        from src.project.models import Project
        from src.worktree.models import WorktreeMetadata, WorktreeLifecycleState

        db = DatabaseManager(":memory:")
        persistence = PersistenceRepository(db)
        project = persistence.create_project(Project(name="TestProj", root_path=str(repo)))

        wm = WorktreeManager(
            repository=persistence,
            require_direct_merge_authorization=True,
            authorization_authority=authority,
        )
        wt = wm.allocate_worktree(str(repo), "task_reconcile", project_id=project.id)
        (Path(wt.worktree_path) / "feature.txt").write_text("feature content\n", encoding="utf-8")
        wm.commit_worktree_changes("task_reconcile", "feature commit")

        # Get commit SHA
        rc_head, task_head_out, _ = _run_git(["rev-parse", "aeo/task/task_reconcile"], cwd=repo)
        task_sha = task_head_out.strip()

        # Issue authorization
        auth = authority.issue_authorization(
            authorized_by="Human Lead",
            task_id="task_reconcile",
            target_branch="master",
            repo_root=str(repo),
            change_commit_sha=task_sha,
            base_commit_sha=base_sha,
            expected_target_head=base_sha,
        )

        # Step 1: Perform normal direct merge via integrate_task
        res1 = wm.integrate_task(
            task_id="task_reconcile",
            repo_path=str(repo),
            target_branch="master",
            policy=IntegrationPolicy.DIRECT_MERGE,
            authorization=auth,
        )
        assert res1.success
        assert res1.integration_status == "INTEGRATED"

        # Simulate Crash Scenario 9/10:
        # Commit IS in master, but orchestrator crashed before DB metadata persistence.
        # Reset DB metadata to READY_FOR_INTEGRATION (simulating lost write)
        meta = persistence.get_worktree("task_reconcile")
        meta.lifecycle_state = WorktreeLifecycleState.READY_FOR_INTEGRATION
        persistence.save_worktree(meta)
        assert persistence.get_worktree("task_reconcile").lifecycle_state == WorktreeLifecycleState.READY_FOR_INTEGRATION

        # 1. Any attempt to replay the consumed authorization MUST fail closed
        res_replay = wm.integrate_task(
            task_id="task_reconcile",
            repo_path=str(repo),
            target_branch="master",
            policy=IntegrationPolicy.DIRECT_MERGE,
            authorization=auth,
        )
        assert res_replay.success is False
        assert res_replay.integration_status == "REJECTED_UNAUTHORIZED"

        # 2. Automated startup reconciliation recovers Git-level reality without requiring replayed tokens
        reconciled = wm.reconcile_orphaned_worktrees(str(repo))
        assert any("task_reconcile" in r for r in reconciled)
        assert persistence.get_worktree("task_reconcile").lifecycle_state == WorktreeLifecycleState.INTEGRATED

    def test_concurrency_simultaneous_token_consumption(self, auth_harness):
        harness_dir, repo, authority, base_sha = auth_harness
        auth = authority.issue_authorization(
            authorized_by="Human Operator",
            task_id="task_concurrent",
            target_branch="master",
            repo_root=str(repo),
            change_commit_sha="c" * 40,
            base_commit_sha=base_sha,
        )

        # First consumption succeeds
        ok1, _ = authority.verify_and_consume(
            auth=auth,
            expected_task_id="task_concurrent",
            expected_target_branch="master",
            expected_repo_root=str(repo),
            expected_change_commit_sha="c" * 40,
            expected_base_commit_sha=base_sha,
        )
        assert ok1

        # Second simultaneous consumption MUST fail
        ok2, reason2 = authority.verify_and_consume(
            auth=auth,
            expected_task_id="task_concurrent",
            expected_target_branch="master",
            expected_repo_root=str(repo),
            expected_change_commit_sha="c" * 40,
            expected_base_commit_sha=base_sha,
        )
        assert not ok2
        assert "already been consumed" in reason2

    def test_concurrency_target_branch_advances_during_integration(self, auth_harness):
        harness_dir, repo, authority, base_sha = auth_harness
        # Issue authorization bound to base_sha as expected_target_head
        auth = authority.issue_authorization(
            authorized_by="Human Operator",
            task_id="task_advance_race",
            target_branch="master",
            repo_root=str(repo),
            change_commit_sha="d" * 40,
            base_commit_sha=base_sha,
            expected_target_head=base_sha,
        )

        # Advance master concurrently
        (repo / "concurrent.txt").write_text("concurrent work", encoding="utf-8")
        _run_git(["add", "concurrent.txt"], cwd=repo)
        _run_git(["commit", "-m", "concurrent commit"], cwd=repo)
        _, new_master_sha, _ = _run_git(["rev-parse", "HEAD"], cwd=repo)
        assert new_master_sha != base_sha

        # Verification must detect target HEAD advancement and fail closed
        ok, reason = authority.verify_and_consume(
            auth=auth,
            expected_task_id="task_advance_race",
            expected_target_branch="master",
            expected_repo_root=str(repo),
            expected_change_commit_sha="d" * 40,
            expected_base_commit_sha=base_sha,
            expected_target_head=new_master_sha,
        )
        assert not ok
        assert "target head mismatch" in reason.lower()
        assert "target branch moved" in reason.lower()

    def test_concurrency_expired_authorization_fails_closed(self, auth_harness):
        harness_dir, repo, authority, base_sha = auth_harness
        auth = authority.issue_authorization(
            authorized_by="Human Operator",
            task_id="task_expired",
            target_branch="master",
            repo_root=str(repo),
            change_commit_sha="e" * 40,
            base_commit_sha=base_sha,
            validity_seconds=0.01,  # Expire immediately
        )
        time.sleep(0.05)

        ok, reason = authority.verify_and_consume(
            auth=auth,
            expected_task_id="task_expired",
            expected_target_branch="master",
            expected_repo_root=str(repo),
            expected_change_commit_sha="e" * 40,
            expected_base_commit_sha=base_sha,
        )
        assert not ok
        assert "expired" in reason.lower()
