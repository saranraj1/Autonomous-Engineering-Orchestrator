"""Tests for Sprint 2.1 Residual Risk Closure.

Verifies:
1. Cleanup and ownership adversarial tests:
   - Forged database record pointing outside the managed worktree root.
   - Task identifier containing traversal or separator characters.
   - Symlink or junction at a worktree path.
   - Worktree path whose canonical target differs from its recorded path.
   - Directory that exists but is not registered as the expected Git worktree.
   - Registered worktree whose branch or metadata has changed externally.
   - Concurrent cleanup or recovery attempts.
   - Crash between Git worktree removal and persistence updates.

2. Integration failure injection:
   - Primary HEAD changes after allocation but before integration.
   - Primary branch changes before integration.
   - Primary working tree has tracked and untracked user changes.
   - Conflict appears after a successful pre-check.
   - Merge fails after Git enters a merge state (MERGE_HEAD aborted).
   - Retried integration after failure.

3. Persistence and dependency recovery:
   - Stacked task chain A -> B -> C across process restarts.
   - Explicit errors on missing or unreachable prerequisite commits.
   - Verification that unintegrated prerequisites are never marked as integrated.
"""

import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
import pytest

from src.checkpoints.models import WorkspaceOwnership
from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository
from src.project.models import Project
from src.worktree.manager import WorktreeManager, _run_cmd
from src.worktree.models import (
    CleanupPolicy,
    IntegrationPolicy,
    WorktreeLifecycleState,
    WorktreeMetadata,
)


@pytest.fixture
def temp_git_repo():
    """Creates a temporary, fully initialized Git repository on 'master'."""
    temp_dir = tempfile.mkdtemp(prefix="aeo_risk_repo_")
    subprocess.run(["git", "init", "-b", "master"], cwd=temp_dir, capture_output=True, check=True)
    subprocess.run(["git", "config", "user.name", "AEO Auditor"], cwd=temp_dir, capture_output=True, check=True)
    subprocess.run(["git", "config", "user.email", "auditor@aeo.org"], cwd=temp_dir, capture_output=True, check=True)

    init_file = os.path.join(temp_dir, "initial.txt")
    with open(init_file, "w") as f:
        f.write("initial baseline\n")
    subprocess.run(["git", "add", "initial.txt"], cwd=temp_dir, capture_output=True, check=True)
    subprocess.run(["git", "commit", "-m", "Initial commit"], cwd=temp_dir, capture_output=True, check=True)

    yield temp_dir
    shutil.rmtree(temp_dir, ignore_errors=True)


@pytest.fixture
def sqlite_repo(temp_git_repo):
    """Initializes a clean SQLite repository in a separate temporary directory."""
    temp_db_dir = tempfile.mkdtemp(prefix="aeo_db_dir_")
    db_file = os.path.join(temp_db_dir, "test_risk_aeo.db")
    db_mgr = DatabaseManager(db_file)
    repo = PersistenceRepository(db_mgr)
    project = Project(name="RiskTestProject", root_path=temp_git_repo)
    repo.create_project(project)
    yield repo, project, db_file
    shutil.rmtree(temp_db_dir, ignore_errors=True)


# =============================================================================
# PART 1: CLEANUP & OWNERSHIP ADVERSARIAL TESTS
# =============================================================================

def test_cleanup_forged_record_outside_root(temp_git_repo, sqlite_repo):
    """Forged database record pointing outside the managed worktree root must be refused."""
    repo, project, _ = sqlite_repo
    manager = WorktreeManager(repository=repo, allow_unauthorized_direct_merge_for_testing=True)

    # External victim directory
    victim_dir = tempfile.mkdtemp(prefix="victim_outside_")
    canary_file = os.path.join(victim_dir, "canary.txt")
    with open(canary_file, "w") as f:
        f.write("critical user data\n")

    forged_meta = WorktreeMetadata(
        task_id="TASK-FORGED-OUTSIDE",
        project_id=project.id,
        worktree_path=victim_dir,
        branch_name="aeo/task/TASK-FORGED-OUTSIDE",
        base_commit_sha="dummy",
        ownership=WorkspaceOwnership.ORCHESTRATOR_OWNED_WORKTREE,
    )
    repo.save_worktree(forged_meta)

    with pytest.raises(PermissionError, match="SAFETY VIOLATION"):
        manager.cleanup_worktree("TASK-FORGED-OUTSIDE", temp_git_repo, policy=CleanupPolicy.ALWAYS)

    # Prove external files remain untouched
    assert os.path.exists(canary_file)
    with open(canary_file, "r") as f:
        assert f.read() == "critical user data\n"
    shutil.rmtree(victim_dir, ignore_errors=True)


def test_allocation_and_cleanup_traversal_identifiers(temp_git_repo, sqlite_repo):
    """Task identifiers with traversal sequences must be rejected at allocation."""
    repo, project, _ = sqlite_repo
    manager = WorktreeManager(repository=repo, allow_unauthorized_direct_merge_for_testing=True)

    for invalid_id in ["../../escape", "..\\win_escape", "sub/dir/task", "null\0byte"]:
        with pytest.raises(ValueError):
            manager.allocate_worktree(temp_git_repo, invalid_id, project_id=project.id)

    # Confirm no worktrees were registered in Git
    rc, out, _ = _run_cmd(temp_git_repo, ["git", "worktree", "list"])
    assert rc == 0
    assert "escape" not in out


def test_cleanup_junction_or_symlink_path(temp_git_repo, sqlite_repo):
    """A junction/symlink at a worktree path must be refused and target files preserved."""
    repo, project, _ = sqlite_repo
    manager = WorktreeManager(repository=repo, allow_unauthorized_direct_merge_for_testing=True)

    external_dir = tempfile.mkdtemp(prefix="external_target_")
    target_canary = os.path.join(external_dir, "target_canary.txt")
    with open(target_canary, "w") as f:
        f.write("target secret content\n")

    base_wt_dir = os.path.join(temp_git_repo, ".aeo", "worktrees")
    os.makedirs(base_wt_dir, exist_ok=True)
    junction_path = os.path.join(base_wt_dir, "task-junction")

    # Create junction on Windows or symlink on POSIX
    created = False
    if os.name == "nt":
        rc, _, _ = _run_cmd(temp_git_repo, ["cmd", "/c", "mklink", "/J", junction_path, external_dir])
        created = (rc == 0)
    else:
        try:
            os.symlink(external_dir, junction_path, target_is_directory=True)
            created = True
        except Exception:
            created = False

    if created:
        meta = WorktreeMetadata(
            task_id="TASK-JUNCTION",
            project_id=project.id,
            worktree_path=junction_path,
            branch_name="aeo/task/TASK-JUNCTION",
            base_commit_sha="dummy",
            ownership=WorkspaceOwnership.ORCHESTRATOR_OWNED_WORKTREE,
        )
        repo.save_worktree(meta)

        with pytest.raises(PermissionError, match="SAFETY VIOLATION"):
            manager.cleanup_worktree("TASK-JUNCTION", temp_git_repo, policy=CleanupPolicy.ALWAYS)

        # Target files must be completely intact
        assert os.path.exists(target_canary)
        with open(target_canary, "r") as f:
            assert f.read() == "target secret content\n"

        # Cleanup junction link
        if os.name == "nt":
            _run_cmd(temp_git_repo, ["cmd", "/c", "rmdir", junction_path])
        else:
            try:
                os.unlink(junction_path)
            except Exception:
                pass
    shutil.rmtree(external_dir, ignore_errors=True)


def test_cleanup_canonical_target_differs_from_recorded(temp_git_repo, sqlite_repo):
    """Worktree whose path does not match expected deterministic task path must be refused."""
    repo, project, _ = sqlite_repo
    manager = WorktreeManager(repository=repo, allow_unauthorized_direct_merge_for_testing=True)

    mismatched_dir = os.path.join(temp_git_repo, ".aeo", "worktrees", "different_folder")
    os.makedirs(mismatched_dir, exist_ok=True)
    canary = os.path.join(mismatched_dir, "canary.txt")
    with open(canary, "w") as f:
        f.write("do not delete me\n")

    meta = WorktreeMetadata(
        task_id="TASK-EXPECTED-NAME",
        project_id=project.id,
        worktree_path=mismatched_dir,
        branch_name="aeo/task/TASK-EXPECTED-NAME",
        base_commit_sha="dummy",
        ownership=WorkspaceOwnership.ORCHESTRATOR_OWNED_WORKTREE,
    )
    repo.save_worktree(meta)

    with pytest.raises(PermissionError, match="SAFETY VIOLATION"):
        manager.cleanup_worktree("TASK-EXPECTED-NAME", temp_git_repo, policy=CleanupPolicy.ALWAYS)

    assert os.path.exists(canary)


def test_cleanup_directory_exists_but_not_registered_in_git(temp_git_repo, sqlite_repo):
    """Directory existing on disk but unregistered in Git must be refused under cleanup."""
    repo, project, _ = sqlite_repo
    manager = WorktreeManager(repository=repo, allow_unauthorized_direct_merge_for_testing=True)

    deterministic_path = manager.get_worktree_path(temp_git_repo, "TASK-UNREGISTERED")
    os.makedirs(deterministic_path, exist_ok=True)
    unregistered_canary = os.path.join(deterministic_path, "unregistered_file.txt")
    with open(unregistered_canary, "w") as f:
        f.write("user scratch data\n")

    meta = WorktreeMetadata(
        task_id="TASK-UNREGISTERED",
        project_id=project.id,
        worktree_path=deterministic_path,
        branch_name="aeo/task/TASK-UNREGISTERED",
        base_commit_sha="dummy",
        ownership=WorkspaceOwnership.ORCHESTRATOR_OWNED_WORKTREE,
    )
    repo.save_worktree(meta)

    # Must refuse deletion since it's not registered in git worktree list
    with pytest.raises(PermissionError, match="SAFETY VIOLATION.*not registered"):
        manager.cleanup_worktree("TASK-UNREGISTERED", temp_git_repo, policy=CleanupPolicy.ALWAYS)

    assert os.path.exists(unregistered_canary)


def test_cleanup_registered_worktree_externally_modified_branch(temp_git_repo, sqlite_repo):
    """Registered worktree whose branch was changed externally must be retained for diagnosis."""
    repo, project, _ = sqlite_repo
    manager = WorktreeManager(repository=repo, allow_unauthorized_direct_merge_for_testing=True)

    meta = manager.allocate_worktree(temp_git_repo, "TASK-BRANCH-MOD")
    assert os.path.exists(meta.worktree_path)

    # Externally switch branch inside the worktree
    _run_cmd(meta.worktree_path, ["git", "checkout", "-b", "external_rogue_branch"])

    # Under PRUNE_COMPLETED, it must be retained for diagnosis, not deleted
    success, msg = manager.cleanup_worktree("TASK-BRANCH-MOD", temp_git_repo, policy=CleanupPolicy.PRUNE_COMPLETED)
    assert success
    assert "retained for failure diagnosis" in msg.lower()
    updated_meta = repo.get_worktree("TASK-BRANCH-MOD")
    assert updated_meta.lifecycle_state == WorktreeLifecycleState.RETAINED_FOR_DIAGNOSIS
    assert os.path.exists(meta.worktree_path)

    # Under ALWAYS policy without force, it must raise PermissionError
    with pytest.raises(PermissionError, match="SAFETY VIOLATION.*externally modified"):
        manager.cleanup_worktree("TASK-BRANCH-MOD", temp_git_repo, policy=CleanupPolicy.ALWAYS)


def test_concurrent_cleanup_and_recovery_attempts(temp_git_repo, sqlite_repo):
    """Two concurrent cleanup/recovery attempts must execute thread-safely."""
    repo, project, _ = sqlite_repo
    manager = WorktreeManager(repository=repo, allow_unauthorized_direct_merge_for_testing=True)

    meta = manager.allocate_worktree(temp_git_repo, "TASK-CONCURRENT")
    results = []

    def run_cleanup():
        try:
            res = manager.cleanup_worktree("TASK-CONCURRENT", temp_git_repo, policy=CleanupPolicy.ALWAYS, force=True)
            results.append(("success", res))
        except Exception as e:
            results.append(("error", str(e)))

    t1 = threading.Thread(target=run_cleanup)
    t2 = threading.Thread(target=run_cleanup)
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    # Both must complete without unhandled exception crashes
    assert len(results) == 2
    # At least one must report successful cleanup, and subsequent call is idempotent
    assert any(r[0] == "success" for r in results)


def test_crash_between_git_removal_and_persistence_update(temp_git_repo, sqlite_repo):
    """Crash after git worktree remove but before SQLite update reconciles cleanly on restart."""
    repo, project, _ = sqlite_repo
    manager = WorktreeManager(repository=repo, allow_unauthorized_direct_merge_for_testing=True)

    meta = manager.allocate_worktree(temp_git_repo, "TASK-CRASH-CLEANUP")
    wt_path = meta.worktree_path

    # Simulate crash: Git removed worktree and pruned, but SQLite still says ALLOCATED
    _run_cmd(temp_git_repo, ["git", "worktree", "remove", "--force", wt_path])
    _run_cmd(temp_git_repo, ["git", "worktree", "prune"])

    meta_before = repo.get_worktree("TASK-CRASH-CLEANUP")
    assert meta_before.lifecycle_state == WorktreeLifecycleState.ALLOCATED

    # Fresh manager on restart reconciles orphaned worktree
    fresh_mgr = WorktreeManager(repository=repo)
    reconciled = fresh_mgr.reconcile_orphaned_worktrees(temp_git_repo)
    assert "TASK-CRASH-CLEANUP" in reconciled

    meta_after = repo.get_worktree("TASK-CRASH-CLEANUP")
    assert meta_after.lifecycle_state == WorktreeLifecycleState.CORRUPTED
    assert meta_after.is_stale


# =============================================================================
# PART 2: INTEGRATION FAILURE INJECTION
# =============================================================================

def test_integration_primary_head_advanced_before_integration(temp_git_repo, sqlite_repo):
    """Primary HEAD advances before integration; 3-way merge succeeds without losing commits."""
    repo, project, _ = sqlite_repo
    manager = WorktreeManager(repository=repo, allow_unauthorized_direct_merge_for_testing=True)

    wt = manager.allocate_worktree(temp_git_repo, "TASK-HEAD-ADV")
    with open(os.path.join(wt.worktree_path, "task_feature.txt"), "w") as f:
        f.write("feature code\n")
    manager.commit_worktree_changes("TASK-HEAD-ADV", "feature commit")

    # Advance master in primary repo
    master_file = os.path.join(temp_git_repo, "master_advance.txt")
    with open(master_file, "w") as f:
        f.write("master advanced content\n")
    _run_cmd(temp_git_repo, ["git", "add", "master_advance.txt"])
    _run_cmd(temp_git_repo, ["git", "commit", "-m", "advance master"])
    rc_head, head_before, _ = _run_cmd(temp_git_repo, ["git", "rev-parse", "HEAD"])

    integ = manager.integrate_task("TASK-HEAD-ADV", temp_git_repo, target_branch="master", policy=IntegrationPolicy.DIRECT_MERGE)
    assert integ.success
    assert integ.integration_status == "INTEGRATED"

    # Verify both files exist on master
    assert os.path.exists(os.path.join(temp_git_repo, "master_advance.txt"))
    assert os.path.exists(os.path.join(temp_git_repo, "task_feature.txt"))

    # Verify merge commit parents include head_before
    rc_parents, parents_out, _ = _run_cmd(temp_git_repo, ["git", "rev-list", "--parents", "-n", "1", "HEAD"])
    assert head_before in parents_out


def test_integration_primary_branch_changed_before_integration(temp_git_repo, sqlite_repo):
    """User is checked out on feature-dev; integration into master restores user branch."""
    repo, project, _ = sqlite_repo
    manager = WorktreeManager(repository=repo, allow_unauthorized_direct_merge_for_testing=True)

    wt = manager.allocate_worktree(temp_git_repo, "TASK-BR-CHANGE")
    with open(os.path.join(wt.worktree_path, "br_feat.txt"), "w") as f:
        f.write("branch feat\n")
    manager.commit_worktree_changes("TASK-BR-CHANGE", "br feat commit")

    # User switches to a different branch
    _run_cmd(temp_git_repo, ["git", "checkout", "-b", "user-active-branch"])

    integ = manager.integrate_task("TASK-BR-CHANGE", temp_git_repo, target_branch="master", policy=IntegrationPolicy.DIRECT_MERGE)
    assert integ.success

    # User must be returned to user-active-branch
    rc_curr, curr_br, _ = _run_cmd(temp_git_repo, ["git", "branch", "--show-current"])
    assert curr_br == "user-active-branch"

    # master branch contains the integrated commit
    rc_log, log_out, _ = _run_cmd(temp_git_repo, ["git", "log", "master", "--oneline"])
    assert "br feat commit" in log_out or "integrate task TASK-BR-CHANGE" in log_out


def test_integration_refused_on_dirty_primary_working_tree(temp_git_repo, sqlite_repo):
    """Dirty primary working tree refuses direct merge and preserves user changes."""
    repo, project, _ = sqlite_repo
    manager = WorktreeManager(repository=repo, allow_unauthorized_direct_merge_for_testing=True)

    wt = manager.allocate_worktree(temp_git_repo, "TASK-DIRTY-MERGE")
    with open(os.path.join(wt.worktree_path, "dirty_task.txt"), "w") as f:
        f.write("task content\n")
    manager.commit_worktree_changes("TASK-DIRTY-MERGE", "dirty task commit")

    # Dirty the primary working tree
    with open(os.path.join(temp_git_repo, "initial.txt"), "a") as f:
        f.write("user uncommitted edit\n")
    with open(os.path.join(temp_git_repo, "untracked_user.txt"), "w") as f:
        f.write("user untracked file\n")

    integ = manager.integrate_task("TASK-DIRTY-MERGE", temp_git_repo, target_branch="master", policy=IntegrationPolicy.DIRECT_MERGE)
    assert not integ.success
    assert integ.integration_status == "READY_FOR_INTEGRATION"
    assert "uncommitted modifications" in integ.diagnostic

    # Verify user edits are preserved intact
    with open(os.path.join(temp_git_repo, "initial.txt"), "r") as f:
        assert "user uncommitted edit" in f.read()
    assert os.path.exists(os.path.join(temp_git_repo, "untracked_user.txt"))


def test_integration_conflict_appears_after_precheck(temp_git_repo, sqlite_repo):
    """Conflict appearing after clean pre-check causes automatic merge abort and zero corruption."""
    repo, project, _ = sqlite_repo
    manager = WorktreeManager(repository=repo, allow_unauthorized_direct_merge_for_testing=True)

    wt = manager.allocate_worktree(temp_git_repo, "TASK-POST-PRECHECK")
    conflict_file_wt = os.path.join(wt.worktree_path, "shared.txt")
    with open(conflict_file_wt, "w") as f:
        f.write("task version of shared file\n")
    manager.commit_worktree_changes("TASK-POST-PRECHECK", "task shared commit")

    # Step 1: Pre-check is clean
    precheck = manager.check_integration("TASK-POST-PRECHECK", temp_git_repo, target_branch="master")
    assert precheck.success

    # Step 2: Race condition - external commit introduces conflict to master before merge
    with open(os.path.join(temp_git_repo, "shared.txt"), "w") as f:
        f.write("master conflicting version\n")
    _run_cmd(temp_git_repo, ["git", "add", "shared.txt"])
    _run_cmd(temp_git_repo, ["git", "commit", "-m", "master conflicting commit"])

    # Step 3: Direct merge executed
    integ = manager.integrate_task("TASK-POST-PRECHECK", temp_git_repo, target_branch="master", policy=IntegrationPolicy.DIRECT_MERGE)
    assert not integ.success
    assert integ.integration_status == "INTEGRATION_CONFLICT"

    # Step 4: Primary repository must be clean (merge aborted)
    rc_stat, stat_out, _ = _run_cmd(temp_git_repo, ["git", "status", "--porcelain"])
    assert stat_out.strip() == ""
    assert not os.path.exists(os.path.join(temp_git_repo, ".git", "MERGE_HEAD"))

    # Master retained its commit
    with open(os.path.join(temp_git_repo, "shared.txt"), "r") as f:
        assert f.read() == "master conflicting version\n"


def test_integration_retry_after_failure(temp_git_repo, sqlite_repo):
    """Failed integration can be retried cleanly once the blocking condition is cleared."""
    repo, project, _ = sqlite_repo
    manager = WorktreeManager(repository=repo, allow_unauthorized_direct_merge_for_testing=True)

    wt = manager.allocate_worktree(temp_git_repo, "TASK-RETRY")
    with open(os.path.join(wt.worktree_path, "retry_feat.txt"), "w") as f:
        f.write("retry content\n")
    manager.commit_worktree_changes("TASK-RETRY", "retry commit")

    # Dirty repo blocks first attempt
    with open(os.path.join(temp_git_repo, "initial.txt"), "a") as f:
        f.write("temp blocking edit\n")

    integ1 = manager.integrate_task("TASK-RETRY", temp_git_repo, target_branch="master", policy=IntegrationPolicy.DIRECT_MERGE)
    assert not integ1.success

    # Clear dirty state
    _run_cmd(temp_git_repo, ["git", "checkout", "--", "initial.txt"])

    # Retry integration
    integ2 = manager.integrate_task("TASK-RETRY", temp_git_repo, target_branch="master", policy=IntegrationPolicy.DIRECT_MERGE)
    assert integ2.success
    assert integ2.integration_status == "INTEGRATED"
    assert os.path.exists(os.path.join(temp_git_repo, "retry_feat.txt"))


# =============================================================================
# PART 3: PERSISTENCE & DEPENDENCY RECOVERY
# =============================================================================

def test_stacked_chain_a_b_c_across_restarts(temp_git_repo, sqlite_repo):
    """Stacked dependency chain A -> B -> C executes across restarts with accurate commit lineage."""
    repo, project, db_file = sqlite_repo
    manager = WorktreeManager(repository=repo, allow_unauthorized_direct_merge_for_testing=True)

    # 1. Allocate & execute Task A
    wt_a = manager.allocate_worktree(temp_git_repo, "TASK-CHAIN-A", project_id=project.id)
    with open(os.path.join(wt_a.worktree_path, "file_a.txt"), "w") as f:
        f.write("content a\n")
    _, sha_a, _ = manager.commit_worktree_changes("TASK-CHAIN-A", "commit A")
    meta_a = repo.get_worktree("TASK-CHAIN-A")
    meta_a.lifecycle_state = WorktreeLifecycleState.EXECUTION_COMPLETED
    repo.save_worktree(meta_a)

    # Simulate restart
    fresh_repo = PersistenceRepository(DatabaseManager(db_file))
    fresh_mgr = WorktreeManager(repository=fresh_repo)
    fresh_mgr.reconcile_orphaned_worktrees(temp_git_repo)

    # Verify Task A is reloaded from SQLite and is NOT marked INTEGRATED
    loaded_a = fresh_repo.get_worktree("TASK-CHAIN-A")
    assert loaded_a is not None
    assert loaded_a.lifecycle_state != WorktreeLifecycleState.INTEGRATED
    assert loaded_a.commit_sha == sha_a

    # 2. Allocate & execute Task B based on Task A's commit
    wt_b = fresh_mgr.allocate_worktree(temp_git_repo, "TASK-CHAIN-B", project_id=project.id, base_ref=sha_a)
    assert wt_b.base_commit_sha == sha_a
    assert os.path.exists(os.path.join(wt_b.worktree_path, "file_a.txt"))

    with open(os.path.join(wt_b.worktree_path, "file_b.txt"), "w") as f:
        f.write("content b\n")
    _, sha_b, _ = fresh_mgr.commit_worktree_changes("TASK-CHAIN-B", "commit B")
    meta_b = fresh_repo.get_worktree("TASK-CHAIN-B")
    meta_b.lifecycle_state = WorktreeLifecycleState.EXECUTION_COMPLETED
    fresh_repo.save_worktree(meta_b)

    # Simulate second restart
    fresh_repo2 = PersistenceRepository(DatabaseManager(db_file))
    fresh_mgr2 = WorktreeManager(repository=fresh_repo2)
    fresh_mgr2.reconcile_orphaned_worktrees(temp_git_repo)

    # 3. Allocate & execute Task C based on Task B's commit
    wt_c = fresh_mgr2.allocate_worktree(temp_git_repo, "TASK-CHAIN-C", project_id=project.id, base_ref=sha_b)
    assert wt_c.base_commit_sha == sha_b
    assert os.path.exists(os.path.join(wt_c.worktree_path, "file_a.txt"))
    assert os.path.exists(os.path.join(wt_c.worktree_path, "file_b.txt"))

    with open(os.path.join(wt_c.worktree_path, "file_c.txt"), "w") as f:
        f.write("content c\n")
    _, sha_c, _ = fresh_mgr2.commit_worktree_changes("TASK-CHAIN-C", "commit C")

    # Verify Git lineage in Task C worktree
    rc_log, log_out, _ = _run_cmd(wt_c.worktree_path, ["git", "log", "--oneline"])
    assert "commit C" in log_out
    assert "commit B" in log_out
    assert "commit A" in log_out

    # Verify invalid prerequisite commit causes explicit error
    with pytest.raises(ValueError, match="does not exist or is unreachable"):
        fresh_mgr2.allocate_worktree(
            temp_git_repo,
            "TASK-CHAIN-D",
            project_id=project.id,
            base_ref="deadbeef00000000000000000000000000000000",
        )

    # Confirm in SQLite: NONE of A, B, C are marked INTEGRATED
    for t_id in ["TASK-CHAIN-A", "TASK-CHAIN-B", "TASK-CHAIN-C"]:
        t_meta = fresh_repo2.get_worktree(t_id)
        assert t_meta.lifecycle_state != WorktreeLifecycleState.INTEGRATED
