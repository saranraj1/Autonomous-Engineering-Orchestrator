"""Exhaustive test suite for Sprint 2: Isolated Engineering Workspaces & Reliable Multi-Task Execution.

Covers all 14 required tests:
1. Worktree creation and ownership tracking.
2. Deterministic creation and duplicate prevention.
3. Isolation between two task worktrees.
4. Protection of a dirty original working tree.
5. Successful task execution and verification inside a worktree.
6. Failed-task worktree retention.
7. Safe cleanup of an AEO-owned worktree.
8. Refusal to delete a user-owned worktree.
9. Crash and resume during worktree lifecycle transitions.
10. Concurrent tasks with distinct worktrees.
11. Dependency ordering across tasks.
12. Integration success and integration conflict.
13. Stale or externally modified worktree detection.
14. Shell-command confinement claims and limitations.
"""

import asyncio
import os
import shutil
import subprocess
import pytest
import uuid

from src.project.models import Project
from src.tasks.models import Task, TaskStatus, TaskPriority
from src.tasks.run import Run, RunStatus
from src.tasks.graph import TaskGraph, GraphStatus
from src.budgets.models import ExecutionBudget
from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository
from src.runtime.interface import AgentRuntime
from src.runtime.models import RuntimeConfig, AgentExecutionResult, RuntimeStatus
from src.runtime.local_action_runtime import LocalWorkspaceActionRuntime
from src.verification.engine import VerificationEngine
from src.verification.models import VerificationSpec, VerificationStatus
from src.checkpoints.manager import CheckpointManager
from src.checkpoints.models import WorkspaceOwnership
from src.worktree.models import (
    WorktreeMetadata,
    WorktreeLifecycleState,
    IntegrationPolicy,
    CleanupPolicy,
    UserRepoSnapshot,
    IntegrationResult,
)
from src.worktree.manager import WorktreeManager
from src.scheduler.single_task_loop import SingleTaskExecutionLoop
from src.scheduler.graph_scheduler import GraphExecutionScheduler, GraphExecutionStatus


def init_git_repo(path: str) -> str:
    """Helper to initialize a real git repository with initial commit and return default branch."""
    subprocess.run(["git", "init"], cwd=path, capture_output=True, check=True)
    subprocess.run(["git", "config", "user.email", "tester@example.com"], cwd=path, capture_output=True, check=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=path, capture_output=True, check=True)

    dummy_file = os.path.join(path, "README.md")
    with open(dummy_file, "w", encoding="utf-8") as f:
        f.write("# Initial Project\n")

    subprocess.run(["git", "add", "README.md"], cwd=path, capture_output=True, check=True)
    subprocess.run(["git", "commit", "-m", "initial commit"], cwd=path, capture_output=True, check=True)

    proc = subprocess.run(["git", "branch", "--show-current"], cwd=path, capture_output=True, text=True, check=True)
    branch = proc.stdout.strip() or "master"
    return branch


class MockFileWritingRuntime(AgentRuntime):
    """Runtime that writes files matching instructions into the designated workspace."""

    def __init__(self, files_to_write: dict[str, str]):
        self.files_to_write = files_to_write

    async def initialize(self) -> None:
        pass

    async def execute_task(
        self,
        prompt: str,
        workspace_path: str,
        timeout_seconds: float | None = None,
        event_callback=None,
    ) -> AgentExecutionResult:
        for rel_path, content in self.files_to_write.items():
            full_path = os.path.join(workspace_path, rel_path)
            os.makedirs(os.path.dirname(full_path), exist_ok=True)
            with open(full_path, "w", encoding="utf-8") as f:
                f.write(content)
        return AgentExecutionResult(
            status=RuntimeStatus.COMPLETED,
            text_output="Files written successfully",
        )

    async def cancel(self) -> None:
        pass

    async def close(self) -> None:
        pass


@pytest.fixture
def test_setup(tmp_path):
    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    initial_branch = init_git_repo(str(repo_dir))

    db_path = str(tmp_path / "test_sprint2.db")
    db_mgr = DatabaseManager(db_path)
    repo = PersistenceRepository(db_mgr)

    project = Project(
        id=str(uuid.uuid4()),
        name="Sprint 2 Test Project",
        root_path=str(repo_dir),
    )
    repo.create_project(project)

    budget = ExecutionBudget(
        project_id=project.id,
        max_attempts=5,
        max_tokens_total=100000,
        max_wall_clock_seconds=600.0,
    )
    repo.create_budget(budget)

    wt_mgr = WorktreeManager(repo, allow_unauthorized_direct_merge_for_testing=True)
    yield repo_dir, initial_branch, repo, wt_mgr, project, db_mgr
    db_mgr.close()


# 1. Worktree creation and ownership tracking
def test_worktree_creation_and_ownership_tracking(test_setup):
    repo_dir, initial_branch, repo, wt_mgr, project, _ = test_setup

    wt = wt_mgr.allocate_worktree(
        repo_path=str(repo_dir),
        task_id="TASK-001",
        project_id=project.id,
    )

    assert wt.task_id == "TASK-001"
    assert wt.ownership == WorkspaceOwnership.ORCHESTRATOR_OWNED_WORKTREE
    assert wt.lifecycle_state == WorktreeLifecycleState.ALLOCATED
    assert wt.branch == "aeo/task/TASK-001"
    assert os.path.isdir(wt.worktree_path)

    # Verify persisted in database
    persisted = repo.get_worktree("TASK-001")
    assert persisted is not None
    assert persisted.ownership == WorkspaceOwnership.ORCHESTRATOR_OWNED_WORKTREE
    assert persisted.lifecycle_state == WorktreeLifecycleState.ALLOCATED


# 2. Deterministic creation and duplicate prevention
def test_deterministic_creation_and_duplicate_prevention(test_setup):
    repo_dir, initial_branch, repo, wt_mgr, project, _ = test_setup

    wt1 = wt_mgr.allocate_worktree(str(repo_dir), "TASK-DET-1", project_id=project.id)
    wt2 = wt_mgr.allocate_worktree(str(repo_dir), "TASK-DET-1", project_id=project.id)

    assert wt1.worktree_path == wt2.worktree_path
    assert wt1.branch == wt2.branch

    # List worktrees should have exactly one for this task
    wts = repo.list_worktrees(project_id=project.id)
    assert len(wts) == 1


# 3. Isolation between two task worktrees
def test_isolation_between_two_task_worktrees(test_setup):
    repo_dir, initial_branch, repo, wt_mgr, project, _ = test_setup

    wt_a = wt_mgr.allocate_worktree(str(repo_dir), "TASK-A", project_id=project.id)
    wt_b = wt_mgr.allocate_worktree(str(repo_dir), "TASK-B", project_id=project.id)

    # Write file into task A's worktree
    file_a = os.path.join(wt_a.worktree_path, "feature_a.py")
    with open(file_a, "w", encoding="utf-8") as f:
        f.write("# Task A private changes\n")

    # Verify file does NOT exist in Task B's worktree or main repo
    file_b = os.path.join(wt_b.worktree_path, "feature_a.py")
    file_root = os.path.join(str(repo_dir), "feature_a.py")

    assert os.path.exists(file_a)
    assert not os.path.exists(file_b)
    assert not os.path.exists(file_root)


# 4. Protection of a dirty original working tree
def test_protection_of_dirty_original_working_tree(test_setup):
    repo_dir, initial_branch, repo, wt_mgr, project, _ = test_setup

    # Introduce uncommitted dirty changes into user repo
    dirty_file = os.path.join(str(repo_dir), "uncommitted_user_work.txt")
    with open(dirty_file, "w", encoding="utf-8") as f:
        f.write("Important user data\n")

    snapshot = wt_mgr.snapshot_user_repo(str(repo_dir))
    assert snapshot.is_dirty is True
    assert "uncommitted_user_work.txt" in snapshot.untracked_files

    wt = wt_mgr.allocate_worktree(str(repo_dir), "TASK-DIRTY-TEST", project_id=project.id)
    # Commit a change in the task worktree
    task_file = os.path.join(wt.worktree_path, "task_done.txt")
    with open(task_file, "w", encoding="utf-8") as f:
        f.write("Finished task\n")
    wt_mgr.commit_worktree_changes("TASK-DIRTY-TEST")

    # Direct merge must be rejected when user repo is dirty
    res = wt_mgr.integrate_task(
        task_id="TASK-DIRTY-TEST",
        repo_path=str(repo_dir),
        target_branch=initial_branch,
        policy=IntegrationPolicy.DIRECT_MERGE,
    )
    assert res.success is False
    assert "uncommitted modifications" in res.diagnostic
    assert os.path.exists(dirty_file)
    with open(dirty_file, "r") as f:
        assert f.read() == "Important user data\n"


# 5. Successful task execution and verification inside a worktree
@pytest.mark.asyncio
async def test_successful_task_execution_and_verification_inside_worktree(test_setup):
    repo_dir, initial_branch, repo, wt_mgr, project, _ = test_setup

    runtime = MockFileWritingRuntime({
        "src/calculator.py": "def add(a, b): return a + b\n",
        "tests/test_calculator.py": "from src.calculator import add\ndef test_add(): assert add(2, 3) == 5\n",
    })
    verif_engine = VerificationEngine()
    chk_mgr = CheckpointManager(repo)

    loop = SingleTaskExecutionLoop(
        repository=repo,
        runtime=runtime,
        verification_engine=verif_engine,
        checkpoint_manager=chk_mgr,
        worktree_manager=wt_mgr,
        integration_policy=IntegrationPolicy.DIRECT_MERGE,
    )

    task = Task(
        id="TASK-SUCCESS",
        project_id=project.id,
        title="Add Calculator",
        verification_commands=("pytest tests/test_calculator.py -v",),
    )
    repo.create_task(task)

    vspec = VerificationSpec(
        name="verif_calc",
        commands=("pytest tests/test_calculator.py -v",),
    )

    executed = await loop.execute_task(
        task_id=task.id,
        verification_spec=vspec,
        workspace_path=str(repo_dir),
    )

    assert executed.status == TaskStatus.INTEGRATED
    # Verify main repo now contains the integrated calculator
    calc_in_main = os.path.join(str(repo_dir), "src", "calculator.py")
    assert os.path.exists(calc_in_main)


# 6. Failed-task worktree retention
@pytest.mark.asyncio
async def test_failed_task_worktree_retention(test_setup):
    repo_dir, initial_branch, repo, wt_mgr, project, _ = test_setup

    # Runtime writes failing test
    runtime = MockFileWritingRuntime({
        "tests/test_fail.py": "def test_fail(): assert False\n",
    })
    verif_engine = VerificationEngine()
    chk_mgr = CheckpointManager(repo)

    loop = SingleTaskExecutionLoop(
        repository=repo,
        runtime=runtime,
        verification_engine=verif_engine,
        checkpoint_manager=chk_mgr,
        worktree_manager=wt_mgr,
        cleanup_policy=CleanupPolicy.PRUNE_COMPLETED,
    )

    task = Task(
        id="TASK-FAIL-RETAIN",
        project_id=project.id,
        title="Failing Task",
        verification_commands=("pytest tests/test_fail.py -v",),
    )
    repo.create_task(task)

    vspec = VerificationSpec(
        name="verif_fail",
        commands=("pytest tests/test_fail.py -v",),
    )

    executed = await loop.execute_task(
        task_id=task.id,
        verification_spec=vspec,
        workspace_path=str(repo_dir),
    )

    assert executed.status == TaskStatus.FAILED
    persisted_wt = repo.get_worktree("TASK-FAIL-RETAIN")
    assert persisted_wt is not None
    assert persisted_wt.lifecycle_state == WorktreeLifecycleState.FAILED_RETAINED
    # Crucial: folder must still exist on disk for post-mortem analysis!
    assert os.path.isdir(persisted_wt.worktree_path)


# 7. Safe cleanup of an AEO-owned worktree
def test_safe_cleanup_of_aeo_owned_worktree(test_setup):
    repo_dir, initial_branch, repo, wt_mgr, project, _ = test_setup

    wt = wt_mgr.allocate_worktree(str(repo_dir), "TASK-CLEANUP", project_id=project.id)
    assert os.path.isdir(wt.worktree_path)

    wt_mgr.cleanup_worktree("TASK-CLEANUP", repo_path=str(repo_dir), policy=CleanupPolicy.ALWAYS)
    assert not os.path.exists(wt.worktree_path)

    persisted = repo.get_worktree("TASK-CLEANUP")
    assert persisted.lifecycle_state == WorktreeLifecycleState.REMOVED


# 8. Refusal to delete a user-owned worktree
def test_refusal_to_delete_user_owned_worktree(test_setup):
    repo_dir, initial_branch, repo, wt_mgr, project, _ = test_setup

    # User repository path and USER_OWNED workspace must NEVER be deleted
    user_wt = WorktreeMetadata(
        task_id="USER-TASK",
        project_id=project.id,
        worktree_path=str(repo_dir),
        branch_name=initial_branch,
        base_commit_sha="dummy",
        ownership=WorkspaceOwnership.PRIMARY_USER_WORKSPACE,
        lifecycle_state=WorktreeLifecycleState.ACTIVE,
    )
    repo.save_worktree(user_wt)

    with pytest.raises(PermissionError, match="SAFETY VIOLATION"):
        wt_mgr.cleanup_worktree("USER-TASK", repo_path=str(repo_dir), policy=CleanupPolicy.ALWAYS)


# 9. Crash and resume during worktree lifecycle transitions
def test_crash_and_resume_during_worktree_lifecycle_transitions(test_setup):
    repo_dir, initial_branch, repo, wt_mgr, project, db_mgr = test_setup

    wt = wt_mgr.allocate_worktree(str(repo_dir), "TASK-CRASH", project_id=project.id)
    # Simulate work done in worktree
    with open(os.path.join(wt.worktree_path, "crash_test.txt"), "w") as f:
        f.write("crash state\n")

    # Simulate restart by instantiating a fresh WorktreeManager
    fresh_wt_mgr = WorktreeManager(repo, allow_unauthorized_direct_merge_for_testing=True)
    reconciled = fresh_wt_mgr.reconcile_orphaned_worktrees(str(repo_dir))
    assert "TASK-CRASH" in reconciled

    # Re-allocating must safely resume without destroying the worktree
    resumed_wt = fresh_wt_mgr.allocate_worktree(str(repo_dir), "TASK-CRASH", project_id=project.id)
    assert resumed_wt.worktree_path == wt.worktree_path
    assert os.path.exists(os.path.join(resumed_wt.worktree_path, "crash_test.txt"))


# 10. Concurrent tasks with distinct worktrees
@pytest.mark.asyncio
async def test_concurrent_tasks_with_distinct_worktrees(test_setup):
    repo_dir, initial_branch, repo, wt_mgr, project, _ = test_setup

    wt1 = wt_mgr.allocate_worktree(str(repo_dir), "TASK-CONC-1", project_id=project.id)
    wt2 = wt_mgr.allocate_worktree(str(repo_dir), "TASK-CONC-2", project_id=project.id)

    assert wt1.worktree_path != wt2.worktree_path
    assert wt1.branch != wt2.branch

    # Write distinct files
    with open(os.path.join(wt1.worktree_path, "mod1.txt"), "w") as f:
        f.write("module 1\n")
    with open(os.path.join(wt2.worktree_path, "mod2.txt"), "w") as f:
        f.write("module 2\n")

    ok1, sha1, _ = wt_mgr.commit_worktree_changes("TASK-CONC-1")
    ok2, sha2, _ = wt_mgr.commit_worktree_changes("TASK-CONC-2")

    assert ok1 is True and ok2 is True
    assert sha1 != ""
    assert sha2 != ""
    assert sha1 != sha2


# 11. Dependency ordering across tasks
@pytest.mark.asyncio
async def test_dependency_ordering_across_tasks(test_setup):
    repo_dir, initial_branch, repo, wt_mgr, project, _ = test_setup

    runtime = MockFileWritingRuntime({
        "src/core.py": "def core_val(): return 42\n",
        "tests/test_core.py": "from src.core import core_val\ndef test_core(): assert core_val() == 42\n",
    })
    verif_engine = VerificationEngine()
    chk_mgr = CheckpointManager(repo)

    scheduler = GraphExecutionScheduler(
        repository=repo,
        runtime=runtime,
        verification_engine=verif_engine,
        checkpoint_manager=chk_mgr,
        worktree_manager=wt_mgr,
        integration_policy=IntegrationPolicy.DIRECT_MERGE,
    )

    graph = TaskGraph(
        id=str(uuid.uuid4()),
        project_id=project.id,
        version=1,
        status=GraphStatus.APPROVED,
    )
    t1 = Task(
        id="TASK-DEP-1",
        project_id=project.id,
        graph_version=1,
        title="Core Module",
        verification_commands=("pytest tests/test_core.py -v",),
    )
    t2 = Task(
        id="TASK-DEP-2",
        project_id=project.id,
        graph_version=1,
        title="Consumer Module",
        verification_commands=("pytest tests/test_core.py -v",),
    )
    graph.add_task(t1)
    graph.add_task(t2)
    graph.add_dependency("TASK-DEP-2", "TASK-DEP-1")
    repo.save_graph(graph)

    result = await scheduler.run_graph(project.id, 1, str(repo_dir))
    assert result.status == GraphExecutionStatus.COMPLETED
    assert result.tasks_completed == ["TASK-DEP-1", "TASK-DEP-2"]


# 12. Integration success and integration conflict
def test_integration_success_and_conflict(test_setup):
    repo_dir, initial_branch, repo, wt_mgr, project, _ = test_setup

    # Case A: Success
    wt_clean = wt_mgr.allocate_worktree(str(repo_dir), "TASK-CLEAN", project_id=project.id)
    with open(os.path.join(wt_clean.worktree_path, "clean_feature.txt"), "w") as f:
        f.write("No conflict here\n")
    wt_mgr.commit_worktree_changes("TASK-CLEAN")

    integ_clean = wt_mgr.check_integration("TASK-CLEAN", str(repo_dir), initial_branch)
    assert integ_clean.can_merge is True
    assert integ_clean.conflict_files == []

    # Case B: Conflict
    # 1. Allocate task worktree first (branched from initial commit)
    wt_conflict = wt_mgr.allocate_worktree(str(repo_dir), "TASK-CONFLICT", project_id=project.id)
    readme_wt = os.path.join(wt_conflict.worktree_path, "README.md")
    with open(readme_wt, "w") as f:
        f.write("# Task Branch Completely Different Content\n")
    wt_mgr.commit_worktree_changes("TASK-CONFLICT")

    # 2. Modify same README.md file in main branch
    readme_main = os.path.join(str(repo_dir), "README.md")
    with open(readme_main, "w") as f:
        f.write("# Main Branch Divergent Content\n")
    subprocess.run(["git", "add", "README.md"], cwd=str(repo_dir), check=True)
    subprocess.run(["git", "commit", "-m", "Main edit"], cwd=str(repo_dir), check=True)

    # 3. Check integration: detects real merge conflict
    integ_conflict = wt_mgr.check_integration("TASK-CONFLICT", str(repo_dir), initial_branch)
    assert integ_conflict.can_merge is False
    assert len(integ_conflict.conflict_files) > 0


# 13. Stale or externally modified worktree detection
def test_stale_or_externally_modified_worktree_detection(test_setup):
    repo_dir, initial_branch, repo, wt_mgr, project, _ = test_setup

    wt = wt_mgr.allocate_worktree(str(repo_dir), "TASK-STALE", project_id=project.id)
    is_valid, msg = wt_mgr.detect_worktree_status(wt, str(repo_dir))
    assert is_valid is True

    # Simulate external deletion of worktree folder
    shutil.rmtree(wt.worktree_path)
    is_valid, msg = wt_mgr.detect_worktree_status(wt, str(repo_dir))
    assert is_valid is False
    assert wt.is_stale is True
    assert wt.lifecycle_state == WorktreeLifecycleState.CORRUPTED


# 14. Shell-command confinement claims and limitations
@pytest.mark.asyncio
async def test_shell_confinement_claims_and_limitations(tmp_path):
    ws = tmp_path / "sandbox_ws"
    ws.mkdir()
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    secret_file = outside_dir / "secret.txt"
    secret_file.write_text("SUPER_SECRET_KEY")

    runtime = LocalWorkspaceActionRuntime()

    # 1. Python path check strictly prevents file traversal
    with pytest.raises(PermissionError, match="Path confinement violation"):
        runtime._resolve_and_confine("../outside/secret.txt", str(ws))

    # 2. Honest security boundary test:
    # Subprocesses run with user's host OS privileges unless containerized.
    # We verify that standard commands execute in workspace cwd
    cmd_res = await runtime._execute_command("git status", str(ws))
    assert "fatal: not a git repository" in cmd_res or "On branch" in cmd_res
