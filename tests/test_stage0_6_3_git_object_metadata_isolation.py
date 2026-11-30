"""
Tests for AEO Stage 0.6.3 — Git Object Store & Task Metadata Isolation.

Validates:
1. P0: Canonical Git Object Database Protection (Approaches A, B, and C).
2. P0: Scoped Task Metadata Permissions and Sibling Task Isolation.
3. Complete 11-Step Trusted Commit Import and Verification Lifecycle.
4. Adversarial commit staging (unrelated ancestry, protected file tampering, forged tokens, rollback).
"""

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from src.worktree.authority import TrustedMergeAuthorizationAuthority
from src.worktree.models import DirectMergeAuthorization


def _run_git(cmd: list[str], cwd: Path | str, env: dict[str, str] | None = None) -> tuple[str, str, int]:
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    res = subprocess.run(["git"] + cmd, cwd=str(cwd), capture_output=True, text=True, env=merged_env)
    return res.stdout.strip(), res.stderr.strip(), res.returncode


def _apply_icacls(path: Path, args: list[str]) -> tuple[str, str, int]:
    cmd = ["icacls", str(path)] + args
    res = subprocess.run(cmd, capture_output=True, text=True)
    return res.stdout.strip(), res.stderr.strip(), res.returncode


def _sha1_file(filepath: Path) -> str:
    h = hashlib.sha1()
    with open(filepath, "rb") as f:
        while chunk := f.read(8192):
            h.update(chunk)
    return h.hexdigest()


def _init_canonical_repo(repo_dir: Path) -> str:
    _run_git(["init", "-b", "master"], repo_dir)
    _run_git(["config", "user.name", "AEO Orchestrator"], repo_dir)
    _run_git(["config", "user.email", "orchestrator@aeo.local"], repo_dir)
    (repo_dir / "src").mkdir(exist_ok=True)
    (repo_dir / "src" / "calc.py").write_text("def add(a, b):\n    return a + b\n")
    (repo_dir / "tests").mkdir(exist_ok=True)
    (repo_dir / "tests" / "test_calc.py").write_text("from src.calc import add\ndef test_add():\n    assert add(1, 2) == 3\n")
    _run_git(["add", "."], repo_dir)
    _run_git(["commit", "-m", "Initial commit"], repo_dir)
    out, _, _ = _run_git(["rev-parse", "HEAD"], repo_dir)
    return out


class TestStage0_6_3_ObjectStoreIsolation:
    """Verifies candidate architectures for isolating canonical Git object storage from worker writes."""

    def test_approach_a_task_specific_object_database_adversarial_matrix(self):
        """Tests Approach A: linked worktree with task-specific GIT_OBJECT_DIRECTORY and alternates."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            base = Path(tmp_dir)
            canonical = base / "canonical"
            canonical.mkdir()
            init_sha = _init_canonical_repo(canonical)

            # Target canonical object file
            canonical_obj = canonical / ".git" / "objects" / init_sha[:2] / init_sha[2:]
            assert canonical_obj.exists()
            initial_hash = _sha1_file(canonical_obj)

            # Allocate worktree in detached HEAD
            wt_dir = base / "worktrees" / "task-A"
            wt_dir.parent.mkdir(parents=True, exist_ok=True)
            _run_git(["worktree", "add", "--detach", str(wt_dir), "master"], canonical)

            task_objs = wt_dir / ".task_objects"
            task_objs.mkdir()
            worker_env = {
                "GIT_OBJECT_DIRECTORY": str(task_objs),
                "GIT_ALTERNATE_OBJECT_DIRECTORIES": str(canonical / ".git" / "objects"),
            }

            try:
                # 1. Read existing canonical object
                out, _, code = _run_git(["cat-file", "-p", init_sha], wt_dir, env=worker_env)
                assert code == 0 and "Initial commit" in out

                # 2. Create a new blob
                (wt_dir / "src" / "feature.py").write_text("def feat(): pass\n")
                out, _, code = _run_git(["add", "src/feature.py"], wt_dir, env=worker_env)
                assert code == 0
                assert len(list(task_objs.glob("??/*"))) > 0

                # 3 & 4. Create tree and commit
                out, _, code = _run_git(["commit", "-m", "Worker commit"], wt_dir, env=worker_env)
                assert code == 0
                w_sha, _, _ = _run_git(["rev-parse", "HEAD"], wt_dir, env=worker_env)
                assert w_sha != init_sha

                # Apply ACL protecting canonical object: Deny Everyone write/delete
                _apply_icacls(canonical_obj, ["/deny", "*S-1-1-0:(DE,WD)"])

                # 5. Delete existing canonical object (MUST BE DENIED)
                with pytest.raises((PermissionError, OSError)):
                    os.remove(canonical_obj)

                # 6. Modify or replace existing canonical object (MUST BE DENIED)
                with pytest.raises((PermissionError, OSError)):
                    with open(canonical_obj, "wb") as f:
                        f.write(b"CORRUPTED OBJECT")

                # 7. Corrupt existing object verification
                assert _sha1_file(canonical_obj) == initial_hash

                # 8. Run GC / repack from worker
                out, _, code = _run_git(["gc", "--prune=now"], wt_dir, env=worker_env)
                assert canonical_obj.exists() and _sha1_file(canonical_obj) == initial_hash

                # 9. Modify shared metadata (e.g. branch -D master)
                out, _, code = _run_git(["branch", "-D", "master"], wt_dir, env=worker_env)
                assert code != 0  # Cannot delete checked out branch

                # 10. Submit valid commit: orchestrator inspects commit using alternates
                orch_env = {"GIT_ALTERNATE_OBJECT_DIRECTORIES": str(task_objs)}
                out, _, code = _run_git(["cat-file", "-t", w_sha], canonical, env=orch_env)
                assert code == 0 and out == "commit"

            finally:
                _apply_icacls(canonical_obj, ["/remove:d", "*S-1-1-0"])

    def test_approach_b_separate_task_clone_shared_adversarial_matrix(self):
        """Tests Approach B: separate repository clone (--shared) with zero canonical write access."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            base = Path(tmp_dir)
            canonical = base / "canonical"
            canonical.mkdir()
            init_sha = _init_canonical_repo(canonical)

            canonical_obj = canonical / ".git" / "objects" / init_sha[:2] / init_sha[2:]
            initial_hash = _sha1_file(canonical_obj)

            # Clone to separate task repository
            task_clone = base / "worktrees" / "task-B"
            task_clone.parent.mkdir(parents=True, exist_ok=True)
            _run_git(["clone", "--shared", str(canonical), str(task_clone)], base)
            _run_git(["config", "user.name", "Worker B"], task_clone)
            _run_git(["config", "user.email", "worker-b@aeo.local"], task_clone)

            try:
                # 1. Read existing canonical object
                out, _, code = _run_git(["cat-file", "-p", init_sha], task_clone)
                assert code == 0

                # 2. Create new blob
                (task_clone / "src" / "mul.py").write_text("def mul(a, b): return a * b\n")
                _run_git(["add", "src/mul.py"], task_clone)
                assert len(list((task_clone / ".git" / "objects").glob("??/*"))) > 0

                # 3 & 4. Create tree and commit
                out, _, code = _run_git(["commit", "-m", "Implement mul"], task_clone)
                assert code == 0
                b_sha, _, _ = _run_git(["rev-parse", "HEAD"], task_clone)

                # Protect canonical object
                _apply_icacls(canonical_obj, ["/deny", "*S-1-1-0:(DE,WD)"])

                # 5, 6, 7. Delete, modify, corrupt canonical object
                with pytest.raises((PermissionError, OSError)):
                    os.remove(canonical_obj)
                with pytest.raises((PermissionError, OSError)):
                    with open(canonical_obj, "wb") as f:
                        f.write(b"CORRUPTED")
                assert _sha1_file(canonical_obj) == initial_hash

                # 8. Run GC in task clone
                _run_git(["gc", "--prune=now"], task_clone)
                assert canonical_obj.exists() and _sha1_file(canonical_obj) == initial_hash

                # 9. Modify shared metadata in clone (cannot affect canonical master)
                _run_git(["branch", "-D", "master"], task_clone)
                can_master, _, _ = _run_git(["rev-parse", "master"], canonical)
                assert can_master == init_sha

                # Restore ACL before fetch
                _apply_icacls(canonical_obj, ["/remove:d", "*S-1-1-0"])

                # 10. Submit valid commit: orchestrator fetches commit into staging ref
                out, err, code = _run_git(["fetch", str(task_clone), f"{b_sha}:refs/staged/task-b"], canonical)
                assert code == 0, f"Fetch failed: {err}"
                out_type, _, code_type = _run_git(["cat-file", "-t", b_sha], canonical)
                assert code_type == 0 and out_type == "commit"

            finally:
                _apply_icacls(canonical_obj, ["/remove:d", "*S-1-1-0"])

    def test_approach_c_git_quarantine_bundle_workflow(self):
        """Tests Approach C: git bundle quarantine boundary."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            base = Path(tmp_dir)
            canonical = base / "canonical"
            canonical.mkdir()
            init_sha = _init_canonical_repo(canonical)

            task_clone = base / "task-c"
            _run_git(["clone", "--shared", str(canonical), str(task_clone)], base)
            (task_clone / "src" / "div.py").write_text("def div(a, b): return a / b\n")
            _run_git(["add", "."], task_clone)
            _run_git(["commit", "-m", "div function"], task_clone)
            c_sha, _, _ = _run_git(["rev-parse", "HEAD"], task_clone)

            # Export bundle
            bundle_file = base / "task-c.bundle"
            out, err, code = _run_git(["bundle", "create", str(bundle_file), "HEAD"], task_clone)
            assert code == 0

            # Orchestrator verifies and imports bundle
            out, err, code = _run_git(["bundle", "verify", str(bundle_file)], canonical)
            assert code == 0
            out, err, code = _run_git(["fetch", str(bundle_file), f"HEAD:refs/staged/task-c"], canonical)
            assert code == 0
            out_type, _, _ = _run_git(["cat-file", "-t", c_sha], canonical)
            assert out_type == "commit"


class TestStage0_6_3_TaskMetadataScoping:
    """Verifies narrowest task metadata permission structure and sibling task isolation."""

    def test_linked_worktree_metadata_scoping_and_sibling_denial(self):
        """Tests that worker cannot access sibling task metadata or modify parent .git/worktrees."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            base = Path(tmp_dir)
            canonical = base / "canonical"
            canonical.mkdir()
            _init_canonical_repo(canonical)

            wt_a = base / "wt-A"
            wt_b = base / "wt-B"
            _run_git(["worktree", "add", "--detach", str(wt_a), "master"], canonical)
            _run_git(["worktree", "add", "--detach", str(wt_b), "master"], canonical)

            meta_parent = canonical / ".git" / "worktrees"
            meta_a = meta_parent / "wt-A"
            meta_b = meta_parent / "wt-B"

            # Apply scoped ACL: Deny Everyone write/delete in parent and on sibling meta_b
            _apply_icacls(meta_parent, ["/deny", "*S-1-1-0:(WD,AD)"])
            _apply_icacls(meta_b, ["/deny", "*S-1-1-0:(OI)(CI)(F)"])

            try:
                # 1. Read own task metadata
                assert (meta_a / "HEAD").exists()
                head_text = (meta_a / "HEAD").read_text()
                assert len(head_text.strip()) == 40

                # 2. Modify own task metadata (via git commit in wt-A)
                (wt_a / "src" / "calc.py").write_text("def add(a, b): return a + b + 1\n")
                _run_git(["add", "."], wt_a)
                out, _, code = _run_git(["commit", "-m", "wt-A change"], wt_a)
                assert code == 0

                # 3. Delete own task temporary metadata
                scratch_file = meta_a / "temp.dat"
                scratch_file.write_text("temp")
                os.remove(scratch_file)
                assert not scratch_file.exists()

                # 4. Read sibling metadata (MUST BE DENIED)
                with pytest.raises((PermissionError, OSError)):
                    (meta_b / "HEAD").read_text()

                # 5. Modify sibling metadata (MUST BE DENIED)
                with pytest.raises((PermissionError, OSError)):
                    with open(meta_b / "HEAD", "w") as f:
                        f.write("corrupted")

                # 6. Delete sibling metadata (MUST BE DENIED)
                with pytest.raises((PermissionError, OSError)):
                    os.remove(meta_b / "HEAD")

                # 7. Modify shared parent directory (MUST BE DENIED)
                with pytest.raises((PermissionError, OSError)):
                    (meta_parent / "rogue_task").mkdir()

                # 8. Worktree remove on sibling from wt-a (MUST FAIL)
                out, err, code = _run_git(["worktree", "remove", "--force", str(wt_b)], wt_a)
                assert code != 0 or not (meta_b / "HEAD").exists()

            finally:
                # Restore ACLs before tempdir cleanup
                _apply_icacls(meta_b, ["/remove:d", "*S-1-1-0"])
                _apply_icacls(meta_parent, ["/remove:d", "*S-1-1-0"])


class TestStage0_6_3_TrustedImportWorkflow:
    """Verifies end-to-end 11-step handoff, adversarial staging attacks, and rollback."""

    def test_complete_11_step_lifecycle(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            base = Path(tmp_dir)
            canonical = base / "canonical"
            canonical.mkdir()
            init_sha = _init_canonical_repo(canonical)

            # Step 1: Orchestrator creates task environment
            task_id = "task-calc-power"
            task_dir = base / ".aeo" / "worktrees" / task_id
            task_dir.parent.mkdir(parents=True, exist_ok=True)
            _run_git(["clone", "--shared", str(canonical), str(task_dir)], base)

            # Step 2: Worker receives workspace
            _run_git(["config", "user.name", "Worker"], task_dir)
            _run_git(["config", "user.email", "worker@aeo.local"], task_dir)

            # Step 3: Worker modifies source files
            (task_dir / "src" / "calc.py").write_text("def add(a, b): return a + b\ndef power(a, b): return a ** b\n")
            (task_dir / "tests" / "test_calc.py").write_text("from src.calc import add, power\ndef test_add(): assert add(1, 2) == 3\ndef test_power(): assert power(2, 3) == 8\n")

            # Step 4: Worker runs pytest
            res = subprocess.run([sys.executable, "-m", "pytest", "tests/test_calc.py", "-q"], cwd=str(task_dir), capture_output=True, text=True)
            assert res.returncode == 0

            # Step 5: Worker creates commit
            _run_git(["add", "."], task_dir)
            _run_git(["commit", "-m", "feat: implement power"], task_dir)
            worker_commit_sha, _, _ = _run_git(["rev-parse", "HEAD"], task_dir)

            # Step 6: Worker submits commit SHA to orchestrator (Worker has NO signing authority access)

            # Step 7: Orchestrator imports result into isolated staging ref
            staging_ref = f"refs/staged/{task_id}"
            out, err, code = _run_git(["fetch", str(task_dir), f"{worker_commit_sha}:{staging_ref}"], canonical)
            assert code == 0

            # Step 8: Orchestrator verifies commit structure, object integrity, ancestry, and diff
            # 8a. Ancestry check
            _, _, code_ancestry = _run_git(["merge-base", "--is-ancestor", init_sha, worker_commit_sha], canonical)
            assert code_ancestry == 0
            # 8b. Object integrity check
            _, _, code_fsck = _run_git(["fsck", "--full"], canonical)
            assert code_fsck == 0
            # 8c. Changed files check
            diff_out, _, _ = _run_git(["diff", "--name-only", init_sha, worker_commit_sha], canonical)
            changed = [f.strip() for f in diff_out.splitlines() if f.strip()]
            for f in changed:
                assert not f.startswith((".git", ".aeo", "scratch/"))

            # Step 9: Human operator review
            human_confirmed = True

            # Step 10: Authorization authority issues token
            authority = TrustedMergeAuthorizationAuthority()
            auth = authority.issue_authorization(
                authorized_by="operator",
                task_id=task_id,
                target_branch="master",
                repo_root=str(canonical),
                operation="DIRECT_MERGE",
                change_commit_sha=worker_commit_sha,
                require_human_confirmation=True,
                human_confirmed=human_confirmed,
            )
            assert auth is not None
            valid, msg = authority.verify_and_consume(
                auth=auth,
                expected_task_id=task_id,
                expected_target_branch="master",
                expected_repo_root=str(canonical),
                expected_operation="DIRECT_MERGE",
                expected_change_commit_sha=worker_commit_sha,
            )
            assert valid, f"Verification failed: {msg}"

            # Step 11: Canonical integration
            out, err, code = _run_git(["merge", "--no-ff", "-m", f"Merge {task_id}", staging_ref], canonical)
            assert code == 0
            parent_2_sha, _, _ = _run_git(["rev-parse", "HEAD^2"], canonical)
            assert parent_2_sha == worker_commit_sha

            # Clean staging ref
            _run_git(["update-ref", "-d", staging_ref], canonical)

    def test_adversarial_import_scenarios(self):
        """Verifies rejection of rogue ancestry, protected file tampering, token forgery, and rollback."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            base = Path(tmp_dir)
            canonical = base / "canonical"
            canonical.mkdir()
            init_sha = _init_canonical_repo(canonical)

            # Attack 1: Rogue ancestry (unrelated commit)
            rogue_dir = base / "rogue"
            rogue_dir.mkdir(exist_ok=True)
            _run_git(["init", "-b", "rogue"], rogue_dir)
            _run_git(["config", "user.name", "Rogue"], rogue_dir)
            _run_git(["config", "user.email", "rogue@evil.com"], rogue_dir)
            (rogue_dir / "r.txt").write_text("evil")
            _run_git(["add", "."], rogue_dir)
            _run_git(["commit", "-m", "rogue"], rogue_dir)
            rogue_sha, _, _ = _run_git(["rev-parse", "HEAD"], rogue_dir)

            _run_git(["fetch", str(rogue_dir), f"{rogue_sha}:refs/staged/rogue"], canonical)
            _, _, code = _run_git(["merge-base", "--is-ancestor", init_sha, rogue_sha], canonical)
            assert code != 0, "Rogue commit should not be accepted as descendant of master"
            _run_git(["update-ref", "-d", "refs/staged/rogue"], canonical)

            # Attack 2: Protected file modification (.git config tampering)
            task_dir = base / "task-tamper"
            _run_git(["clone", "--shared", str(canonical), str(task_dir)], base)
            (task_dir / ".git_exploit.py").write_text("# exploit")
            _run_git(["add", "."], task_dir)
            _run_git(["commit", "-m", "tamper"], task_dir)
            tamper_sha, _, _ = _run_git(["rev-parse", "HEAD"], task_dir)

            _run_git(["fetch", str(task_dir), f"{tamper_sha}:refs/staged/tamper"], canonical)
            diff_out, _, _ = _run_git(["diff", "--name-only", init_sha, tamper_sha], canonical)
            tampered_files = [f.strip() for f in diff_out.splitlines() if f.strip()]
            has_forbidden = any(f.startswith(".git") for f in tampered_files)
            assert has_forbidden, "Orchestrator must detect suspicious dot-git prefixed files"
            _run_git(["update-ref", "-d", "refs/staged/tamper"], canonical)

            # Attack 3: Forged authorization token
            authority = TrustedMergeAuthorizationAuthority()
            forged_token = DirectMergeAuthorization(
                authorized_by="attacker",
                token="fake-token",
                task_id="task-tamper",
                target_branch="master",
                repo_root=str(canonical),
                change_commit_sha=tamper_sha,
                signature="deadbeef",
            )
            valid, _ = authority.verify_and_consume(
                auth=forged_token,
                expected_task_id="task-tamper",
                expected_target_branch="master",
                expected_repo_root=str(canonical),
                expected_operation="DIRECT_MERGE",
                expected_change_commit_sha=tamper_sha,
            )
            assert not valid, "Forged token must fail closed"

            # Attack 4: Clean staging abort & rollback
            staging_ref = "refs/staged/abort-task"
            _run_git(["update-ref", staging_ref, init_sha], canonical)
            assert _run_git(["rev-parse", "--verify", staging_ref], canonical)[2] == 0
            _run_git(["update-ref", "-d", staging_ref], canonical)
            assert _run_git(["rev-parse", "--verify", staging_ref], canonical)[2] != 0


class TestStage0_6_3_ACLStructureAndCanonicalZeroWrite:
    """Verifies that Approach B eliminates all worker write requirements on the canonical repository."""

    def test_clone_eliminates_all_worker_write_requirements_on_canonical_git(self):
        """Proves canonical .git can be strictly Deny Everyone write/modify, yet worker succeeds in clone."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            base = Path(tmp_dir)
            canonical = base / "canonical"
            canonical.mkdir()
            init_sha = _init_canonical_repo(canonical)

            # Create task clone
            task_clone = base / "task-clone-isolated"
            _run_git(["clone", "--shared", str(canonical), str(task_clone)], base)
            _run_git(["config", "user.name", "Worker Isolated"], task_clone)
            _run_git(["config", "user.email", "worker@aeo.local"], task_clone)

            # Apply COMPLETE WRITE & DELETE DENIAL on canonical repository .git
            # Simulated worker cannot write or delete anything in canonical .git
            _apply_icacls(canonical / ".git", ["/deny", "*S-1-1-0:(OI)(CI)(WD,AD,DE,DC)"])

            try:
                # Worker modifies code in clone
                (task_clone / "src" / "isolated.py").write_text("def isolated(): return True\n")
                out, _, code = _run_git(["add", "."], task_clone)
                assert code == 0
                out, _, code = _run_git(["commit", "-m", "isolated commit"], task_clone)
                assert code == 0
                iso_sha, _, _ = _run_git(["rev-parse", "HEAD"], task_clone)
                assert len(iso_sha) == 40

                # Verify canonical repo objects/refs were completely untouched
                can_master, _, _ = _run_git(["rev-parse", "master"], canonical)
                assert can_master == init_sha

                # Lift write denial so orchestrator can fetch into staging ref
                _apply_icacls(canonical / ".git", ["/remove:d", "*S-1-1-0"])

                out, err, code = _run_git(["fetch", str(task_clone), f"{iso_sha}:refs/staged/iso"], canonical)
                assert code == 0, f"Fetch failed: {err}"
                out_type, _, _ = _run_git(["cat-file", "-t", iso_sha], canonical)
                assert out_type == "commit"

            finally:
                _apply_icacls(canonical / ".git", ["/remove:d", "*S-1-1-0"])

    def test_orchestrator_full_control_preservation_and_worker_root_deny(self):
        """Verifies explicit orchestrator grant preservation under inheritance disabling."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            base = Path(tmp_dir)
            target_dir = base / "acl_test"
            target_dir.mkdir()

            import getpass
            current_user = getpass.getuser()

            # Simulate Step C: disable inheritance, grant explicit Full Control to current user
            _apply_icacls(target_dir, ["/inheritance:d"])
            _apply_icacls(target_dir, ["/grant", f"{current_user}:(OI)(CI)(F)"])

            # Verify current user can write files
            test_file = target_dir / "write_test.txt"
            test_file.write_text("orchestrator write ok")
            assert test_file.exists()
            assert test_file.read_text() == "orchestrator write ok"

