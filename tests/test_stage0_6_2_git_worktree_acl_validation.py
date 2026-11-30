"""Stage 0.6.2 — Git Worktree & NTFS ACL Pre-Provisioning Validation Test Suite.

Validates the Detached HEAD Git architecture, NTFS ACL inheritance, orchestrator
access preservation, sibling task isolation, and rollback non-destruction in
disposable temporary environments.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import pytest

from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository
from src.project.models import Project
from src.worktree.authority import TrustedMergeAuthorizationAuthority
from src.worktree.manager import WorktreeManager
from src.worktree.models import IntegrationPolicy
from src.policies.acl_manager import (
    check_path_acl_denial,
    check_path_acl_grant,
    check_inheritance_disabled,
    run_icacls_inspect,
)


def _run_git(cwd: str, args: list[str]) -> tuple[int, str, str]:
    env = os.environ.copy()
    env["GIT_AUTHOR_NAME"] = "AEO Test"
    env["GIT_AUTHOR_EMAIL"] = "test@aeo.local"
    env["GIT_COMMITTER_NAME"] = "AEO Test"
    env["GIT_COMMITTER_EMAIL"] = "test@aeo.local"
    proc = subprocess.run(["git"] + args, cwd=cwd, capture_output=True, text=True, env=env)
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


def _init_disposable_repo(path: str) -> str:
    """Initializes a disposable git repo with an initial commit on master."""
    _run_git(path, ["init", "-b", "master"])
    _run_git(path, ["config", "user.name", "Orchestrator"])
    _run_git(path, ["config", "user.email", "orch@aeo.local"])
    readme = os.path.join(path, "README.md")
    with open(readme, "w", encoding="utf-8") as f:
        f.write("# Baseline Repo\n")
    _run_git(path, ["add", "README.md"])
    _run_git(path, ["commit", "-m", "Initial commit"])
    _, sha, _ = _run_git(path, ["rev-parse", "HEAD"])
    return sha


class TestStage0_6_2_GitWorktreeAndACLValidation:
    """Disposable environment validation for Stage 0.6.2."""

    def test_detached_head_commit_behavior(self, tmp_path):
        """1. Verifies detached HEAD worktree creation, commit, and that .git/refs/ is untouched."""
        repo_dir = str(tmp_path / "repo")
        os.makedirs(repo_dir)
        master_sha = _init_disposable_repo(repo_dir)

        wt_dir = str(tmp_path / "wt_detached")
        rc, _, err = _run_git(repo_dir, ["worktree", "add", "--detach", wt_dir, "master"])
        assert rc == 0, f"worktree add failed: {err}"

        # Verify detached HEAD
        rc, head_ref, _ = _run_git(wt_dir, ["rev-parse", "--abbrev-ref", "HEAD"])
        assert head_ref == "HEAD"

        # Worker creates a commit
        with open(os.path.join(wt_dir, "task.py"), "w", encoding="utf-8") as f:
            f.write("def run(): return True\n")
        _run_git(wt_dir, ["add", "task.py"])
        rc, _, _ = _run_git(wt_dir, ["commit", "-m", "Detached task commit"])
        assert rc == 0

        rc, task_sha, _ = _run_git(wt_dir, ["rev-parse", "HEAD"])
        assert task_sha != master_sha

        # Verify .git/refs/heads/ contains ONLY master
        refs_heads_dir = os.path.join(repo_dir, ".git", "refs", "heads")
        heads_entries = os.listdir(refs_heads_dir)
        assert heads_entries == ["master"], f"Unexpected refs created: {heads_entries}"

        # Verify master ref was not mutated
        rc, current_master, _ = _run_git(repo_dir, ["rev-parse", "master"])
        assert current_master == master_sha

        # Verify HEAD file in worktree metadata directly holds commit hash
        wt_meta_head = os.path.join(repo_dir, ".git", "worktrees", os.path.basename(wt_dir), "HEAD")
        with open(wt_meta_head, "r", encoding="utf-8") as f:
            assert f.read().strip() == task_sha

    def test_isolated_task_reference_behavior_and_limitations(self, tmp_path):
        """2. Verifies that branch-based approach requires writing to .git/refs/heads/."""
        repo_dir = str(tmp_path / "repo_branch")
        os.makedirs(repo_dir)
        master_sha = _init_disposable_repo(repo_dir)

        wt_dir = str(tmp_path / "wt_branch")
        rc, _, err = _run_git(repo_dir, ["worktree", "add", "-b", "aeo/task-001", wt_dir, "master"])
        assert rc == 0

        # Worker creates a commit
        with open(os.path.join(wt_dir, "task.py"), "w", encoding="utf-8") as f:
            f.write("def solve(): return 42\n")
        _run_git(wt_dir, ["add", "task.py"])
        _run_git(wt_dir, ["commit", "-m", "Branch task commit"])

        # Under branch approach, .git/refs/heads/aeo/task-001 was created and modified
        task_ref_path = os.path.join(repo_dir, ".git", "refs", "heads", "aeo", "task-001")
        assert os.path.exists(task_ref_path), "Branch ref was expected under .git/refs/heads/"
        with open(task_ref_path, "r", encoding="utf-8") as f:
            branch_sha = f.read().strip()

        rc, wt_head, _ = _run_git(wt_dir, ["rev-parse", "HEAD"])
        assert branch_sha == wt_head

    def test_worker_commit_creation_and_primary_inspection(self, tmp_path):
        """3 & 6. Verifies worker creates valid commit that primary repo can inspect by SHA."""
        repo_dir = str(tmp_path / "repo_inspect")
        os.makedirs(repo_dir)
        master_sha = _init_disposable_repo(repo_dir)

        wt_dir = str(tmp_path / "wt_inspect")
        _run_git(repo_dir, ["worktree", "add", "--detach", wt_dir, "master"])

        with open(os.path.join(wt_dir, "feature.txt"), "w", encoding="utf-8") as f:
            f.write("New feature\n")
        _run_git(wt_dir, ["add", "feature.txt"])
        _run_git(wt_dir, ["commit", "-m", "Add feature"])

        rc, commit_sha, _ = _run_git(wt_dir, ["rev-parse", "HEAD"])
        assert rc == 0

        # Primary repo inspects by SHA
        rc, log_out, _ = _run_git(repo_dir, ["log", "-n", "1", commit_sha, "--oneline"])
        assert rc == 0
        assert "Add feature" in log_out

        rc, show_out, _ = _run_git(repo_dir, ["show", "--stat", commit_sha])
        assert rc == 0
        assert "feature.txt" in show_out

    def test_shared_target_branch_protection(self, tmp_path):
        """4. Verifies worker commits cannot update or overwrite the primary master branch."""
        repo_dir = str(tmp_path / "repo_prot")
        os.makedirs(repo_dir)
        master_sha = _init_disposable_repo(repo_dir)

        wt_dir = str(tmp_path / "wt_prot")
        _run_git(repo_dir, ["worktree", "add", "--detach", wt_dir, "master"])

        for i in range(3):
            with open(os.path.join(wt_dir, f"file_{i}.txt"), "w", encoding="utf-8") as f:
                f.write(f"Content {i}\n")
            _run_git(wt_dir, ["add", f"file_{i}.txt"])
            _run_git(wt_dir, ["commit", "-m", f"Commit {i}"])

        # Master branch remains at initial SHA
        rc, current_master, _ = _run_git(repo_dir, ["rev-parse", "master"])
        assert current_master == master_sha

    def test_sibling_task_worktree_isolation(self, tmp_path):
        """5. Verifies sibling task worktrees remain clean and isolated."""
        repo_dir = str(tmp_path / "repo_sibling")
        os.makedirs(repo_dir)
        master_sha = _init_disposable_repo(repo_dir)

        wt_a = str(tmp_path / "wt_a")
        wt_b = str(tmp_path / "wt_b")
        _run_git(repo_dir, ["worktree", "add", "--detach", wt_a, "master"])
        _run_git(repo_dir, ["worktree", "add", "--detach", wt_b, "master"])

        # Write to wt_a
        with open(os.path.join(wt_a, "task_a.txt"), "w", encoding="utf-8") as f:
            f.write("Task A data\n")
        _run_git(wt_a, ["add", "task_a.txt"])
        _run_git(wt_a, ["commit", "-m", "Task A done"])

        # Check wt_b
        rc, status_b, _ = _run_git(wt_b, ["status", "--porcelain"])
        assert status_b == ""
        assert not os.path.exists(os.path.join(wt_b, "task_a.txt"))

    def test_exact_acl_inheritance_sequence_and_root_deny(self, tmp_path):
        """7 & 9. Verifies /inheritance:d isolates child worktree from parent Deny ACE."""
        if sys.platform != "win32":
            pytest.skip("NTFS ACL tests require Windows NT")

        parent_dir = str(tmp_path / "parent_repo")
        child_dir = str(tmp_path / "parent_repo" / ".aeo" / "worktrees")
        os.makedirs(child_dir, exist_ok=True)

        test_user = "Guest"

        # Step 1: Break inheritance on child
        subprocess.run(["icacls", child_dir, "/inheritance:d", "/Q"], check=True)
        assert check_inheritance_disabled(child_dir) is True

        # Step 2: Grant Modify to test_user on child
        subprocess.run(["icacls", child_dir, "/grant", f"{test_user}:(OI)(CI)(M)", "/Q"], check=True)
        assert check_path_acl_grant(child_dir, test_user, "m") is True

        # Step 3: Apply Deny Write to parent
        subprocess.run(["icacls", parent_dir, "/deny", f"{test_user}:(OI)(CI)(W,D)", "/Q"], check=True)
        assert check_path_acl_denial(parent_dir, test_user) is True

        # Step 4: Verify child STILL retains grant and has NOT inherited parent Deny
        child_acl = run_icacls_inspect(child_dir)
        assert "(deny)" not in child_acl.lower()
        assert check_path_acl_grant(child_dir, test_user, "m") is True

    def test_orchestrator_access_preservation_after_git_acl_hardening(self, tmp_path):
        """8. Proves that remediated Step C preserves orchestrator write access on .git."""
        if sys.platform != "win32":
            pytest.skip("NTFS ACL tests require Windows NT")

        repo_dir = str(tmp_path / "repo_acl_orch")
        os.makedirs(repo_dir)
        _init_disposable_repo(repo_dir)

        git_dir = os.path.join(repo_dir, ".git")
        whoami = subprocess.run(["whoami"], capture_output=True, text=True, check=True).stdout.strip()

        # Remediated Step C:
        # Break inheritance, grant orchestrator Full Control, remove Authenticated Users
        subprocess.run(["icacls", git_dir, "/inheritance:d", "/Q"], check=True)
        subprocess.run(["icacls", git_dir, "/grant", f"{whoami}:(OI)(CI)(F)", "/Q"], check=True)
        subprocess.run(["icacls", git_dir, "/remove", "NT AUTHORITY\\Authenticated Users", "/Q"], check=False)

        # Verify orchestrator can still commit cleanly
        test_file = os.path.join(repo_dir, "orch_test.txt")
        with open(test_file, "w", encoding="utf-8") as f:
            f.write("Orchestrator write test\n")
        _run_git(repo_dir, ["add", "orch_test.txt"])
        rc, _, err = _run_git(repo_dir, ["commit", "-m", "Orchestrator write test"])
        assert rc == 0, f"Orchestrator write failed under remediated ACL: {err}"

    def test_complete_worktree_manager_lifecycle_with_authorization(self, tmp_path):
        """10. End-to-end integration through WorktreeManager and TrustedMergeAuthorizationAuthority."""
        repo_dir = str(tmp_path / "repo_e2e")
        os.makedirs(repo_dir)
        baseline_sha = _init_disposable_repo(repo_dir)

        db_path = str(tmp_path / "aeo.db")
        db_mgr = DatabaseManager(db_path)
        repo = PersistenceRepository(db_mgr)
        proj = Project(id="proj-e2e", name="E2E Project", root_path=repo_dir)
        repo.create_project(proj)

        authority = TrustedMergeAuthorizationAuthority(repo_root=repo_dir, ephemeral=True)
        mgr = WorktreeManager(
            repository=repo,
            authorization_authority=authority,
            require_direct_merge_authorization=True,
        )

        task_id = "task-feature-x"
        meta = mgr.allocate_worktree(repo_dir, task_id, project_id=proj.id)
        assert os.path.exists(meta.worktree_path)

        # Worker creates commit in worktree
        task_code = os.path.join(meta.worktree_path, "feature.py")
        with open(task_code, "w", encoding="utf-8") as f:
            f.write("def feature(): return 'OK'\n")
        _run_git(meta.worktree_path, ["add", "feature.py"])
        _run_git(meta.worktree_path, ["commit", "-m", "Implement feature X"])

        rc, worker_sha, _ = _run_git(meta.worktree_path, ["rev-parse", "HEAD"])
        assert rc == 0

        # Orchestrator issues authorization token for worker_sha
        auth_token = authority.issue_authorization(
            authorized_by="security_officer_bob",
            task_id=task_id,
            target_branch="master",
            repo_root=repo_dir,
            change_commit_sha=worker_sha,
            human_confirmed=True,
        )
        assert auth_token is not None

        # Direct merge integration
        res = mgr.integrate_task(
            repo_path=repo_dir,
            task_id=task_id,
            target_branch="master",
            policy=IntegrationPolicy.DIRECT_MERGE,
            authorization=auth_token,
        )
        assert res.success is True
        assert res.integration_status == "INTEGRATED"

        # Verify merged content in master
        with open(os.path.join(repo_dir, "feature.py"), "r", encoding="utf-8") as f:
            assert "def feature(): return 'OK'" in f.read()

        db_mgr.close()
