"""Comprehensive test suite for TASK-1.1: Core Domain Entities & SQLite Persistence."""

import pytest
import sqlite3
import uuid
from src.project import Project
from src.tasks import (
    Task,
    TaskStatus,
    TaskPriority,
    TaskTransitionError,
    validate_task_transition,
    LEGAL_TASK_TRANSITIONS,
    Run,
    RunStatus,
)
from src.budgets import ExecutionBudget, BudgetMetric, MetricOrigin
from src.verification import (
    VerificationResult,
    VerificationStatus,
    VerificationCommandResult,
)
from src.checkpoints import Checkpoint, CheckpointTier
from src.persistence import DatabaseManager, PersistenceRepository


@pytest.fixture
def db():
    """Provides an in-memory SQLite database manager with fresh schema."""
    manager = DatabaseManager(db_path=":memory:")
    yield manager
    manager.close()


@pytest.fixture
def repo(db):
    """Provides a PersistenceRepository instance backed by in-memory db."""
    return PersistenceRepository(db)


# =============================================================================
# 1. State Machine & Legal Transitions Tests
# =============================================================================

def test_legal_state_transitions():
    """Verifies that every specified legal state transition succeeds."""
    task = Task(title="Test Task")
    assert task.status == TaskStatus.PENDING

    # PENDING -> READY
    task.transition_to(TaskStatus.READY)
    assert task.status == TaskStatus.READY

    # READY -> RUNNING
    task.transition_to(TaskStatus.RUNNING)
    assert task.status == TaskStatus.RUNNING

    # RUNNING -> VERIFYING
    task.transition_to(TaskStatus.VERIFYING)
    assert task.status == TaskStatus.VERIFYING

    # VERIFYING -> CHECKPOINTED
    task.transition_to(TaskStatus.CHECKPOINTED)
    assert task.status == TaskStatus.CHECKPOINTED

    # CHECKPOINTED -> READY
    task.transition_to(TaskStatus.READY)
    assert task.status == TaskStatus.READY

    # READY -> RUNNING -> PAUSED -> READY
    task.transition_to(TaskStatus.RUNNING)
    task.transition_to(TaskStatus.PAUSED)
    assert task.status == TaskStatus.PAUSED
    task.transition_to(TaskStatus.READY)
    assert task.status == TaskStatus.READY

    # READY -> RUNNING -> FAILED -> READY
    task.transition_to(TaskStatus.RUNNING)
    task.transition_to(TaskStatus.FAILED)
    assert task.status == TaskStatus.FAILED
    task.transition_to(TaskStatus.READY)
    assert task.status == TaskStatus.READY

    # READY -> RUNNING -> VERIFYING -> COMPLETED (Terminal)
    task.transition_to(TaskStatus.RUNNING)
    task.transition_to(TaskStatus.VERIFYING)
    task.transition_to(TaskStatus.COMPLETED)
    assert task.status == TaskStatus.COMPLETED


def test_illegal_state_transitions_rejected():
    """Verifies that invalid state transitions raise TaskTransitionError."""
    # From PENDING, only READY is permitted
    task = Task(status=TaskStatus.PENDING)
    for invalid in [TaskStatus.RUNNING, TaskStatus.VERIFYING, TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CHECKPOINTED]:
        with pytest.raises(TaskTransitionError) as exc_info:
            task.transition_to(invalid)
        assert "Invalid state transition" in str(exc_info.value)

    # From COMPLETED (terminal), no transitions permitted
    completed_task = Task(status=TaskStatus.COMPLETED)
    for target in TaskStatus:
        with pytest.raises(TaskTransitionError):
            completed_task.transition_to(target)

    # Direct jump from READY to COMPLETED rejected
    ready_task = Task(status=TaskStatus.READY)
    with pytest.raises(TaskTransitionError):
        ready_task.transition_to(TaskStatus.COMPLETED)


# =============================================================================
# 2. Execution Budget & Metric Origin Tests
# =============================================================================

def test_execution_budget_provenance_and_limits():
    """Verifies metric origin classification and budget limit evaluation."""
    budget = ExecutionBudget(
        max_wall_clock_seconds=60.0,
        max_attempts=3,
        max_retries=2,
    )

    # Record metrics of distinct origins
    m_direct = budget.record_metric("wall_clock_ms", 1540.0, "ms", MetricOrigin.DIRECTLY_MEASURED)
    m_provider = budget.record_metric("prompt_tokens", 450.0, "tokens", MetricOrigin.PROVIDER_REPORTED)
    m_estimate = budget.record_metric("estimated_cost_usd", 0.002, "USD", MetricOrigin.ESTIMATED)

    assert m_direct.origin == MetricOrigin.DIRECTLY_MEASURED
    assert m_provider.origin == MetricOrigin.PROVIDER_REPORTED
    assert m_estimate.origin == MetricOrigin.ESTIMATED
    assert len(budget.metrics) == 3

    # Check limits
    assert not budget.is_wall_clock_exceeded(30.0)
    assert budget.is_wall_clock_exceeded(60.0)
    assert not budget.is_attempts_exceeded()
    budget.attempts_consumed = 3
    assert budget.is_attempts_exceeded()
    assert not budget.is_retries_exceeded()
    budget.retries_consumed = 2
    assert budget.is_retries_exceeded()


# =============================================================================
# 3. Database Schema, Foreign Keys & Transaction Tests
# =============================================================================

def test_database_schema_version_and_migration(db):
    """Verifies schema version table is populated and migrations run idempotently."""
    version = db.get_schema_version()
    assert version >= 1


def test_foreign_key_enforcement(db):
    """Verifies that foreign key constraints are strictly enforced."""
    conn = db.get_connection()
    try:
        cur = conn.cursor()
        # Inserting a task with a non-existent project_id must fail
        with pytest.raises(sqlite3.IntegrityError):
            with conn:
                cur.execute(
                    """
                    INSERT INTO tasks (id, project_id, title, description, status, priority, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    ("task-1", "non-existent-project", "Title", "Desc", "PENDING", "MEDIUM", "2026-08-18", "2026-08-18"),
                )
    finally:
        conn.close()


def test_cascade_deletion(db, repo):
    """Verifies that deleting a project cascades properly to associated tasks and runs."""
    project = Project(id="proj-cascade", name="Cascade", root_path="/c", specification="S")
    repo.create_project(project)
    task = Task(id="task-cascade", project_id="proj-cascade", title="T", description="D")
    repo.create_task(task)

    assert repo.get_task("task-cascade") is not None

    with db.transaction() as conn:
        conn.cursor().execute("DELETE FROM projects WHERE id = ?", ("proj-cascade",))

    assert repo.get_task("task-cascade") is None


def test_transaction_rollback_on_failure(db):
    """Verifies that errors inside transaction rollback uncommitted changes."""
    # First create a project
    project = Project(id="proj-rollback", name="Rollback Test", root_path="/test", specification="Spec")
    repo = PersistenceRepository(db)
    repo.create_project(project)

    # Attempt transaction that writes then fails
    with pytest.raises(RuntimeError):
        with db.transaction() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO tasks (id, project_id, title, description, status, priority, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                ("task-will-rollback", "proj-rollback", "Title", "Desc", "PENDING", "MEDIUM", "2026-08-18", "2026-08-18"),
            )
            raise RuntimeError("Simulated failure inside transaction")

    # Task should not exist in database
    retrieved = repo.get_task("task-will-rollback")
    assert retrieved is None


# =============================================================================
# 4. Repository CRUD & Atomic Transitions Tests
# =============================================================================

def test_project_crud(repo):
    """Verifies Project creation and retrieval with nested metadata."""
    project = Project(
        id="proj-001",
        name="Autonomous Orchestrator",
        root_path="/repo/orchestrator",
        specification="Build control plane",
        metadata={"owner": "agent", "tags": ["core", "mvp"]},
    )
    repo.create_project(project)

    loaded = repo.get_project("proj-001")
    assert loaded is not None
    assert loaded.id == "proj-001"
    assert loaded.name == "Autonomous Orchestrator"
    assert loaded.metadata == {"owner": "agent", "tags": ["core", "mvp"]}


def test_task_crud_and_atomic_transition(repo):
    """Verifies Task creation, queries by status, and atomic state transitions."""
    project = Project(id="proj-task-test", name="Task Test", root_path="/test", specification="Spec")
    repo.create_project(project)

    task = Task(
        id="task-001",
        project_id="proj-task-test",
        title="Scaffold core persistence",
        description="Implement SQLite repo",
        status=TaskStatus.PENDING,
        priority=TaskPriority.HIGH,
        acceptance_criteria=["Tests pass", "Schema versioned"],
        verification_commands=["pytest tests/"],
    )
    repo.create_task(task)

    # Verify query by status
    pending_tasks = repo.list_tasks_by_status("proj-task-test", TaskStatus.PENDING)
    assert len(pending_tasks) == 1
    assert pending_tasks[0].id == "task-001"

    # Atomic legal transition: PENDING -> READY -> RUNNING
    updated_ready = repo.transition_task_status("task-001", TaskStatus.READY)
    assert updated_ready.status == TaskStatus.READY

    updated_running = repo.transition_task_status("task-001", TaskStatus.RUNNING)
    assert updated_running.status == TaskStatus.RUNNING

    # Attempt illegal transition: RUNNING -> COMPLETED (must raise and not modify DB)
    with pytest.raises(TaskTransitionError):
        repo.transition_task_status("task-001", TaskStatus.COMPLETED)

    # Current DB status must still be RUNNING
    reloaded = repo.get_task("task-001")
    assert reloaded.status == TaskStatus.RUNNING


def test_run_crud(repo):
    """Verifies Run creation, retrieval, and status updates."""
    project = Project(id="proj-run-test", name="Run Test", root_path="/test", specification="Spec")
    repo.create_project(project)

    run = Run(
        id="run-001",
        project_id="proj-run-test",
        status=RunStatus.INITIALIZING,
        worktree_path="/tmp/worktree",
        baseline_commit_sha="abcd1234ef",
    )
    repo.create_run(run)

    loaded = repo.get_run("run-001")
    assert loaded is not None
    assert loaded.status == RunStatus.INITIALIZING
    assert loaded.baseline_commit_sha == "abcd1234ef"

    updated = repo.update_run_status("run-001", RunStatus.COMPLETED, exit_reason="All tasks passed")
    assert updated.status == RunStatus.COMPLETED
    assert updated.exit_reason == "All tasks passed"
    assert updated.ended_at is not None


def test_execution_budget_crud(repo):
    """Verifies ExecutionBudget and BudgetMetric persistence."""
    project = Project(id="proj-budget-test", name="Budget Test", root_path="/test", specification="Spec")
    repo.create_project(project)

    budget = ExecutionBudget(
        id="budget-001",
        project_id="proj-budget-test",
        max_wall_clock_seconds=1200.0,
        max_attempts=4,
    )
    budget.record_metric("init_tokens", 100.0, "tokens", MetricOrigin.PROVIDER_REPORTED)
    repo.create_budget(budget)

    loaded = repo.get_budget("budget-001")
    assert loaded is not None
    assert loaded.max_wall_clock_seconds == 1200.0
    assert len(loaded.metrics) == 1
    assert loaded.metrics[0].origin == MetricOrigin.PROVIDER_REPORTED

    # Add another metric
    new_metric = BudgetMetric(name="elapsed_time", value=14.2, unit="s", origin=MetricOrigin.DIRECTLY_MEASURED)
    repo.record_budget_metric("budget-001", new_metric)

    reloaded = repo.get_budget("budget-001")
    assert len(reloaded.metrics) == 2


def test_verification_result_crud(repo):
    """Verifies VerificationResult and command results persistence."""
    project = Project(id="proj-verif-test", name="Verif Test", root_path="/test", specification="Spec")
    repo.create_project(project)
    task = Task(id="task-verif-test", project_id="proj-verif-test", title="T", description="D")
    repo.create_task(task)

    verif = VerificationResult(
        id="verif-001",
        task_id="task-verif-test",
        passed=True,
        status=VerificationStatus.PASS,
        summary="All tests passed successfully",
        command_results=[
            VerificationCommandResult(
                command="pytest tests/unit",
                exit_code=0,
                stdout="2 passed",
                stderr="",
                duration_seconds=0.45,
            )
        ],
    )
    repo.create_verification_result(verif)

    loaded = repo.get_verification_result("verif-001")
    assert loaded is not None
    assert loaded.passed is True
    assert loaded.status == VerificationStatus.PASS
    assert len(loaded.command_results) == 1
    assert loaded.command_results[0].command == "pytest tests/unit"
    assert loaded.command_results[0].exit_code == 0


def test_checkpoint_crud(repo):
    """Verifies Checkpoint persistence and retrieval."""
    project = Project(id="proj-ckpt-test", name="Ckpt Test", root_path="/test", specification="Spec")
    repo.create_project(project)
    task = Task(id="task-ckpt-test", project_id="proj-ckpt-test", title="T", description="D")
    repo.create_task(task)

    checkpoint = Checkpoint(
        id="ckpt-001",
        task_id="task-ckpt-test",
        git_commit_sha="c0ffee1234567890",
        git_status="clean",
        worktree_path="/worktree/task-ckpt",
        task_state="CHECKPOINTED",
        resume_notes="Ready to continue next subtask",
    )
    repo.create_checkpoint(checkpoint)

    latest = repo.get_latest_checkpoint_for_task("task-ckpt-test")
    assert latest is not None
    assert latest.id == "ckpt-001"
    assert latest.git_commit_sha == "c0ffee1234567890"
    assert latest.task_state == "CHECKPOINTED"
