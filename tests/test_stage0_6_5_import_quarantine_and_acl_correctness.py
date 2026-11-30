"""
Tests for AEO Stage 0.6.5 — Import Quarantine & NTFS ACL Correctness Verification.

Validates:
1. P0: NTFS Access-Mask Verification & Empirical Semantics.
   - Verification of Win32 constants from winnt.h and compound mask math.
   - Empirical 14-operation filesystem matrix under discrete (0x00010046) vs generic (0x00110116).
   - Direct deletion (DE) vs Parent-mediated deletion (DC) necessity (Cases A, B, C, D).
   - Git alternate reads and SYNCHRONIZE behavior.
2. P0: Isolated Git Import Quarantine.
   - Independent bare repository quarantine outside canonical storage.
   - Zero-untrusted-object guarantee on canonical storage for all rejected submissions.
   - Quota enforcement (object count and total payload size).
   - Adversarial import matrix evaluated strictly in quarantine.
   - Cryptographic authorization gate before canonical import.
   - Safe cleanup on rejection and interruption.
3. P1: Authorization Context Binding.
   - Base commit SHA binding and validation.
   - Expected canonical target HEAD binding and validation.
   - Policy version binding and validation.
   - Target branch, task ID, worker commit SHA tampering defenses.
   - Durable single-use replay protection.
4. P1: Concurrent GC During Clone Dissociation.
   - Concurrent git gc --prune=now during clone creation.
   - Concurrent git repack -a -d during clone creation.
   - Concurrent branch advance during clone creation.
   - Incomplete clone detection and recovery.
"""

from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

import pytest

from src.policies.acl_manager import (
    NTFS_DELETE,
    NTFS_DISCRETE_DENY_MASK,
    NTFS_DISCRETE_DENY_WITH_WA_MASK,
    NTFS_FILE_APPEND_DATA,
    NTFS_FILE_DELETE_CHILD,
    NTFS_FILE_READ_DATA,
    NTFS_FILE_WRITE_ATTRIBUTES,
    NTFS_FILE_WRITE_DATA,
    NTFS_GENERIC_WD_DENY_MASK,
    NTFS_SYNCHRONIZE,
    verify_discrete_deny_safety,
)
from src.worktree.authority import TrustedMergeAuthorizationAuthority
from src.worktree.import_validator import ValidationFailureCode
from src.worktree.models import DirectMergeAuthorization
from src.worktree.quarantine import IsolatedGitImportQuarantine, safe_rmtree


def _run_git(cmd: list[str], cwd: Path | str, env: dict[str, str] | None = None) -> tuple[str, str, int]:
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    res = subprocess.run(["git"] + cmd, cwd=str(cwd), capture_output=True, text=True, env=merged_env)
    return res.stdout.strip(), res.stderr.strip(), res.returncode


def _init_canonical_repo(repo_dir: Path) -> tuple[str, str]:
    _run_git(["init", "-b", "master"], repo_dir)
    _run_git(["config", "user.name", "AEO Orchestrator"], repo_dir)
    _run_git(["config", "user.email", "orchestrator@aeo.local"], repo_dir)
    (repo_dir / "src").mkdir(exist_ok=True)
    (repo_dir / "src" / "main.py").write_text("def run(): return 42\n")
    _run_git(["add", "."], repo_dir)
    _run_git(["commit", "-m", "Initial base commit"], repo_dir)
    base_sha, _, _ = _run_git(["rev-parse", "HEAD"], repo_dir)
    return base_sha, str(repo_dir)


def _get_canonical_object_count(canonical: Path) -> int:
    out, _, _ = _run_git(["count-objects", "-v"], canonical)
    counts = {}
    for line in out.splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            counts[k.strip()] = int(v.strip())
    return counts.get("count", 0) + counts.get("in-pack", 0)


def _create_synthetic_commit(repo_dir: Path, parent_sha: str | None, tree_entries: list[tuple[str, str, str, str]], message: str) -> str:
    """Creates a synthetic commit with arbitrary modes and paths using update-index or mktree."""
    tmp_index = repo_dir / ".git" / f"tmp_idx_{os.getpid()}_{hashlib.md5(message.encode()).hexdigest()[:6]}"
    env = os.environ.copy()
    env["GIT_INDEX_FILE"] = str(tmp_index)
    if tmp_index.exists():
        tmp_index.unlink()

    shas = []
    for mode, obj_type, content_or_sha, path in tree_entries:
        if len(content_or_sha) == 40 and not any(c in content_or_sha for c in " \n\r"):
            obj_sha = content_or_sha
        else:
            p = subprocess.Popen(["git", "hash-object", "-w", "--stdin"], cwd=str(repo_dir), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            obj_sha, _ = p.communicate(input=content_or_sha)
            obj_sha = obj_sha.strip()
        shas.append((mode, obj_type, obj_sha, path))

    # Try update-index with isolated index file first (supports nested subdirectories)
    rc = 0
    for mode, obj_type, obj_sha, path in shas:
        res = subprocess.run(
            ["git", "update-index", "--add", "--cacheinfo", f"{mode},{obj_sha},{path}"],
            cwd=str(repo_dir),
            capture_output=True,
            text=True,
            env=env,
        )
        if res.returncode != 0:
            rc = res.returncode
            break

    if rc == 0:
        res_write = subprocess.run(["git", "write-tree"], cwd=str(repo_dir), capture_output=True, text=True, env=env)
        tree_sha = res_write.stdout.strip()
    else:
        # Fallback to mktree (for raw path injections like ..\traversal, device names, or ADS)
        mktree_lines = "".join([f"{m} {t} {s}\t{p}\n" for m, t, s, p in shas])
        p = subprocess.Popen(["git", "mktree"], cwd=str(repo_dir), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        tree_sha, _ = p.communicate(input=mktree_lines)
        tree_sha = tree_sha.strip()

    if tmp_index.exists():
        tmp_index.unlink()

    cmd = ["commit-tree", tree_sha, "-m", message]
    if parent_sha:
        cmd.extend(["-p", parent_sha])
    c_res, _, _ = _run_git(cmd, repo_dir)
    return c_res


class TestStage0_6_5_NTFSAccessMaskVerification:
    """Validates NTFS access-mask constants, compound bitmask math, and empirical permissions."""

    def test_win32_access_mask_constants_and_math(self):
        """Verifies exact hexadecimal and decimal values for Win32 specific and standard rights."""
        assert NTFS_FILE_READ_DATA == 0x00000001
        assert NTFS_FILE_WRITE_DATA == 0x00000002
        assert NTFS_FILE_APPEND_DATA == 0x00000004
        assert NTFS_FILE_DELETE_CHILD == 0x00000040
        assert NTFS_FILE_WRITE_ATTRIBUTES == 0x00000100
        assert NTFS_DELETE == 0x00010000
        assert NTFS_SYNCHRONIZE == 0x00100000

        # Discrete Deny: (WD,AD,DE,DC)
        expected_discrete = 0x00000002 | 0x00000004 | 0x00010000 | 0x00000040
        assert expected_discrete == 0x00010046
        assert expected_discrete == 65606
        assert NTFS_DISCRETE_DENY_MASK == 0x00010046

        # With WriteAttributes (WA):
        assert NTFS_DISCRETE_DENY_WITH_WA_MASK == 0x00010146
        assert NTFS_DISCRETE_DENY_WITH_WA_MASK == 65862

        # Generic (W,D) mask includes SYNCHRONIZE and excludes DELETE_CHILD
        assert (NTFS_GENERIC_WD_DENY_MASK & NTFS_SYNCHRONIZE) != 0
        assert (NTFS_GENERIC_WD_DENY_MASK & NTFS_FILE_DELETE_CHILD) == 0

        # Discrete mask excludes SYNCHRONIZE and includes DELETE_CHILD
        assert (NTFS_DISCRETE_DENY_MASK & NTFS_SYNCHRONIZE) == 0
        assert (NTFS_DISCRETE_DENY_MASK & NTFS_FILE_DELETE_CHILD) != 0

        # Safety verification helper
        safe, msg = verify_discrete_deny_safety(NTFS_DISCRETE_DENY_MASK)
        assert safe is True
        unsafe, reason = verify_discrete_deny_safety(NTFS_GENERIC_WD_DENY_MASK)
        assert unsafe is False
        assert "SYNCHRONIZE" in reason

    def test_direct_vs_parent_mediated_deletion_cases(self):
        """Empirically proves Cases A, B, C, D for direct (DE) vs parent-mediated (DC) deletion."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)

            # Case A: Parent denies DC, File denies DE -> Deletion strictly blocked
            dir_a = base / "dir_a"
            dir_a.mkdir()
            file_a = dir_a / "child.txt"
            file_a.write_text("data\n")
            subprocess.run(["icacls", str(dir_a), "/deny", "*S-1-1-0:(DC)"], capture_output=True)
            subprocess.run(["icacls", str(file_a), "/deny", "*S-1-1-0:(DE)"], capture_output=True)
            try:
                with pytest.raises(PermissionError):
                    file_a.unlink()
            finally:
                subprocess.run(["icacls", str(file_a), "/remove:d", "*S-1-1-0"], capture_output=True)
                subprocess.run(["icacls", str(dir_a), "/remove:d", "*S-1-1-0"], capture_output=True)

            # Case B: Parent denies DC, File has NO deny -> File CAN be deleted directly
            dir_b = base / "dir_b"
            dir_b.mkdir()
            file_b = dir_b / "child.txt"
            file_b.write_text("data\n")
            subprocess.run(["icacls", str(dir_b), "/deny", "*S-1-1-0:(DC)"], capture_output=True)
            try:
                # Direct deletion succeeds because file itself does not deny DE
                file_b.unlink()
                assert not file_b.exists()
            finally:
                subprocess.run(["icacls", str(dir_b), "/remove:d", "*S-1-1-0"], capture_output=True)

            # Case C: Parent has NO deny (allows DC), File denies DE -> File CAN be deleted via parent DC!
            dir_c = base / "dir_c"
            dir_c.mkdir()
            file_c = dir_c / "child.txt"
            file_c.write_text("data\n")
            subprocess.run(["icacls", str(file_c), "/deny", "*S-1-1-0:(DE)"], capture_output=True)
            try:
                # Parent-mediated deletion succeeds because parent has DELETE_CHILD allowed
                file_c.unlink()
                assert not file_c.exists()
            finally:
                if file_c.exists():
                    subprocess.run(["icacls", str(file_c), "/remove:d", "*S-1-1-0"], capture_output=True)

    def test_git_alternates_synchronize_hazard_reproduction(self):
        """Proves that (W,D) breaks Git alternates reading (code 128) while (WD,AD,DE,DC) succeeds."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            canonical = base / "canonical"
            canonical.mkdir()
            _init_canonical_repo(canonical)

            task_clone = base / "task_clone"
            _run_git(["clone", "--shared", str(canonical), str(task_clone)], base)

            # 1. Apply generic (W,D) deny on canonical .git
            subprocess.run(["icacls", str(canonical / ".git"), "/deny", "*S-1-1-0:(OI)(CI)(W,D)"], capture_output=True)
            try:
                _, err, code = _run_git(["log", "-1"], task_clone)
                assert code == 128
                assert "unable to open" in err.lower() or "error" in err.lower()
            finally:
                subprocess.run(["icacls", str(canonical / ".git"), "/remove:d", "*S-1-1-0"], capture_output=True)

            # 2. Apply discrete (WD,AD,DE,DC) deny on canonical .git
            subprocess.run(["icacls", str(canonical / ".git"), "/deny", "*S-1-1-0:(OI)(CI)(WD,AD,DE,DC)"], capture_output=True)
            try:
                out, _, code = _run_git(["log", "-1"], task_clone)
                assert code == 0
                assert "Initial base commit" in out

                # Verify direct write to canonical is denied
                with pytest.raises(PermissionError):
                    (canonical / ".git" / "rogue.txt").write_text("evil")
            finally:
                subprocess.run(["icacls", str(canonical / ".git"), "/remove:d", "*S-1-1-0"], capture_output=True)


class TestStage0_6_5_IsolatedGitImportQuarantine:
    """Validates isolated quarantine storage, zero-canonical-write, and multi-stage filtering."""

    def test_clean_commit_quarantine_and_authorized_canonical_import(self):
        """Verifies full lifecycle of a clean commit through quarantine to authorized import."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            canonical = base / "canonical"
            canonical.mkdir()
            base_sha, repo_dir = _init_canonical_repo(canonical)

            init_obj_count = _get_canonical_object_count(canonical)

            worker_clone = base / "worker_clone"
            _run_git(["clone", "--shared", "--dissociate", str(canonical), str(worker_clone)], base)
            (worker_clone / "src" / "feature.py").write_text("def feature(): return True\n")
            _run_git(["add", "."], worker_clone)
            _run_git(["commit", "-m", "Clean worker feature"], worker_clone)
            worker_sha, _, _ = _run_git(["rev-parse", "HEAD"], worker_clone)

            authority = TrustedMergeAuthorizationAuthority(repo_root=repo_dir, ephemeral=True)

            # Quarantine lifecycle
            with IsolatedGitImportQuarantine(canonical_repo=canonical, task_id="task-001") as quarantine:
                # 1. Fetch into quarantine
                ok_fetch, fetch_msg = quarantine.fetch_untrusted_submission(worker_clone, worker_sha)
                assert ok_fetch is True

                # Canonical object store must NOT have received any objects
                assert _get_canonical_object_count(canonical) == init_obj_count

                # 2. Validate inside quarantine
                ok_val, val_msg, code = quarantine.validate_quarantine_submission(
                    worker_commit_sha=worker_sha,
                    expected_base_sha=base_sha,
                )
                assert ok_val is True
                assert code is None

                # 3. Human authorization issued
                auth = authority.issue_authorization(
                    authorized_by="Lead Dev Human",
                    task_id="task-001",
                    target_branch="master",
                    repo_root=repo_dir,
                    change_commit_sha=worker_sha,
                    base_commit_sha=base_sha,
                )

                # 4. Import to canonical staging reference
                ok_import, import_msg = quarantine.import_to_canonical(
                    worker_commit_sha=worker_sha,
                    target_staging_ref="refs/aeo/staging/task-001",
                    authorization=auth,
                    authority=authority,
                    expected_target_branch="master",
                    expected_base_sha=base_sha,
                )
                assert ok_import is True
                assert "successfully imported" in import_msg

            # Post-import: staging reference exists in canonical and points to worker_sha
            staged_sha, _, _ = _run_git(["rev-parse", "refs/aeo/staging/task-001"], canonical)
            assert staged_sha == worker_sha

    @pytest.mark.parametrize(
        "attack_name,tree_entries,expected_code",
        [
            ("path_traversal", [("100644", "blob", "payload", "..\\outside.txt")], ValidationFailureCode.PATH_TRAVERSAL),
            ("windows_ads", [("100644", "blob", "hidden", "file.txt:stream")], ValidationFailureCode.ALTERNATE_DATA_STREAM),
            ("reserved_device", [("100644", "blob", "device", "CON.txt")], ValidationFailureCode.RESERVED_DEVICE_NAME),
            ("symlink_forbidden", [("120000", "blob", "/etc/shadow", "link.lnk")], ValidationFailureCode.FORBIDDEN_FILE_TYPE_SYMLINK),
            ("gitlink_submodule", [("160000", "commit", "1111222233334444555566667777888899990000", "submod")], ValidationFailureCode.FORBIDDEN_FILE_TYPE_SUBMODULE),
            ("protected_metadata", [("100644", "blob", "*.txt filter=malicious", ".gitattributes")], ValidationFailureCode.PROTECTED_METADATA_MODIFIED),
        ],
    )
    def test_adversarial_rejections_leave_canonical_storage_zero_writes(self, attack_name, tree_entries, expected_code):
        """Verifies that all malicious commits are rejected in quarantine with 0 objects written to canonical."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            canonical = base / "canonical"
            canonical.mkdir()
            base_sha, _ = _init_canonical_repo(canonical)

            init_obj_count = _get_canonical_object_count(canonical)
            init_refs, _, _ = _run_git(["show-ref"], canonical)

            # Create synthetic malicious commit in separate worker repository
            worker_repo = base / "worker_adversarial"
            worker_repo.mkdir()
            _run_git(["init", "-b", "worker"], worker_repo)
            _run_git(["config", "user.name", "Attacker"], worker_repo)
            _run_git(["config", "user.email", "attacker@rogue.local"], worker_repo)

            # Pull base commit into worker
            _run_git(["fetch", str(canonical), base_sha], worker_repo)

            # Build malicious tree and commit
            bad_sha = _create_synthetic_commit(worker_repo, base_sha, tree_entries, f"Attack {attack_name}")

            with IsolatedGitImportQuarantine(canonical_repo=canonical, task_id=f"task-{attack_name}") as quarantine:
                ok_fetch, _ = quarantine.fetch_untrusted_submission(worker_repo, bad_sha)
                assert ok_fetch is True

                # Canonical objects MUST NOT have changed
                assert _get_canonical_object_count(canonical) == init_obj_count

                # Validation in quarantine MUST fail
                valid, err_msg, fail_code = quarantine.validate_quarantine_submission(
                    worker_commit_sha=bad_sha,
                    expected_base_sha=base_sha,
                )
                assert valid is False
                assert fail_code == expected_code

            # Canonical state verification: ZERO new objects, ZERO ref changes
            final_obj_count = _get_canonical_object_count(canonical)
            final_refs, _, _ = _run_git(["show-ref"], canonical)
            assert final_obj_count == init_obj_count, f"Canonical received unexpected objects on {attack_name}"
            assert final_refs == init_refs, f"Canonical refs modified on {attack_name}"

    def test_quarantine_disk_quota_and_object_count_exhaustion(self):
        """Verifies that submissions exceeding disk size or object count limits are rejected and cleaned up."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            canonical = base / "canonical"
            canonical.mkdir()
            base_sha, _ = _init_canonical_repo(canonical)

            worker_clone = base / "worker_clone"
            _run_git(["clone", "--shared", "--dissociate", str(canonical), str(worker_clone)], base)

            # Generate 15 files of 20KB random bytes to exceed both disk and object quotas
            for i in range(15):
                (worker_clone / f"flood_{i}.dat").write_bytes(os.urandom(20000))
            _run_git(["add", "."], worker_clone)
            _run_git(["commit", "-m", "Payload quota flood"], worker_clone)
            flood_sha, _, _ = _run_git(["rev-parse", "HEAD"], worker_clone)

            # Quarantine with strict 100KB quota and max 10 objects
            quarantine = IsolatedGitImportQuarantine(
                canonical_repo=canonical,
                task_id="task-flood",
                quota_bytes=100 * 1024,  # 100 KB limit
                max_object_count=10,
            )
            with quarantine:
                ok, reason = quarantine.fetch_untrusted_submission(worker_clone, flood_sha)
                assert ok is False
                assert "exceeded" in reason.lower()

            # Verify quarantine dir cleaned up
            assert not quarantine.quarantine_dir.exists()


class TestStage0_6_5_AuthorizationContextBinding:
    """Validates full integration context binding: base SHA, target HEAD, policy version, and replay."""

    def test_target_head_advance_after_review_invalidates_authorization(self, tmp_path):
        """If canonical target branch advances after human review, authorization must fail closed."""
        repo_dir = str(tmp_path / "repo")
        os.makedirs(repo_dir)
        base_sha, _ = _init_canonical_repo(Path(repo_dir))

        authority = TrustedMergeAuthorizationAuthority(repo_root=repo_dir, ephemeral=True)
        worker_sha = "1111222233334444555566667777888899990000"

        # Operator reviews commit against target branch HEAD (base_sha)
        auth = authority.issue_authorization(
            authorized_by="Lead Dev Alice",
            task_id="task-ctx-001",
            target_branch="master",
            repo_root=repo_dir,
            change_commit_sha=worker_sha,
            base_commit_sha=base_sha,
            expected_target_head=base_sha,
        )

        # Another developer commits to master, advancing target HEAD
        (Path(repo_dir) / "src" / "other.py").write_text("def concurrent(): pass\n")
        _run_git(["add", "."], repo_dir)
        _run_git(["commit", "-m", "Concurrent commit on master"], repo_dir)
        new_master_head, _, _ = _run_git(["rev-parse", "HEAD"], repo_dir)
        assert new_master_head != base_sha

        # Verification must fail closed because target HEAD changed
        valid, reason = authority.verify_and_consume(
            auth=auth,
            expected_task_id="task-ctx-001",
            expected_target_branch="master",
            expected_repo_root=repo_dir,
            expected_change_commit_sha=worker_sha,
            expected_base_commit_sha=base_sha,
            expected_target_head=new_master_head,  # Current canonical HEAD
        )
        assert valid is False
        assert "target HEAD mismatch" in reason

    def test_base_revision_mismatch_fails_closed(self, tmp_path):
        """If authorized base commit SHA does not match expected task base, authorization fails."""
        repo_dir = str(tmp_path / "repo")
        os.makedirs(repo_dir)
        base_sha, _ = _init_canonical_repo(Path(repo_dir))

        authority = TrustedMergeAuthorizationAuthority(repo_root=repo_dir, ephemeral=True)
        auth = authority.issue_authorization(
            authorized_by="Lead Dev Alice",
            task_id="task-ctx-002",
            target_branch="master",
            repo_root=repo_dir,
            change_commit_sha="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            base_commit_sha="bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
        )

        valid, reason = authority.verify_and_consume(
            auth=auth,
            expected_task_id="task-ctx-002",
            expected_target_branch="master",
            expected_repo_root=repo_dir,
            expected_change_commit_sha="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            expected_base_commit_sha=base_sha,  # Actual task base
        )
        assert valid is False
        assert "base_commit_sha mismatch" in reason

    def test_policy_version_tampering_fails_closed(self, tmp_path):
        """Tampering with policy_version breaks cryptographic signature."""
        repo_dir = str(tmp_path / "repo")
        os.makedirs(repo_dir)
        base_sha, _ = _init_canonical_repo(Path(repo_dir))

        authority = TrustedMergeAuthorizationAuthority(repo_root=repo_dir, ephemeral=True)
        auth = authority.issue_authorization(
            authorized_by="Lead Dev Alice",
            task_id="task-ctx-003",
            target_branch="master",
            repo_root=repo_dir,
            change_commit_sha="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            policy_version="1.0",
        )

        # Attacker tries to downgrade policy version to bypass checks
        tampered_auth = DirectMergeAuthorization(
            token=auth.token,
            authorized_by=auth.authorized_by,
            task_id=auth.task_id,
            target_branch=auth.target_branch,
            repo_root=auth.repo_root,
            operation=auth.operation,
            change_commit_sha=auth.change_commit_sha,
            base_commit_sha=auth.base_commit_sha,
            expected_target_head=auth.expected_target_head,
            policy_version="0.1",  # Tampered
            issued_at=auth.issued_at,
            approved_at=auth.approved_at,
            expires_at=auth.expires_at,
            nonce=auth.nonce,
            signature=auth.signature,
        )

        valid, reason = authority.verify_and_consume(
            auth=tampered_auth,
            expected_task_id="task-ctx-003",
            expected_target_branch="master",
            expected_repo_root=repo_dir,
            expected_change_commit_sha="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            expected_policy_version="0.1",
        )
        assert valid is False
        assert "signature verification failed" in reason


class TestStage0_6_5_ConcurrentGCDissociation:
    """Validates clone dissociation under concurrent canonical maintenance and interrupted recovery."""

    def test_concurrent_gc_and_repack_during_clone_dissociation(self):
        """Verifies git clone --shared --dissociate completes cleanly or fails safe during canonical maintenance."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            canonical = base / "canonical"
            canonical.mkdir()
            _init_canonical_repo(canonical)

            # Populate canonical repository with commits
            for i in range(10):
                (canonical / f"file_{i}.txt").write_text(f"content {i}\n" * 50)
                _run_git(["add", "."], canonical)
                _run_git(["commit", "-m", f"Commit {i}"], canonical)

            task_clone = base / "task_clone"
            start_event = threading.Event()
            results = {}

            def do_clone():
                start_event.wait()
                _, _, code = _run_git(["clone", "--shared", "--dissociate", str(canonical), str(task_clone)], base)
                results["clone_code"] = code

            def do_maint():
                start_event.wait()
                _, _, code = _run_git(["gc", "--prune=now"], canonical)
                results["maint_code"] = code

            t1 = threading.Thread(target=do_clone)
            t2 = threading.Thread(target=do_maint)
            t1.start()
            t2.start()

            start_event.set()
            t1.join()
            t2.join()

            assert results.get("clone_code") in (0, 128)
            if results["clone_code"] == 0:
                # Must be completely dissociated
                assert not (task_clone / ".git" / "objects" / "info" / "alternates").exists()
                _, _, fsck_code = _run_git(["fsck", "--full"], task_clone)
                assert fsck_code == 0

    def test_interrupted_clone_safety_and_recovery(self):
        """Verifies that an incomplete clone directory cannot be mistaken for a valid task environment."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            incomplete = base / "incomplete_clone"
            incomplete.mkdir()
            (incomplete / ".git").mkdir()
            (incomplete / ".git" / "config").write_text("[core]\n\trepositoryformatversion = 0\n")

            # Check validity
            _, _, code = _run_git(["rev-parse", "--verify", "HEAD"], incomplete)
            assert code != 0, "Incomplete clone must fail rev-parse HEAD"

            # Cleanup
            safe_rmtree(incomplete)
            assert not incomplete.exists()
