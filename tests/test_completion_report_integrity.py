"""Tests for completion-report integrity, verification evidence fidelity, and authoritative status derivations."""

import os
import tempfile
import pytest

from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository
from src.project.models import Project
from src.service.models import ProjectStatus
from src.tasks.models import Task, TaskStatus
from src.tasks.graph import TaskGraph, GraphStatus
from src.verification.engine import VerificationEngine
from src.verification.models import VerificationResult, VerificationStatus, VerificationSpec
from src.checkpoints.manager import CheckpointManager
from src.runtime.local_action_runtime import LocalWorkspaceActionRuntime
from src.scheduler.graph_scheduler import GraphExecutionScheduler
from src.scheduler.single_task_loop import SingleTaskExecutionLoop
from src.scheduler.models import GraphExecutionStatus
from src.service.orchestrator import OrchestratorService
from src.planner.engine import PlanningEngine
from src.planner.mock_provider import MockPlannerProvider
from src.review.service import PlanReviewService
from src.review.identity import LocalOperatorIdentityProvider
from src.cli.formatters import format_project_summary, format_execution_result


def build_test_orchestrator(repo, scheduler=None):
    mock_planner = MockPlannerProvider()
    planning_engine = PlanningEngine(repo=repo, provider=mock_planner)
    review_service = PlanReviewService(
        repo=repo,
        identity_provider=LocalOperatorIdentityProvider(override_operator_id="operator@aeo.internal"),
    )
    ve = VerificationEngine()
    chk = CheckpointManager(repository=repo)
    sched = scheduler or GraphExecutionScheduler(
        repository=repo,
        runtime=LocalWorkspaceActionRuntime(),
        verification_engine=ve,
        checkpoint_manager=chk,
    )
    return OrchestratorService(
        repository=repo,
        planning_engine=planning_engine,
        review_service=review_service,
        scheduler=sched,
    )


@pytest.mark.asyncio
async def test_zero_exit_code_without_verification_fails_task():
    """An agent command returning exit code 0 does NOT prove completion if verification fails."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db = os.path.join(tmpdir, "test.db")
        repo = PersistenceRepository(DatabaseManager(db))

        proj = Project(id="PROJ-01", name="Exit Zero Test", root_path=tmpdir, specification="spec")
        repo.create_project(proj)

        t1 = Task(
            id="TASK-01",
            project_id=proj.id,
            graph_version=1,
            title="Task 1",
            description="Agent claims success but tests fail",
            verification_commands=["python -m pytest test_fake.py"],
            status=TaskStatus.READY,
        )
        graph = TaskGraph(project_id=proj.id, version=1, status=GraphStatus.APPROVED)
        graph.add_task(t1)
        repo.save_graph(graph)

        # Agent writes code that fails verification
        def fake_agent(p, w):
            return [{"action": "write_file", "path": "test_fake.py", "content": "def test_fail(): assert False\n"}]

        runtime = LocalWorkspaceActionRuntime(action_generator=fake_agent)
        ve = VerificationEngine()
        chk = CheckpointManager(repository=repo)
        loop = SingleTaskExecutionLoop(
            repository=repo,
            runtime=runtime,
            verification_engine=ve,
            checkpoint_manager=chk,
        )

        spec = VerificationSpec(name="fail_spec", commands=("python -m pytest test_fake.py",))
        updated_t1 = await loop.execute_task(
            task_id="TASK-01",
            verification_spec=spec,
            workspace_path=tmpdir,
            use_worktree=False,
        )

        assert updated_t1.status == TaskStatus.FAILED
        assert (updated_t1.metadata or {}).get("final_success") is False


def test_interrupted_unreconciled_task_reports_blocked_never_completed():
    """An interrupted task in RUNNING or VERIFYING must be reported as BLOCKED/EXECUTING, never COMPLETED."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db = os.path.join(tmpdir, "test.db")
        repo = PersistenceRepository(DatabaseManager(db))

        proj = Project(id="PROJ-02", name="Interrupted Test", root_path=tmpdir, specification="spec")
        repo.create_project(proj)

        graph = TaskGraph(project_id=proj.id, version=1, status=GraphStatus.ACTIVE)
        # Task 1 is completed
        t1 = Task(id="TASK-01", project_id=proj.id, graph_version=1, status=TaskStatus.COMPLETED)
        # Task 2 is left interrupted in VERIFYING (crash before completion)
        t2 = Task(id="TASK-02", project_id=proj.id, graph_version=1, status=TaskStatus.VERIFYING)
        graph.add_task(t1)
        graph.add_task(t2)
        repo.save_graph(graph)

        runtime = LocalWorkspaceActionRuntime()
        ve = VerificationEngine()
        chk = CheckpointManager(repository=repo)
        scheduler = GraphExecutionScheduler(
            repository=repo,
            runtime=runtime,
            verification_engine=ve,
            checkpoint_manager=chk,
        )

        # Terminal status derivation
        term_status = scheduler._determine_terminal_status(graph, budget_exhausted=False)
        assert term_status != GraphExecutionStatus.COMPLETED
        assert term_status == GraphExecutionStatus.BLOCKED

        # Project summary derivation
        orch = build_test_orchestrator(repo=repo, scheduler=scheduler)
        summary = orch.get_project_status(proj.id, version=1)
        assert summary.status != ProjectStatus.COMPLETED
        assert summary.status == ProjectStatus.EXECUTING
        assert summary.tasks_completed == 1
        assert summary.tasks_pending == 1

        formatted = format_project_summary(summary)
        assert "[EXECUTING]" in formatted
        assert "Tasks Completed:   1 / 2" in formatted


def test_failed_integration_conflict_reports_failed():
    """Integration conflict prevents completion and reports FAILED."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db = os.path.join(tmpdir, "test.db")
        repo = PersistenceRepository(DatabaseManager(db))

        proj = Project(id="PROJ-03", name="Conflict Test", root_path=tmpdir, specification="spec")
        repo.create_project(proj)

        graph = TaskGraph(project_id=proj.id, version=1, status=GraphStatus.ACTIVE)
        t1 = Task(id="TASK-01", project_id=proj.id, graph_version=1, status=TaskStatus.INTEGRATION_CONFLICT)
        graph.add_task(t1)
        repo.save_graph(graph)

        runtime = LocalWorkspaceActionRuntime()
        ve = VerificationEngine()
        chk = CheckpointManager(repository=repo)
        scheduler = GraphExecutionScheduler(
            repository=repo,
            runtime=runtime,
            verification_engine=ve,
            checkpoint_manager=chk,
        )

        term_status = scheduler._determine_terminal_status(graph, budget_exhausted=False)
        assert term_status == GraphExecutionStatus.FAILED

        orch = build_test_orchestrator(repo=repo, scheduler=scheduler)
        summary = orch.get_project_status(proj.id, version=1)
        assert summary.status == ProjectStatus.FAILED
        assert summary.tasks_failed == 1


def test_model_commentary_cannot_override_verification_failure():
    """Model-generated text claiming success cannot alter failed task or project state."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db = os.path.join(tmpdir, "test.db")
        repo = PersistenceRepository(DatabaseManager(db))

        proj = Project(id="PROJ-04", name="Override Test", root_path=tmpdir, specification="spec")
        repo.create_project(proj)

        # Verification result in SQLite is explicitly FAIL
        verif = VerificationResult(
            id="VERIF-01",
            task_id="TASK-01",
            status=VerificationStatus.FAIL,
            passed=False,
            summary="AssertionError in test_foo",
        )
        repo.create_verification_result(verif)

        # Task in SQLite has metadata with model claims
        t1 = Task(
            id="TASK-01",
            project_id=proj.id,
            graph_version=1,
            status=TaskStatus.FAILED,
            metadata={
                "model_explanation": "I successfully fixed all bugs and verified everything passes!",
                "final_success": False,
            },
        )
        graph = TaskGraph(project_id=proj.id, version=1, status=GraphStatus.ACTIVE)
        graph.add_task(t1)
        repo.save_graph(graph)

        orch = build_test_orchestrator(repo=repo)
        summary = orch.get_project_status(proj.id, version=1)

        assert summary.status == ProjectStatus.FAILED
        assert summary.tasks_completed == 0
        assert summary.tasks_failed == 1

        formatted = format_project_summary(summary)
        assert "[FAILED]" in formatted
        assert "Tasks Completed:   0 / 1" in formatted


def test_stale_verification_evidence_after_source_mutation_invalidates_completion():
    """If source files change after verification, mismatched evidence hash prevents marking COMPLETED."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db = os.path.join(tmpdir, "test.db")
        repo = PersistenceRepository(DatabaseManager(db))

        proj = Project(id="PROJ-05", name="Stale Evidence Test", root_path=tmpdir, specification="spec")
        repo.create_project(proj)

        # Verification result has evidence hash "hash_v1"
        verif = VerificationResult(
            id="VERIF-05",
            task_id="TASK-05",
            status=VerificationStatus.PASS,
            passed=True,
            summary="All tests passed",
            evidence_hash="hash_v1",
        )
        repo.create_verification_result(verif)

        # Task was left in VERIFYING state, but checkpoint has newer evidence hash "hash_v2"
        from src.checkpoints.models import Checkpoint
        chk = Checkpoint(
            id="CHK-05",
            task_id="TASK-05",
            workspace_path=tmpdir,
            git_commit_sha="commit2",
            evidence_hash="hash_v2",  # Mismatched! Source was modified after verification
        )
        repo.create_checkpoint(chk)

        t1 = Task(id="TASK-05", project_id=proj.id, graph_version=1, status=TaskStatus.VERIFYING)
        graph = TaskGraph(project_id=proj.id, version=1, status=GraphStatus.ACTIVE)
        graph.add_task(t1)
        repo.save_graph(graph)

        ve = VerificationEngine()
        chk_mgr = CheckpointManager(repository=repo)
        scheduler = GraphExecutionScheduler(
            repository=repo,
            runtime=LocalWorkspaceActionRuntime(),
            verification_engine=ve,
            checkpoint_manager=chk_mgr,
        )

        # Reconcile graph state: must NOT promote TASK-05 to COMPLETED
        scheduler.reconcile_graph_state(proj.id, version=1, workspace_path=tmpdir)

        updated_task = repo.get_task("TASK-05")
        assert updated_task is not None
        assert updated_task.status != TaskStatus.COMPLETED, "Stale verification evidence must NOT mark task COMPLETED"
        assert updated_task.status == TaskStatus.READY, f"Expected task reset to READY for re-verification, got {updated_task.status}"


def test_missing_verification_commands_cannot_produce_passing_verification():
    """A task without valid verification commands or evidence cannot be considered completed."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db = os.path.join(tmpdir, "test.db")
        repo = PersistenceRepository(DatabaseManager(db))

        proj = Project(id="PROJ-06", name="Missing Verif Test", root_path=tmpdir, specification="spec")
        repo.create_project(proj)

        # Task in READY status with NO verification results in database
        t1 = Task(id="TASK-06", project_id=proj.id, graph_version=1, status=TaskStatus.READY, verification_commands=[])
        graph = TaskGraph(project_id=proj.id, version=1, status=GraphStatus.ACTIVE)
        graph.add_task(t1)
        repo.save_graph(graph)

        orch = build_test_orchestrator(repo=repo)
        summary = orch.get_project_status(proj.id, version=1)

        assert summary.status != ProjectStatus.COMPLETED
        assert summary.tasks_completed == 0
        assert summary.tasks_pending == 1


def test_report_generation_handles_empty_or_anomalous_data_truthfully():
    """Report formatting gracefully handles anomalous projects without falsely reporting completion."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db = os.path.join(tmpdir, "test.db")
        repo = PersistenceRepository(DatabaseManager(db))

        proj = Project(id="PROJ-07", name="Empty Test", root_path=tmpdir, specification="spec")
        repo.create_project(proj)

        graph = TaskGraph(project_id=proj.id, version=1, status=GraphStatus.DRAFT)
        repo.save_graph(graph)

        orch = build_test_orchestrator(repo=repo)
        summary = orch.get_project_status(proj.id, version=1)

        assert summary.status == ProjectStatus.AWAITING_APPROVAL
        assert summary.tasks_total == 0
        assert summary.tasks_completed == 0

        formatted = format_project_summary(summary)
        assert "[AWAITING_APPROVAL]" in formatted
        assert "Tasks Completed:   0 / 0" in formatted

