"""Exhaustive test suite for TASK-1.4: Checkpointing and 3-Tier State Recovery Subsystem."""

import os
import subprocess
import pytest
from src.checkpoints import (
    Checkpoint,
    CheckpointManager,
    CheckpointTier,
    GitSnapshot,
    RecoveryResult,
    RecoveryStatus,
    ThreeTierRecoveryEngine,
    WorkspaceOwnership,
    capture_git_snapshot,
    safe_worktree_reconcile,
)
from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository
from src.project.models import Project
from src.tasks.models import Task, TaskStatus
from src.verification.models import VerificationResult


def init_git_repo(path: str) -> str:
    """Helper to initialize a real git repository in a temp directory and return initial commit SHA."""
    subprocess.run(["git", "init"], cwd=path, capture_output=True, check=True)
    subprocess.run(["git", "config", "user.email", "tester@example.com"], cwd=path, capture_output=True, check=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=path, capture_output=True, check=True)

    dummy_file = os.path.join(path, "README.md")
    with open(dummy_file, "w", encoding="utf-8") as f:
        f.write("# Test Repo\nInitial content\n")

    subprocess.run(["git", "add", "README.md"], cwd=path, capture_output=True, check=True)
    subprocess.run(["git", "commit", "-m", "initial commit"], cwd=path, capture_output=True, check=True)

    proc = subprocess.run(["git", "rev-parse", "HEAD"], cwd=path, capture_output=True, text=True, check=True)
    return proc.stdout.strip()


@pytest.fixture
def repo_and_db(tmp_path):
    """Provides an isolated PersistenceRepository and DatabaseManager."""
    db_path = str(tmp_path / "test_checkpoints.db")
    db = DatabaseManager(db_path=db_path)
    repo = PersistenceRepository(db)
    yield repo, db
    db.close()


@pytest.fixture
def test_git_workspace(tmp_path):
    """Creates a real isolated Git repository for workspace testing."""
    ws = tmp_path / "test_workspace"
    ws.mkdir(parents=True, exist_ok=True)
    initial_sha = init_git_repo(str(ws))
    return str(ws), initial_sha


# =============================================================================
# 1. Checkpoint Creation & Snapshot Capture Tests
# =============================================================================

def test_checkpoint_creation(test_git_workspace, repo_and_db):
    """Verifies baseline Git snapshot capture, metadata structure, and initial fields."""
    ws_path, initial_sha = test_git_workspace
    repo, _ = repo_and_db
    mgr = CheckpointManager(repo)

    # Setup project and task in DB
    proj = Project(id="p-chk-1", name="Proj", root_path=ws_path, specification="Spec")
    repo.create_project(proj)
    task = Task(id="t-chk-1", project_id="p-chk-1", title="Task 1", description="Desc")
    repo.create_task(task)
    v_res = VerificationResult(id="verif-123", task_id="t-chk-1", passed=True)
    repo.create_verification_result(v_res)

    chk = mgr.create_checkpoint(
        task_id="t-chk-1",
        workspace_path=ws_path,
        ownership=WorkspaceOwnership.PRIMARY_USER_WORKSPACE,
        task_state="CHECKPOINTED",
        run_status="ACTIVE",
        attempt_count=1,
        verification_result_id="verif-123",
        evidence_hash="sha256_mock_evidence_hash",
        resume_notes="Interrupted during verification",
    )

    assert chk.task_id == "t-chk-1"
    assert chk.git_commit_sha == initial_sha
    assert chk.git_status == "clean"
    assert chk.workspace_ownership == WorkspaceOwnership.PRIMARY_USER_WORKSPACE
    assert chk.evidence_hash == "sha256_mock_evidence_hash"
    assert chk.verification_result_id == "verif-123"


def test_checkpoint_persistence_and_reload_after_restart(test_git_workspace, repo_and_db, tmp_path):
    """Verifies that checkpoints persist across process / repository restarts."""
    ws_path, initial_sha = test_git_workspace
    repo, db = repo_and_db
    mgr = CheckpointManager(repo)

    proj = Project(id="p-chk-2", name="Proj 2", root_path=ws_path, specification="Spec")
    repo.create_project(proj)
    task = Task(id="t-chk-2", project_id="p-chk-2", title="Task 2", description="Desc")
    repo.create_task(task)

    chk = mgr.create_checkpoint(
        task_id="t-chk-2",
        workspace_path=ws_path,
        ownership=WorkspaceOwnership.ORCHESTRATOR_OWNED_WORKTREE,
        task_state="CHECKPOINTED",
        attempt_count=2,
        evidence_hash="hash_persist_999",
        resume_notes="Persisted state test",
    )

    # Reconnect using a new repository instance
    new_repo = PersistenceRepository(db)
    new_mgr = CheckpointManager(new_repo)

    loaded = new_mgr.load_latest_checkpoint("t-chk-2")
    assert loaded is not None
    assert loaded.id == chk.id
    assert loaded.git_commit_sha == initial_sha
    assert loaded.workspace_ownership == WorkspaceOwnership.ORCHESTRATOR_OWNED_WORKTREE
    assert loaded.evidence_hash == "hash_persist_999"
    assert loaded.attempt_count == 2


# =============================================================================
# 2. Workspace Ownership Safety & Destructive Guard Tests
# =============================================================================

def test_primary_workspace_marked_non_destructive(test_git_workspace):
    """Verifies that safe_worktree_reconcile strictly refuses reset on PRIMARY_USER_WORKSPACE."""
    ws_path, initial_sha = test_git_workspace

    success, message = safe_worktree_reconcile(
        worktree_path=ws_path,
        target_sha=initial_sha,
        ownership=WorkspaceOwnership.PRIMARY_USER_WORKSPACE,
    )

    assert success is False
    assert "strictly prohibited on PRIMARY_USER_WORKSPACE" in message


def test_orchestrator_worktree_valid_recovery(test_git_workspace):
    """Verifies that ORCHESTRATOR_OWNED_WORKTREE permits automated reset and clean."""
    ws_path, initial_sha = test_git_workspace

    # Make worktree dirty with uncommitted file and modified file
    with open(os.path.join(ws_path, "README.md"), "a", encoding="utf-8") as f:
        f.write("dirty uncommitted change\n")

    with open(os.path.join(ws_path, "untracked.txt"), "w", encoding="utf-8") as f:
        f.write("untracked temp file\n")

    snap_dirty = capture_git_snapshot(ws_path)
    assert snap_dirty.is_dirty is True
    assert len(snap_dirty.untracked_files) == 1

    # Execute safe reconciliation on orchestrator worktree
    success, msg = safe_worktree_reconcile(
        worktree_path=ws_path,
        target_sha=initial_sha,
        ownership=WorkspaceOwnership.ORCHESTRATOR_OWNED_WORKTREE,
    )

    assert success is True
    assert "Successfully reconciled orchestrator worktree" in msg

    # Verify worktree is pristine again
    snap_clean = capture_git_snapshot(ws_path)
    assert snap_clean.is_dirty is False
    assert snap_clean.commit_sha == initial_sha
    assert not os.path.exists(os.path.join(ws_path, "untracked.txt"))


# =============================================================================
# 3. Git Status & Mismatch Detection Tests
# =============================================================================

def test_head_mismatch_detection_on_primary_workspace(test_git_workspace, repo_and_db):
    """Verifies that HEAD SHA mismatch on primary workspace results in MISMATCH_DETECTED without reset."""
    ws_path, initial_sha = test_git_workspace
    repo, _ = repo_and_db
    mgr = CheckpointManager(repo)

    proj = Project(id="p-chk-3", name="P3", root_path=ws_path, specification="Spec")
    repo.create_project(proj)
    task = Task(id="t-chk-3", project_id="p-chk-3", title="T3", description="D3")
    repo.create_task(task)

    chk = mgr.create_checkpoint(
        task_id="t-chk-3",
        workspace_path=ws_path,
        ownership=WorkspaceOwnership.PRIMARY_USER_WORKSPACE,
    )

    # Commit a new change on the primary workspace to advance HEAD
    with open(os.path.join(ws_path, "new_file.txt"), "w") as f:
        f.write("hello")
    subprocess.run(["git", "add", "new_file.txt"], cwd=ws_path, capture_output=True, check=True)
    subprocess.run(["git", "commit", "-m", "advance head"], cwd=ws_path, capture_output=True, check=True)

    # Evaluate reconciliation
    result = mgr.reconcile_git_workspace(chk)

    assert result.status == RecoveryStatus.MISMATCH_DETECTED
    assert result.safe_to_resume is False
    assert "HEAD SHA mismatch" in result.diagnostic


def test_dirty_workspace_detection_on_primary_workspace(test_git_workspace, repo_and_db):
    """Verifies that uncommitted modifications on primary workspace are detected and block automated resume."""
    ws_path, initial_sha = test_git_workspace
    repo, _ = repo_and_db
    mgr = CheckpointManager(repo)

    proj = Project(id="p-chk-4", name="P4", root_path=ws_path, specification="Spec")
    repo.create_project(proj)
    task = Task(id="t-chk-4", project_id="p-chk-4", title="T4", description="D4")
    repo.create_task(task)

    chk = mgr.create_checkpoint(
        task_id="t-chk-4",
        workspace_path=ws_path,
        ownership=WorkspaceOwnership.PRIMARY_USER_WORKSPACE,
    )

    # Make uncommitted edit
    with open(os.path.join(ws_path, "README.md"), "a") as f:
        f.write("uncommitted local edits\n")

    result = mgr.reconcile_git_workspace(chk)

    assert result.status == RecoveryStatus.DIRTY_WORKSPACE_BLOCKED
    assert result.safe_to_resume is False
    assert "uncommitted changes" in result.diagnostic


def test_untracked_file_detection(test_git_workspace):
    """Verifies that untracked files are captured and flagged as dirty."""
    ws_path, _ = test_git_workspace

    with open(os.path.join(ws_path, "scratch_scratch.tmp"), "w") as f:
        f.write("temp")

    snap = capture_git_snapshot(ws_path)
    assert snap.is_dirty is True
    assert "scratch_scratch.tmp" in snap.untracked_files


def test_corrupted_or_missing_workspace_path(repo_and_db):
    """Verifies that non-existent workspace paths return safe diagnostics without crashing."""
    repo, _ = repo_and_db
    snap = capture_git_snapshot("C:/non/existent/path/that/does/not/exist")
    assert snap.is_dirty is True
    assert snap.status_porcelain == "REPOSITORY_PATH_NOT_FOUND"


# =============================================================================
# 4. Three-Tier State Reconstruction Tests
# =============================================================================

def test_tier_b_reconstruction_without_native_session(test_git_workspace, repo_and_db):
    """Verifies that authoritative task state is reconstructed from SQLite without Tier A native session."""
    ws_path, initial_sha = test_git_workspace
    repo, _ = repo_and_db
    mgr = CheckpointManager(repo)

    proj = Project(id="p-chk-5", name="P5", root_path=ws_path, specification="Spec")
    repo.create_project(proj)
    task = Task(id="t-chk-5", project_id="p-chk-5", title="Build Feature X", description="Desc")
    repo.create_task(task)
    v_res = VerificationResult(id="v-res-999", task_id="t-chk-5", passed=True)
    repo.create_verification_result(v_res)

    mgr.create_checkpoint(
        task_id="t-chk-5",
        workspace_path=ws_path,
        ownership=WorkspaceOwnership.PRIMARY_USER_WORKSPACE,
        attempt_count=3,
        verification_result_id="v-res-999",
        evidence_hash="sha256_verif_999",
        resume_notes="Reconstruct from DB",
        tier_a_available=False,
    )

    # Reconstruct state
    reconstructed = mgr.reconstruct_task_context("t-chk-5")

    assert reconstructed is not None
    assert reconstructed.task_id == "t-chk-5"
    assert reconstructed.task_title == "Build Feature X"
    assert reconstructed.attempt_count == 3
    assert reconstructed.baseline_commit_sha == initial_sha
    assert reconstructed.verification_result_id == "v-res-999"
    assert reconstructed.evidence_hash == "sha256_verif_999"
    assert reconstructed.resume_notes == "Reconstruct from DB"


def test_tier_b_inconsistent_with_git_safe_tier_c_path(test_git_workspace, repo_and_db):
    """Verifies that if Tier B state is loaded but physical Git state is dirty on primary workspace, resume is halted."""
    ws_path, initial_sha = test_git_workspace
    repo, _ = repo_and_db
    mgr = CheckpointManager(repo)

    proj = Project(id="p-chk-6", name="P6", root_path=ws_path, specification="Spec")
    repo.create_project(proj)
    task = Task(id="t-chk-6", project_id="p-chk-6", title="T6", description="D6")
    repo.create_task(task)

    chk = mgr.create_checkpoint(
        task_id="t-chk-6",
        workspace_path=ws_path,
        ownership=WorkspaceOwnership.PRIMARY_USER_WORKSPACE,
    )

    # Dirty the workspace
    with open(os.path.join(ws_path, "local_edit.txt"), "w") as f:
        f.write("local user work")

    tier_b_ctx = mgr.reconstruct_task_context("t-chk-6")
    assert tier_b_ctx is not None

    tier_c_result = mgr.reconcile_git_workspace(chk)
    assert tier_c_result.safe_to_resume is False
    assert tier_c_result.status == RecoveryStatus.DIRTY_WORKSPACE_BLOCKED


def test_no_destructive_git_command_against_primary_workspace(test_git_workspace, repo_and_db):
    """Verifies absolute invariant: user edits in primary workspace are NEVER destroyed by recovery."""
    ws_path, initial_sha = test_git_workspace
    repo, _ = repo_and_db
    mgr = CheckpointManager(repo)

    proj = Project(id="p-chk-7", name="P7", root_path=ws_path, specification="Spec")
    repo.create_project(proj)
    task = Task(id="t-chk-7", project_id="p-chk-7", title="T7", description="D7")
    repo.create_task(task)

    chk = mgr.create_checkpoint(
        task_id="t-chk-7",
        workspace_path=ws_path,
        ownership=WorkspaceOwnership.PRIMARY_USER_WORKSPACE,
    )

    # User adds valuable work before recovery runs
    valuable_file = os.path.join(ws_path, "valuable_user_work.py")
    with open(valuable_file, "w") as f:
        f.write("def my_important_feature(): pass\n")

    res = mgr.reconcile_git_workspace(chk)

    assert res.safe_to_resume is False
    assert os.path.exists(valuable_file)  # Invariant: User work must still exist!
    with open(valuable_file, "r") as f:
        assert "my_important_feature" in f.read()
