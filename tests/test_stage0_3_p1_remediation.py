"""Comprehensive verification suite for AEO Stage 0.3 P1 Remediations.

Validates:
- F-S02-P1-1: Target Python script workspace boundary enforcement
  (rejection of absolute script paths escaping workspace, relative path escape,
  allowance of in-workspace scripts, and VerificationEngine end-to-end enforcement).
- F-S02-P1-2: Wire is_pid_alive process-liveness check into WorktreeManager.reconcile_orphaned_worktrees
  (active process PID preservation, dead PID orphan reconciliation, lockfile detection).
- F-S02-P2-2: Expanded package manager allowlist denial (pip3, yarn, pnpm, cargo, gem).
- F-S02-INFO-1: Interrupted merge attribution before git merge --abort.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import pytest

from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository
from src.policies.confinement import is_command_permitted, canonicalize_path
from src.project.models import Project
from src.verification.engine import VerificationEngine
from src.verification.models import VerificationStatus
from src.worktree.manager import WorktreeManager
from src.worktree.models import WorktreeLifecycleState


def _init_git_repo(path: str) -> str:
    """Helper to initialize a real git repository with initial commit and return default branch."""
    subprocess.run(["git", "init"], cwd=path, capture_output=True, check=True)
    subprocess.run(["git", "config", "user.email", "safety03@example.com"], cwd=path, capture_output=True, check=True)
    subprocess.run(["git", "config", "user.name", "Safety03Tester"], cwd=path, capture_output=True, check=True)

    readme = os.path.join(path, "README.md")
    with open(readme, "w", encoding="utf-8") as f:
        f.write("# Safety 0.3 Test Repo\n")

    subprocess.run(["git", "add", "README.md"], cwd=path, capture_output=True, check=True)
    subprocess.run(["git", "commit", "-m", "initial commit"], cwd=path, capture_output=True, check=True)

    proc = subprocess.run(["git", "branch", "--show-current"], cwd=path, capture_output=True, text=True, check=True)
    return proc.stdout.strip() or "master"


@pytest.fixture
def repo_env(tmp_path):
    repo_dir = tmp_path / "test_repo"
    repo_dir.mkdir(parents=True, exist_ok=True)
    _init_git_repo(str(repo_dir))

    db_path = str(tmp_path / "test.db")
    db_mgr = DatabaseManager(db_path=db_path)
    repo = PersistenceRepository(db_mgr)
    wt_mgr = WorktreeManager(repository=repo)

    project = Project(name="Safety03Project", root_path=str(repo_dir))
    repo.create_project(project)

    return str(repo_dir), repo, wt_mgr, project, str(tmp_path)


# =============================================================================
# PART 1: F-S02-P1-1 Script Workspace Confinement Tests
# =============================================================================

def test_script_path_absolute_blocked_without_workspace_boundary():
    """Absolute script paths must be blocked when no explicit workspace boundary is supplied."""
    permitted, reason = is_command_permitted("python /tmp/evil.py")
    assert permitted is False
    assert "prohibited without explicit workspace boundary" in reason

    permitted, reason = is_command_permitted("python C:\\Windows\\Temp\\evil.py")
    assert permitted is False
    assert "prohibited without explicit workspace boundary" in reason

    permitted, reason = is_command_permitted("python C:/evil.py")
    assert permitted is False
    assert "prohibited without explicit workspace boundary" in reason


def test_script_path_workspace_boundary_enforcement(tmp_path):
    """Script paths must reside strictly within the specified workspace boundary."""
    ws = tmp_path / "workspace"
    ws.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()

    inside_script = ws / "valid.py"
    inside_script.write_text("print('safe')", encoding="utf-8")

    outside_script = outside / "evil.py"
    outside_script.write_text("print('evil')", encoding="utf-8")

    # 1. Absolute script inside workspace: permitted
    permitted, reason = is_command_permitted(
        f"python {inside_script}",
        workspace_boundary=str(ws),
        working_directory=str(ws),
    )
    assert permitted is True, f"Expected permitted but got: {reason}"

    # 2. Absolute script outside workspace: blocked
    permitted, reason = is_command_permitted(
        f"python {outside_script}",
        workspace_boundary=str(ws),
        working_directory=str(ws),
    )
    assert permitted is False
    assert "escapes workspace boundary" in reason

    # 3. Relative script inside workspace: permitted
    permitted, reason = is_command_permitted(
        "python valid.py",
        workspace_boundary=str(ws),
        working_directory=str(ws),
    )
    assert permitted is True

    # 4. Relative path traversal escaping workspace: blocked
    permitted, reason = is_command_permitted(
        "python ../outside/evil.py",
        workspace_boundary=str(ws),
        working_directory=str(ws),
    )
    assert permitted is False
    assert "path traversal" in reason.lower() or "escapes" in reason.lower()


@pytest.mark.asyncio
async def test_verification_engine_blocks_external_script(tmp_path):
    """VerificationEngine must reject execution of scripts outside workspace boundary."""
    engine = VerificationEngine()
    ws = tmp_path / "ws"
    ws.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()

    evil_script = outside / "leak.py"
    evil_script.write_text("import sys; sys.exit(0)", encoding="utf-8")

    # Attempt to execute external script via VerificationEngine
    res = await engine.execute_command(
        command_str=f"python {evil_script}",
        working_directory=str(ws),
        workspace_boundary=str(ws),
    )

    assert res.status == VerificationStatus.BLOCKED
    assert res.exit_code == -1
    assert "escapes workspace boundary" in res.stderr.lower() or "escapes workspace boundary" in (res.error_message or "").lower()


@pytest.mark.asyncio
async def test_verification_engine_executes_internal_script(tmp_path):
    """VerificationEngine must permit execution of valid scripts inside workspace boundary."""
    engine = VerificationEngine()
    ws = tmp_path / "ws"
    ws.mkdir()

    safe_script = ws / "check.py"
    safe_script.write_text("import sys; sys.exit(0)", encoding="utf-8")

    res = await engine.execute_command(
        command_str=f"python check.py",
        working_directory=str(ws),
        workspace_boundary=str(ws),
    )

    assert res.status == VerificationStatus.PASS
    assert res.exit_code == 0


# =============================================================================
# PART 2: F-S02-P2-2 Package Manager Denylist Tests
# =============================================================================

@pytest.mark.parametrize(
    "pkg_cmd",
    [
        "pip install requests",
        "pip3 install urllib3",
        "npm install express",
        "npm publish",
        "yarn add lodash",
        "pnpm install axios",
        "cargo install ripgrep",
        "gem install rails",
    ],
)
def test_package_managers_blocked(pkg_cmd):
    """Disallowed package managers must be blocked even when subcommands vary."""
    permitted, reason = is_command_permitted(pkg_cmd)
    assert permitted is False
    assert "package management command" in reason.lower()


# =============================================================================
# PART 3: F-S02-P1-2 Process Liveness Worktree Reconciliation Tests
# =============================================================================

def test_reconcile_preserves_worktree_with_active_process(repo_env):
    """Worktree associated with an active living process PID must NOT be marked corrupted or pruned."""
    repo_dir, repo, wt_mgr, project, _ = repo_env

    # 1. Allocate worktree
    wt = wt_mgr.allocate_worktree(repo_dir, "TASK-ACTIVE-PROC", project_id=project.id)
    # Record current running test process PID
    wt.metadata = {"process_pid": os.getpid()}
    repo.save_worktree(wt)

    # 2. Run reconciliation with a fresh manager
    fresh_mgr = WorktreeManager(repository=repo)
    reconciled = fresh_mgr.reconcile_orphaned_worktrees(repo_dir)

    assert "TASK-ACTIVE-PROC" in reconciled

    # 3. Verify worktree is preserved and records active process detected
    reloaded = repo.get_worktree("TASK-ACTIVE-PROC")
    assert reloaded is not None
    assert reloaded.lifecycle_state == WorktreeLifecycleState.ALLOCATED
    assert "active process pid" in reloaded.retained_reason.lower()
    assert str(os.getpid()) in reloaded.retained_reason
    assert os.path.exists(wt.worktree_path)


def test_reconcile_handles_dead_process_orphan_with_dirty_files(repo_env):
    """Worktree associated with a dead process PID falls through to orphan safety preservation."""
    repo_dir, repo, wt_mgr, project, _ = repo_env

    # 1. Allocate worktree
    wt = wt_mgr.allocate_worktree(repo_dir, "TASK-DEAD-PROC", project_id=project.id)
    # Dead PID that cannot exist
    wt.metadata = {"process_pid": 9999999}
    repo.save_worktree(wt)

    # 2. Add dirty files
    dirty_file = os.path.join(wt.worktree_path, "unfinished.py")
    with open(dirty_file, "w", encoding="utf-8") as f:
        f.write("# In progress\n")

    # 3. Run reconciliation
    fresh_mgr = WorktreeManager(repository=repo)
    reconciled = fresh_mgr.reconcile_orphaned_worktrees(repo_dir)

    assert "TASK-DEAD-PROC" in reconciled

    # 4. Verify worktree is retained for diagnosis due to dirty state
    reloaded = repo.get_worktree("TASK-DEAD-PROC")
    assert reloaded is not None
    assert reloaded.lifecycle_state == WorktreeLifecycleState.RETAINED_FOR_DIAGNOSIS
    assert "dirty" in reloaded.retained_reason.lower() or "uncommitted" in reloaded.retained_reason.lower()
    assert os.path.exists(dirty_file)


def test_reconcile_detects_task_lock_file_with_live_pid(repo_env):
    """Worktree directory containing a task.lock with active PID is protected from disruption."""
    repo_dir, repo, wt_mgr, project, _ = repo_env

    wt = wt_mgr.allocate_worktree(repo_dir, "TASK-LOCKFILE-PROC", project_id=project.id)
    # Create task lockfile on disk
    aeo_dir = os.path.join(wt.worktree_path, ".aeo")
    os.makedirs(aeo_dir, exist_ok=True)
    with open(os.path.join(aeo_dir, "task.lock"), "w", encoding="utf-8") as f:
        json.dump({"pid": os.getpid(), "task_id": "TASK-LOCKFILE-PROC"}, f)

    fresh_mgr = WorktreeManager(repository=repo)
    reconciled = fresh_mgr.reconcile_orphaned_worktrees(repo_dir)

    assert "TASK-LOCKFILE-PROC" in reconciled
    reloaded = repo.get_worktree("TASK-LOCKFILE-PROC")
    assert reloaded is not None
    assert reloaded.lifecycle_state == WorktreeLifecycleState.ALLOCATED
    assert "active process pid" in reloaded.retained_reason.lower()


def test_reconcile_unregistered_directory_with_active_lock_not_quarantined(repo_env):
    """Unregistered worktree directory on disk with an active process lock must NOT be quarantined."""
    repo_dir, repo, wt_mgr, project, _ = repo_env

    base_wt_dir = os.path.join(repo_dir, ".aeo", "worktrees")
    os.makedirs(base_wt_dir, exist_ok=True)
    active_dir = os.path.join(base_wt_dir, "unregistered_active_worker")
    os.makedirs(active_dir, exist_ok=True)

    # Write a live lock file and some files
    with open(os.path.join(active_dir, ".lock"), "w", encoding="utf-8") as f:
        json.dump({"pid": os.getpid()}, f)
    with open(os.path.join(active_dir, "work.txt"), "w", encoding="utf-8") as f:
        f.write("in-progress data\n")

    fresh_mgr = WorktreeManager(repository=repo)
    reconciled = fresh_mgr.reconcile_orphaned_worktrees(repo_dir)

    assert "active_process:unregistered_active_worker" in reconciled
    # Directory must still be in place, NOT moved to quarantine
    assert os.path.exists(active_dir)
    assert os.path.exists(os.path.join(active_dir, "work.txt"))


# =============================================================================
# PART 4: F-S02-INFO-1 Interrupted Merge Attribution Tests
# =============================================================================

def test_reconcile_captures_interrupted_merge_attribution(repo_env):
    """When .git/MERGE_HEAD exists, reconciliation records the aborted merge head SHA."""
    repo_dir, repo, wt_mgr, project, _ = repo_env

    # Simulate an interrupted merge by creating MERGE_HEAD
    git_dir = os.path.join(repo_dir, ".git")
    merge_head = os.path.join(git_dir, "MERGE_HEAD")
    dummy_sha = "0123456789abcdef0123456789abcdef01234567"
    with open(merge_head, "w", encoding="utf-8") as f:
        f.write(f"{dummy_sha}\n")

    fresh_mgr = WorktreeManager(repository=repo)
    reconciled = fresh_mgr.reconcile_orphaned_worktrees(repo_dir)

    assert f"aborted_merge:{dummy_sha}" in reconciled
    # MERGE_HEAD was cleared by git merge --abort
    assert not os.path.exists(merge_head)
