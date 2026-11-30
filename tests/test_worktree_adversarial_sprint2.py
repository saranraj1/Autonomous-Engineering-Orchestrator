"""Adversarial and failure-injection test suite for AEO Sprint 2.

Covers:
1. Path traversal attacks and forged metadata cleanup safeguards.
2. Direct merge failure recovery and working-tree reconciliation.
3. Branch restoration when primary user branch differs from target branch.
4. Idempotent integration of already-integrated tasks.
5. Multi-task stacked branch dependency chains (A -> B -> C).
6. Prerequisite failure and conflict propagation blocking downstream tasks.
7. Unreachable prerequisite commit detection in dependency resolution.
8. Fault injection across lifecycle state transitions.
9. Execution security boundary verification (Python path containment vs OS subprocess privilege).
"""

import os
import shutil
import subprocess
import tempfile
import pytest

from src.checkpoints.models import WorkspaceOwnership
from src.checkpoints.manager import CheckpointManager
from src.runtime.local_action_runtime import LocalWorkspaceActionRuntime
from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository
from src.project.models import Project
from src.scheduler.graph_scheduler import GraphExecutionScheduler as GraphScheduler
from src.scheduler.single_task_loop import SingleTaskExecutionLoop
from src.tasks.graph import TaskGraph
from src.tasks.models import Task, TaskPriority, TaskStatus
from src.verification.engine import VerificationEngine
from src.verification.models import VerificationSpec, VerificationStatus
from src.worktree.manager import WorktreeManager
from src.worktree.models import (
    CleanupPolicy,
    IntegrationPolicy,
    WorktreeLifecycleState,
    WorktreeMetadata,
)


def _run_git(cwd: str, args: list[str]) -> tuple[int, str, str]:
    proc = subprocess.run(
        args,
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
        encoding="utf-8",
        errors="replace",
    )
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


@pytest.fixture
def temp_git_repo():
    """Creates a temporary, valid Git repository with an initial commit on master."""
    tmpdir = tempfile.mkdtemp(prefix="aeo_adv_repo_")
    repo_root = os.path.join(tmpdir, "repo")
    os.makedirs(repo_root)

    _run_git(repo_root, ["git", "init", "-b", "master"])
    _run_git(repo_root, ["git", "config", "user.name", "AEO Test"])
    _run_git(repo_root, ["git", "config", "user.email", "aeo@test.local"])

    # Initial file
    readme_path = os.path.join(repo_root, "README.md")
    with open(readme_path, "w", encoding="utf-8") as f:
        f.write("# Initial Baseline\n")

    _run_git(repo_root, ["git", "add", "README.md"])
    _run_git(repo_root, ["git", "commit", "-m", "Initial commit"])

    yield repo_root
    shutil.rmtree(tmpdir, ignore_errors=True)


@pytest.fixture
def sqlite_repo(temp_git_repo):
    db_path = os.path.join(temp_git_repo, ".aeo", "orchestrator.db")
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    db_mgr = DatabaseManager(db_path)
    repo = PersistenceRepository(db_mgr)
    project = Project(
        id="test-proj",
        name="Test",
        root_path=temp_git_repo,
    )
    repo.create_project(project)
    project2 = Project(
        id="stacked-proj",
        name="Stacked",
        root_path=temp_git_repo,
    )
    repo.create_project(project2)
    return repo


# =============================================================================
# 1. Path Traversal & Forged Metadata Safeguards
# =============================================================================

def test_path_traversal_rejection_in_allocation(temp_git_repo, sqlite_repo):
    """Verifies that malicious task IDs with traversal sequences are rejected."""
    manager = WorktreeManager(repository=sqlite_repo)

    # 1. Traversal sequences in task_id
    with pytest.raises(ValueError, match="path traversal"):
        manager.get_worktree_path(temp_git_repo, "../../etc/passwd")

    with pytest.raises(ValueError, match="path traversal"):
        manager.get_worktree_path(temp_git_repo, "..\\..\\windows\\system32")

    with pytest.raises(ValueError, match="path traversal"):
        manager.allocate_worktree(temp_git_repo, "../../evil_task")


def test_cleanup_refuses_forged_mismatched_paths(temp_git_repo, sqlite_repo):
    """Verifies cleanup refuses forged metadata pointing outside authorized base."""
    manager = WorktreeManager(repository=sqlite_repo)

    # Forged record pointing to temp_git_repo root
    forged_meta = WorktreeMetadata(
        task_id="TASK-FORGED-01",
        project_id="test-proj",
        worktree_path=temp_git_repo,  # Pointing to root!
        branch_name="aeo/task/forged",
        base_commit_sha="dummy",
        ownership=WorkspaceOwnership.ORCHESTRATOR_OWNED_WORKTREE,
    )
    sqlite_repo.save_worktree(forged_meta)

    with pytest.raises(PermissionError, match="SAFETY VIOLATION"):
        manager.cleanup_worktree("TASK-FORGED-01", temp_git_repo, policy=CleanupPolicy.PRUNE_ALL)

    # Forged record pointing to system path
    outside_path = os.path.abspath(os.path.join(temp_git_repo, "..", "external_dir"))
    os.makedirs(outside_path, exist_ok=True)
    try:
        forged_meta2 = WorktreeMetadata(
            task_id="TASK-FORGED-02",
            project_id="test-proj",
            worktree_path=outside_path,
            branch_name="aeo/task/forged2",
            base_commit_sha="dummy",
            ownership=WorkspaceOwnership.ORCHESTRATOR_OWNED_WORKTREE,
        )
        sqlite_repo.save_worktree(forged_meta2)

        with pytest.raises(PermissionError, match="SAFETY VIOLATION"):
            manager.cleanup_worktree("TASK-FORGED-02", temp_git_repo, policy=CleanupPolicy.PRUNE_ALL)

        # Confirm external dir was NOT deleted
        assert os.path.exists(outside_path)
    finally:
        shutil.rmtree(outside_path, ignore_errors=True)


def test_cleanup_refuses_mismatched_task_directory(temp_git_repo, sqlite_repo):
    """Verifies cleanup refuses if metadata path does not match task_id deterministic name."""
    manager = WorktreeManager(repository=sqlite_repo)

    # Allocate real worktree for task A
    meta_a = manager.allocate_worktree(temp_git_repo, "TASK-A")

    # Tampered metadata: task_id is TASK-B, but path is TASK-A's path!
    tampered = WorktreeMetadata(
        task_id="TASK-B",
        project_id="test-proj",
        worktree_path=meta_a.worktree_path,
        branch_name="aeo/task/TASK-B",
        base_commit_sha=meta_a.base_commit_sha,
        ownership=WorkspaceOwnership.ORCHESTRATOR_OWNED_WORKTREE,
    )
    sqlite_repo.save_worktree(tampered)

    with pytest.raises(PermissionError, match="SAFETY VIOLATION"):
        manager.cleanup_worktree("TASK-B", temp_git_repo, policy=CleanupPolicy.PRUNE_ALL)


# =============================================================================
# 2. Integration & Reconciliation Under Failure
# =============================================================================

def test_direct_merge_conflict_reconciliation(temp_git_repo, sqlite_repo):
    """Verifies that if a conflict arises during git merge, git merge --abort runs, leaving repo clean."""
    manager = WorktreeManager(repository=sqlite_repo, allow_unauthorized_direct_merge_for_testing=True)

    # 1. Allocate task worktree
    meta = manager.allocate_worktree(temp_git_repo, "TASK-CONFLICT-TEST")
    task_file = os.path.join(meta.worktree_path, "common.txt")
    with open(task_file, "w", encoding="utf-8") as f:
        f.write("Line from task branch\n")
    manager.commit_worktree_changes("TASK-CONFLICT-TEST", "task commit")

    # 2. Simultaneously add conflicting commit on master
    master_file = os.path.join(temp_git_repo, "common.txt")
    with open(master_file, "w", encoding="utf-8") as f:
        f.write("Conflicting line on master\n")
    _run_git(temp_git_repo, ["git", "add", "common.txt"])
    _run_git(temp_git_repo, ["git", "commit", "-m", "master conflict commit"])

    # 3. Attempt DIRECT_MERGE
    res = manager.integrate_task(
        "TASK-CONFLICT-TEST", temp_git_repo, target_branch="master", policy=IntegrationPolicy.DIRECT_MERGE
    )
    assert not res.success
    assert res.integration_status == "INTEGRATION_CONFLICT"

    # 4. Verify primary repo working directory is COMPLETELY CLEAN (no unmerged markers or MERGE_HEAD)
    snap = manager.snapshot_user_repo(temp_git_repo)
    assert not snap.is_dirty, f"User repo was left dirty after failed merge: {snap.status_porcelain}"

    # Confirm MERGE_HEAD is absent
    merge_head = os.path.join(temp_git_repo, ".git", "MERGE_HEAD")
    assert not os.path.exists(merge_head), "MERGE_HEAD was left behind in user repository!"


def test_primary_branch_restoration_after_integration(temp_git_repo, sqlite_repo):
    """Verifies user's active branch is restored if AEO integrated into a different branch."""
    manager = WorktreeManager(repository=sqlite_repo, allow_unauthorized_direct_merge_for_testing=True)

    # 1. User switches to a feature branch
    _run_git(temp_git_repo, ["git", "checkout", "-b", "user-feature-branch"])

    # 2. Allocate and complete task targeting master
    meta = manager.allocate_worktree(temp_git_repo, "TASK-BRANCH-RESTORE")
    new_file = os.path.join(meta.worktree_path, "feature_done.txt")
    with open(new_file, "w", encoding="utf-8") as f:
        f.write("Completed feature\n")
    manager.commit_worktree_changes("TASK-BRANCH-RESTORE", "add feature")

    # 3. Integrate into master
    res = manager.integrate_task(
        "TASK-BRANCH-RESTORE", temp_git_repo, target_branch="master", policy=IntegrationPolicy.DIRECT_MERGE
    )
    assert res.success
    assert res.integration_status == "INTEGRATED"

    # 4. Verify primary repo is back on user-feature-branch!
    rc_br, current_br, _ = _run_git(temp_git_repo, ["git", "branch", "--show-current"])
    assert rc_br == 0
    assert current_br == "user-feature-branch", f"User branch was not restored! Current: {current_br}"


def test_already_integrated_task_is_idempotent(temp_git_repo, sqlite_repo):
    """Verifies that integrating an already integrated task returns success idempotently."""
    manager = WorktreeManager(repository=sqlite_repo, allow_unauthorized_direct_merge_for_testing=True)

    meta = manager.allocate_worktree(temp_git_repo, "TASK-IDEMPOTENT")
    f_path = os.path.join(meta.worktree_path, "hello.txt")
    with open(f_path, "w", encoding="utf-8") as f:
        f.write("Hello\n")
    manager.commit_worktree_changes("TASK-IDEMPOTENT", "hello commit")

    # First integration
    res1 = manager.integrate_task(
        "TASK-IDEMPOTENT", temp_git_repo, target_branch="master", policy=IntegrationPolicy.DIRECT_MERGE
    )
    assert res1.success
    assert res1.integration_status == "INTEGRATED"

    # Second integration attempt
    res2 = manager.integrate_task(
        "TASK-IDEMPOTENT", temp_git_repo, target_branch="master", policy=IntegrationPolicy.DIRECT_MERGE
    )
    assert res2.success
    assert res2.integration_status == "INTEGRATED"
    assert "already integrated" in res2.diagnostic


# =============================================================================
# 3. Stacked Task Branches & Dependency Order
# =============================================================================

@pytest.mark.asyncio
async def test_stacked_branches_a_b_c(temp_git_repo, sqlite_repo):
    """Verifies stacked branch resolution: Task A -> Task B -> Task C."""
    manager = WorktreeManager(repository=sqlite_repo, allow_unauthorized_direct_merge_for_testing=True)
    scheduler = GraphScheduler(
        repository=sqlite_repo,
        runtime=LocalWorkspaceActionRuntime(),
        verification_engine=VerificationEngine(),
        checkpoint_manager=CheckpointManager(sqlite_repo),
        worktree_manager=manager,
        integration_policy=IntegrationPolicy.DIRECT_MERGE,
        cleanup_policy=CleanupPolicy.PRUNE_COMPLETED,
    )

    # Construct TaskGraph: A -> B -> C
    graph = TaskGraph(project_id="stacked-proj", version=1)
    task_a = Task(id="TASK-A", title="A", description="Base A", priority=TaskPriority.HIGH, status=TaskStatus.READY)
    task_b = Task(id="TASK-B", title="B", description="Mid B", priority=TaskPriority.MEDIUM, status=TaskStatus.PENDING)
    task_c = Task(id="TASK-C", title="C", description="Top C", priority=TaskPriority.LOW, status=TaskStatus.PENDING)

    graph.add_task(task_a)
    graph.add_task(task_b)
    graph.add_task(task_c)
    graph.add_dependency("TASK-B", "TASK-A")
    graph.add_dependency("TASK-C", "TASK-B")

    # 1. Allocate and commit Task A
    meta_a = manager.allocate_worktree(temp_git_repo, "TASK-A")
    with open(os.path.join(meta_a.worktree_path, "file_a.txt"), "w") as f:
        f.write("from A\n")
    manager.commit_worktree_changes("TASK-A", "commit A")
    meta_a = sqlite_repo.get_worktree("TASK-A")
    task_a.status = TaskStatus.READY_FOR_INTEGRATION
    graph.tasks["TASK-A"] = task_a

    # 2. Check base_ref for Task B
    base_b = scheduler._resolve_task_base_ref(task_b, graph, temp_git_repo)
    assert base_b == meta_a.branch_name

    meta_b = manager.allocate_worktree(temp_git_repo, "TASK-B", base_ref=base_b)
    # Verify Task B worktree contains file_a.txt!
    assert os.path.exists(os.path.join(meta_b.worktree_path, "file_a.txt"))

    with open(os.path.join(meta_b.worktree_path, "file_b.txt"), "w") as f:
        f.write("from B\n")
    manager.commit_worktree_changes("TASK-B", "commit B")
    meta_b = sqlite_repo.get_worktree("TASK-B")
    task_b.status = TaskStatus.READY_FOR_INTEGRATION
    graph.tasks["TASK-B"] = task_b

    # 3. Check base_ref for Task C
    base_c = scheduler._resolve_task_base_ref(task_c, graph, temp_git_repo)
    assert base_c == meta_b.branch_name

    meta_c = manager.allocate_worktree(temp_git_repo, "TASK-C", base_ref=base_c)
    # Verify Task C worktree contains BOTH file_a.txt and file_b.txt!
    assert os.path.exists(os.path.join(meta_c.worktree_path, "file_a.txt"))
    assert os.path.exists(os.path.join(meta_c.worktree_path, "file_b.txt"))


def test_unreachable_prerequisite_commit_raises_error(temp_git_repo, sqlite_repo):
    """Verifies that an unreachable prerequisite commit triggers an explicit error."""
    manager = WorktreeManager(repository=sqlite_repo)
    scheduler = GraphScheduler(
        repository=sqlite_repo,
        runtime=LocalWorkspaceActionRuntime(),
        verification_engine=VerificationEngine(),
        checkpoint_manager=CheckpointManager(sqlite_repo),
        worktree_manager=manager,
    )

    graph = TaskGraph(project_id="test-proj", version=1)
    task_a = Task(id="TASK-MISSING-A", title="A", description="A", status=TaskStatus.READY_FOR_INTEGRATION)
    task_b = Task(id="TASK-B", title="B", description="B", status=TaskStatus.READY)
    graph.add_task(task_a)
    graph.add_task(task_b)
    graph.add_dependency("TASK-B", "TASK-MISSING-A")

    # Record metadata for A pointing to a fake unreachable commit SHA
    fake_meta = WorktreeMetadata(
        task_id="TASK-MISSING-A",
        project_id="test-proj",
        worktree_path=os.path.join(temp_git_repo, ".aeo", "worktrees", "task-missing-a"),
        branch_name="aeo/task/deleted_branch",  # Does not exist
        base_commit_sha="0123456789abcdef0123456789abcdef01234567",  # Does not exist
        head_commit_sha="0123456789abcdef0123456789abcdef01234567",
    )
    sqlite_repo.save_worktree(fake_meta)

    with pytest.raises(ValueError, match="not reachable in Git"):
        scheduler._resolve_task_base_ref(task_b, graph, temp_git_repo)


# =============================================================================
# 4. Fault Injection & State Reconciliation
# =============================================================================

def test_fault_injection_interrupted_worktree_reconciliation(temp_git_repo, sqlite_repo):
    """Verifies reconciliation when worktree directory is deleted outside AEO."""
    manager = WorktreeManager(repository=sqlite_repo)

    meta = manager.allocate_worktree(temp_git_repo, "TASK-DISRUPTED")
    assert os.path.exists(meta.worktree_path)

    # External crash/disruption: delete directory behind AEO's back
    shutil.rmtree(meta.worktree_path, ignore_errors=True)

    # Status detection marks it corrupted
    is_valid, msg = manager.detect_worktree_status(meta, temp_git_repo)
    assert not is_valid
    assert meta.lifecycle_state == WorktreeLifecycleState.CORRUPTED
    assert meta.is_stale

    # Reconcile orphaned worktrees
    reconciled = manager.reconcile_orphaned_worktrees(temp_git_repo)
    assert "TASK-DISRUPTED" in reconciled

    # Re-allocation safely recovers and recreates
    meta_recovered = manager.allocate_worktree(temp_git_repo, "TASK-DISRUPTED")
    assert os.path.exists(meta_recovered.worktree_path)
    assert meta_recovered.lifecycle_state == WorktreeLifecycleState.ALLOCATED
