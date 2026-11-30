"""Unit tests for OrchestratorService application layer."""

import pytest
import tempfile
import os
from unittest.mock import AsyncMock, MagicMock

from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository
from src.project.models import Project
from src.planner.engine import PlanningEngine
from src.planner.mock_provider import MockPlannerProvider
from src.planner.schema import ProposedPlan, ProposedTask, ProposedDependency
from src.planner.models import PlanningBudget
from src.review.service import PlanReviewService
from src.review.identity import LocalOperatorIdentityProvider
from src.review.hasher import compute_canonical_graph_hash
from src.review.models import PlanApprovalEvent, ReviewPresentation
from src.runtime.models import AgentExecutionResult, RuntimeStatus
from src.scheduler.graph_scheduler import GraphExecutionScheduler
from src.scheduler.single_task_loop import SingleTaskExecutionLoop
from src.scheduler.models import (
    GraphExecutionResult,
    GraphExecutionStatus,
    UnauthorizedGraphExecutionError,
)
from src.checkpoints.manager import CheckpointManager
from src.verification.engine import VerificationEngine
from src.verification.models import VerificationResult, VerificationStatus
from src.observability.events import OrchestrationEvent, OrchestrationEventType
from src.service.orchestrator import OrchestratorService
from src.service.models import (
    ProjectStatus,
    ProjectSummary,
    ProjectNotFoundError,
)
from src.tasks.graph import TaskGraph, GraphStatus
from src.tasks.models import Task, TaskStatus, TaskPriority


@pytest.fixture
def service_env():
    with tempfile.TemporaryDirectory() as tmp_dir:
        db_path = os.path.join(tmp_dir, "test_orchestrator.db")
        db = DatabaseManager(db_path=db_path)
        repo = PersistenceRepository(db)

        # Mock Planner Provider
        sample_plan = ProposedPlan(
            summary="Initial plan for feature delivery.",
            tasks=[
                ProposedTask(
                    id="TASK-1",
                    title="Initialize Module Structure",
                    description="Set up module directories and skeleton files.",
                    objective="Deliver functional module foundation.",
                    acceptance_criteria=["Module files created cleanly"],
                    verification_commands=["pytest tests/"],
                )
            ],
            dependencies=[],
        )
        provider = MockPlannerProvider()
        for _ in range(10):
            provider.enqueue_response(sample_plan.model_dump_json())
        planner = PlanningEngine(repo, provider)

        # Review Service
        identity_provider = LocalOperatorIdentityProvider(override_operator_id="test_operator")
        review_svc = PlanReviewService(repo, identity_provider=identity_provider)

        # Verification Engine
        verif = VerificationEngine(default_workspace_boundary=tmp_dir)
        verif.execute_verification = AsyncMock(
            return_value=VerificationResult(
                task_id="TASK-1",
                passed=True,
                status=VerificationStatus.PASS,
                summary="Pass",
            )
        )

        # Checkpoint Manager
        chk = CheckpointManager(repo)

        # Single Task Loop & Scheduler
        runtime_mock = MagicMock()
        runtime_mock.execute_task = AsyncMock(
            return_value=AgentExecutionResult(
                status=RuntimeStatus.COMPLETED,
                text_output="Task completed successfully.",
            )
        )
        loop = SingleTaskExecutionLoop(
            repository=repo,
            runtime=runtime_mock,
            verification_engine=verif,
            checkpoint_manager=chk,
        )
        scheduler = GraphExecutionScheduler(
            repository=repo,
            runtime=runtime_mock,
            verification_engine=verif,
            checkpoint_manager=chk,
            single_task_loop=loop,
        )

        events: list[OrchestrationEvent] = []

        def event_sink(e: OrchestrationEvent):
            events.append(e)

        service = OrchestratorService(
            repository=repo,
            planning_engine=planner,
            review_service=review_svc,
            scheduler=scheduler,
            event_sink=event_sink,
        )

        yield {
            "service": service,
            "repo": repo,
            "planner": planner,
            "provider": provider,
            "review": review_svc,
            "scheduler": scheduler,
            "events": events,
            "tmp_dir": tmp_dir,
        }


def test_create_project_success(service_env):
    service = service_env["service"]
    events = service_env["events"]
    tmp_dir = service_env["tmp_dir"]

    proj = service.create_project(
        name="Test Project",
        root_path=tmp_dir,
        specification="Build a tested feature.",
    )

    assert proj.id is not None
    assert proj.name == "Test Project"
    assert proj.specification == "Build a tested feature."

    created_events = [e for e in events if e.event_type == OrchestrationEventType.PROJECT_CREATED]
    assert len(created_events) == 1
    assert created_events[0].payload["project_id"] == proj.id


def test_create_project_validation_errors(service_env):
    service = service_env["service"]
    tmp_dir = service_env["tmp_dir"]

    with pytest.raises(ValueError, match="name cannot be empty"):
        service.create_project("", tmp_dir, "spec")

    with pytest.raises(ValueError, match="root path cannot be empty"):
        service.create_project("Name", "", "spec")

    with pytest.raises(ValueError, match="specification cannot be empty"):
        service.create_project("Name", tmp_dir, "")


@pytest.mark.asyncio
async def test_generate_plan_success(service_env):
    service = service_env["service"]
    tmp_dir = service_env["tmp_dir"]
    events = service_env["events"]

    proj = service.create_project("Proj", tmp_dir, "Build a feature.")
    graph, resp = await service.generate_plan(proj.id)

    assert graph.project_id == proj.id
    assert graph.version == 1
    assert graph.status == GraphStatus.DRAFT
    assert "TASK-1" in graph.tasks

    # Verify project metadata updated
    reloaded_proj = service.get_project(proj.id)
    assert reloaded_proj.metadata.get("active_graph_version") == 1

    plan_ready = [e for e in events if e.event_type == OrchestrationEventType.PROJECT_PLAN_READY]
    assert len(plan_ready) == 1


@pytest.mark.asyncio
async def test_generate_plan_unknown_project(service_env):
    service = service_env["service"]
    with pytest.raises(ProjectNotFoundError):
        await service.generate_plan("non-existent-proj")


@pytest.mark.asyncio
async def test_get_plan_and_review(service_env):
    service = service_env["service"]
    tmp_dir = service_env["tmp_dir"]

    proj = service.create_project("Proj", tmp_dir, "Spec")
    await service.generate_plan(proj.id)

    plan = service.get_plan(proj.id, 1)
    assert plan.version == 1
    assert "TASK-1" in plan.tasks

    presentation = service.get_plan_review(proj.id, 1)
    assert isinstance(presentation, ReviewPresentation)
    assert presentation.content_hash != ""
    assert presentation.tasks_count == 1


@pytest.mark.asyncio
async def test_approve_plan_and_events(service_env):
    service = service_env["service"]
    tmp_dir = service_env["tmp_dir"]
    events = service_env["events"]

    proj = service.create_project("Proj", tmp_dir, "Spec")
    await service.generate_plan(proj.id)

    presentation = service.get_plan_review(proj.id, 1)
    graph, event = service.approve_plan(
        proj.id,
        1,
        expected_content_hash=presentation.content_hash,
        notes="Approved by lead",
        reviewer_name="lead_eng",
    )

    assert graph.status == GraphStatus.APPROVED
    assert isinstance(event, PlanApprovalEvent)
    assert event.reviewer_id == "lead_eng"

    approved_events = [e for e in events if e.event_type == OrchestrationEventType.PROJECT_APPROVED]
    assert len(approved_events) == 1


@pytest.mark.asyncio
async def test_reject_and_request_changes(service_env):
    service = service_env["service"]
    tmp_dir = service_env["tmp_dir"]

    proj = service.create_project("Proj", tmp_dir, "Spec")
    await service.generate_plan(proj.id)

    # Reject
    graph, event = service.reject_plan(proj.id, 1, reason="Insufficient depth")
    assert graph.status == GraphStatus.REJECTED

    # Request changes on v2
    await service.generate_plan(proj.id)
    graph2, event2 = service.request_changes(proj.id, 2, feedback="Add unit tests")
    assert graph2.status == GraphStatus.REJECTED


@pytest.mark.asyncio
async def test_execute_project_requires_approval(service_env):
    service = service_env["service"]
    tmp_dir = service_env["tmp_dir"]

    proj = service.create_project("Proj", tmp_dir, "Spec")
    await service.generate_plan(proj.id)

    # Executing unapproved DRAFT must raise UnauthorizedGraphExecutionError
    with pytest.raises(UnauthorizedGraphExecutionError):
        await service.execute_project(proj.id, 1)


@pytest.mark.asyncio
async def test_execute_and_resume_project(service_env):
    service = service_env["service"]
    tmp_dir = service_env["tmp_dir"]
    events = service_env["events"]

    proj = service.create_project("Proj", tmp_dir, "Spec")
    await service.generate_plan(proj.id)

    presentation = service.get_plan_review(proj.id, 1)
    service.approve_plan(proj.id, 1, presentation.content_hash)

    # Execute
    res = await service.execute_project(proj.id, 1)
    assert res.status == GraphExecutionStatus.COMPLETED

    # Resume (idempotent on completed)
    resume_res = await service.resume_project(proj.id, 1)
    assert resume_res.status == GraphExecutionStatus.COMPLETED

    resumed_events = [e for e in events if e.event_type == OrchestrationEventType.PROJECT_RESUMED]
    assert len(resumed_events) == 1


@pytest.mark.asyncio
async def test_get_project_status_derivation(service_env):
    service = service_env["service"]
    repo = service_env["repo"]
    tmp_dir = service_env["tmp_dir"]

    # 1. Created
    proj = service.create_project("Proj", tmp_dir, "Spec")
    status = service.get_project_status(proj.id)
    assert status.status == ProjectStatus.CREATED
    assert status.tasks_total == 0

    # 2. Awaiting Approval (DRAFT)
    await service.generate_plan(proj.id)
    status = service.get_project_status(proj.id)
    assert status.status == ProjectStatus.AWAITING_APPROVAL
    assert status.tasks_total == 1

    # 3. Approved
    pres = service.get_plan_review(proj.id, 1)
    service.approve_plan(proj.id, 1, pres.content_hash)
    status = service.get_project_status(proj.id)
    assert status.status == ProjectStatus.APPROVED

    # 4. Completed
    repo.update_graph_status(proj.id, 1, GraphStatus.ACTIVE)
    repo.transition_task_status("TASK-1", TaskStatus.READY)
    repo.transition_task_status("TASK-1", TaskStatus.RUNNING)
    repo.transition_task_status("TASK-1", TaskStatus.VERIFYING)
    repo.transition_task_status("TASK-1", TaskStatus.COMPLETED)
    status = service.get_project_status(proj.id)
    assert status.status == ProjectStatus.COMPLETED
    assert status.tasks_completed == 1


@pytest.mark.asyncio
async def test_get_execution_status_summary(service_env):
    service = service_env["service"]
    tmp_dir = service_env["tmp_dir"]

    proj = service.create_project("Proj", tmp_dir, "Spec")
    await service.generate_plan(proj.id)

    status_dict = service.get_execution_status(proj.id, 1)
    assert "summary" in status_dict
    assert "tasks" in status_dict
    assert "TASK-1" in status_dict["tasks"]
    assert status_dict["tasks"]["TASK-1"]["status"] == "PENDING"
