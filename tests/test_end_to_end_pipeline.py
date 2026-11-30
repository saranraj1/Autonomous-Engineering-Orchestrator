"""Comprehensive End-to-End Pipeline Integration Tests.

Verifies the entire Autonomous Engineering Orchestrator control-plane workflow:
Specification -> PlanningEngine -> TaskGraph -> PlanReviewService -> GraphExecutionScheduler
-> VerificationEngine -> CheckpointManager -> PersistenceRepository.
"""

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
from src.service.models import ProjectStatus, ProjectSummary
from src.tasks.graph import TaskGraph, GraphStatus
from src.tasks.models import Task, TaskStatus, TaskPriority


@pytest.fixture
def e2e_pipeline_factory():
    """Factory fixture creating test infrastructure with customizable mock plan and verification responses."""
    def _create(plan: ProposedPlan, verif_mock_fn=None):
        tmp_dir = tempfile.mkdtemp()
        db_path = os.path.join(tmp_dir, "e2e_test.db")
        db = DatabaseManager(db_path=db_path)
        repo = PersistenceRepository(db)

        # Provider and Planning Engine
        provider = MockPlannerProvider()
        for _ in range(10):
            provider.enqueue_response(plan.model_dump_json())
        planner = PlanningEngine(repo, provider)

        # Review Service
        id_provider = LocalOperatorIdentityProvider(override_operator_id="e2e_lead")
        review_svc = PlanReviewService(repo, identity_provider=id_provider)

        # Verification Engine
        verif = VerificationEngine(default_workspace_boundary=tmp_dir)
        if verif_mock_fn:
            verif.execute_verification = verif_mock_fn
        else:
            verif.execute_verification = AsyncMock(
                side_effect=lambda task_id, spec, workspace_boundary=None, run_id=None, **kwargs: VerificationResult(
                    task_id=task_id,
                    passed=True,
                    status=VerificationStatus.PASS,
                    summary=f"Verified {task_id}",
                    evidence_hash=f"hash_{task_id}",
                )
            )

        # Checkpoint Manager
        chk = CheckpointManager(repo)

        # Single Task Loop & Scheduler
        runtime_mock = MagicMock()
        runtime_mock.execute_task = AsyncMock(
            return_value=AgentExecutionResult(
                status=RuntimeStatus.COMPLETED,
                text_output="Completed mock action.",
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

        return {
            "service": service,
            "repo": repo,
            "db_path": db_path,
            "planner": planner,
            "review": review_svc,
            "scheduler": scheduler,
            "events": events,
            "tmp_dir": tmp_dir,
            "loop": loop,
            "verif": verif,
            "chk": chk,
        }

    return _create


@pytest.mark.asyncio
async def test_e2e_full_lifecycle_single_task(e2e_pipeline_factory):
    """Verifies complete lifecycle: Spec -> Plan -> Review -> Approve -> Execute -> Verify -> Checkpoint -> Complete."""
    plan = ProposedPlan(
        summary="Plan for delivering verified core engine module.",
        tasks=[
            ProposedTask(
                id="TASK-CORE",
                title="Implement Core Engine Module",
                description="Write core execution logic and interfaces.",
                objective="Deliver functional core engine component.",
                acceptance_criteria=["Module imported and verified cleanly"],
                verification_commands=["pytest tests/"],
            )
        ],
        dependencies=[],
    )
    env = e2e_pipeline_factory(plan)
    service = env["service"]
    repo = env["repo"]
    ws = env["tmp_dir"]

    # 1. Project Intake
    proj = service.create_project(
        name="Core Engine",
        root_path=ws,
        specification="Build a high performance core module with zero defects.",
    )
    assert proj.id is not None
    summary = service.get_project_status(proj.id)
    assert summary.status == ProjectStatus.CREATED

    # 2. Plan Generation
    graph, resp = await service.generate_plan(proj.id)
    assert graph.status == GraphStatus.DRAFT
    assert "TASK-CORE" in graph.tasks
    summary = service.get_project_status(proj.id)
    assert summary.status == ProjectStatus.AWAITING_APPROVAL

    # 3. Plan Review & Presentation
    presentation = service.get_plan_review(proj.id, 1)
    assert presentation.content_hash != ""
    assert presentation.tasks_count == 1

    # 4. Human Approval Gate
    approved_graph, event = service.approve_plan(
        proj.id,
        1,
        expected_content_hash=presentation.content_hash,
        notes="All acceptance criteria verified",
        reviewer_name="senior_engineer",
    )
    assert approved_graph.status == GraphStatus.APPROVED
    assert event.reviewer_id == "senior_engineer"
    summary = service.get_project_status(proj.id)
    assert summary.status == ProjectStatus.APPROVED

    # 5. Graph Execution
    exec_result = await service.execute_project(proj.id, 1)
    assert exec_result.status == GraphExecutionStatus.COMPLETED
    assert "TASK-CORE" in exec_result.tasks_completed

    # 6. Verification & Final Project Status
    summary = service.get_project_status(proj.id)
    assert summary.status == ProjectStatus.COMPLETED
    assert summary.tasks_completed == 1
    assert summary.tasks_total == 1

    # Checkpoint and verification records persisted
    task_chk = repo.get_latest_checkpoint_for_task("TASK-CORE")
    assert task_chk is not None
    assert task_chk.task_state == "VERIFYING"
    persisted_task = repo.get_task("TASK-CORE")
    assert persisted_task is not None
    assert persisted_task.status == TaskStatus.COMPLETED


@pytest.mark.asyncio
async def test_e2e_linear_dependency_dag(e2e_pipeline_factory):
    """Verifies a 3-task linear chain (T1 -> T2 -> T3) executes in strict topological order."""
    plan = ProposedPlan(
        summary="Linear pipeline execution plan for 3-step feature.",
        tasks=[
            ProposedTask(
                id="TASK-STEP-1",
                title="Initialize Schema Base",
                description="Set up baseline database models and migrations.",
                objective="Deliver reliable schema foundation.",
                acceptance_criteria=["Migrations applied successfully"],
                verification_commands=["pytest tests/"],
            ),
            ProposedTask(
                id="TASK-STEP-2",
                title="Implement Service Logic",
                description="Build business domain service methods.",
                objective="Deliver verified business domain logic.",
                acceptance_criteria=["Unit tests passing cleanly"],
                verification_commands=["pytest tests/"],
            ),
            ProposedTask(
                id="TASK-STEP-3",
                title="Integrate Client Facade",
                description="Create client wrapper and integration tests.",
                objective="Deliver end to end client integration.",
                acceptance_criteria=["Integration tests pass"],
                verification_commands=["pytest tests/"],
            ),
        ],
        dependencies=[
            ProposedDependency(task_id="TASK-STEP-2", depends_on_task_id="TASK-STEP-1"),
            ProposedDependency(task_id="TASK-STEP-3", depends_on_task_id="TASK-STEP-2"),
        ],
    )
    execution_order = []

    async def tracking_verifier(task_id, spec, workspace_boundary=None, run_id=None, **kwargs):
        execution_order.append(task_id)
        return VerificationResult(
            task_id=task_id,
            passed=True,
            status=VerificationStatus.PASS,
            summary="Pass",
            evidence_hash=f"hash_{task_id}",
        )

    env = e2e_pipeline_factory(plan, verif_mock_fn=tracking_verifier)
    service = env["service"]
    ws = env["tmp_dir"]

    proj = service.create_project("Linear Pipeline", ws, "Execute linear chain")
    await service.generate_plan(proj.id)
    pres = service.get_plan_review(proj.id, 1)
    service.approve_plan(proj.id, 1, pres.content_hash)

    result = await service.execute_project(proj.id, 1)

    assert result.status == GraphExecutionStatus.COMPLETED
    assert execution_order == ["TASK-STEP-1", "TASK-STEP-2", "TASK-STEP-3"]

    summary = service.get_project_status(proj.id)
    assert summary.status == ProjectStatus.COMPLETED
    assert summary.tasks_completed == 3


@pytest.mark.asyncio
async def test_e2e_diamond_dependency_dag(e2e_pipeline_factory):
    """Verifies a diamond DAG (A -> B, A -> C, (B, C) -> D) executes with topological correctness."""
    plan = ProposedPlan(
        summary="Diamond DAG execution plan.",
        tasks=[
            ProposedTask(
                id="TASK-ROOT",
                title="Root Initialization",
                description="Initial scaffolding of the project structure.",
                objective="Deliver verified root foundation.",
                acceptance_criteria=["Foundation initialized cleanly"],
                verification_commands=["pytest tests/"],
            ),
            ProposedTask(
                id="TASK-BRANCH-B",
                title="Branch B Implementation",
                description="Implement feature branch B components.",
                objective="Deliver feature B components.",
                acceptance_criteria=["Branch B verified"],
                verification_commands=["pytest tests/"],
            ),
            ProposedTask(
                id="TASK-BRANCH-C",
                title="Branch C Implementation",
                description="Implement feature branch C components.",
                objective="Deliver feature C components.",
                acceptance_criteria=["Branch C verified"],
                verification_commands=["pytest tests/"],
            ),
            ProposedTask(
                id="TASK-JOIN-D",
                title="Join Verification Step",
                description="Consolidate and verify branches B and C.",
                objective="Deliver joined verified integration.",
                acceptance_criteria=["Joined system verified"],
                verification_commands=["pytest tests/"],
            ),
        ],
        dependencies=[
            ProposedDependency(task_id="TASK-BRANCH-B", depends_on_task_id="TASK-ROOT"),
            ProposedDependency(task_id="TASK-BRANCH-C", depends_on_task_id="TASK-ROOT"),
            ProposedDependency(task_id="TASK-JOIN-D", depends_on_task_id="TASK-BRANCH-B"),
            ProposedDependency(task_id="TASK-JOIN-D", depends_on_task_id="TASK-BRANCH-C"),
        ],
    )
    execution_order = []

    async def tracking_verifier(task_id, spec, workspace_boundary=None, run_id=None, **kwargs):
        execution_order.append(task_id)
        return VerificationResult(
            task_id=task_id,
            passed=True,
            status=VerificationStatus.PASS,
            summary="Pass",
            evidence_hash=f"hash_{task_id}",
        )

    env = e2e_pipeline_factory(plan, verif_mock_fn=tracking_verifier)
    service = env["service"]
    ws = env["tmp_dir"]

    proj = service.create_project("Diamond Pipeline", ws, "Execute diamond DAG")
    await service.generate_plan(proj.id)
    pres = service.get_plan_review(proj.id, 1)
    service.approve_plan(proj.id, 1, pres.content_hash)

    result = await service.execute_project(proj.id, 1)

    assert result.status == GraphExecutionStatus.COMPLETED
    # Root must be first, Join must be last, B and C in between
    assert execution_order[0] == "TASK-ROOT"
    assert set(execution_order[1:3]) == {"TASK-BRANCH-B", "TASK-BRANCH-C"}
    assert execution_order[3] == "TASK-JOIN-D"


@pytest.mark.asyncio
async def test_e2e_failure_retry_and_recovery(e2e_pipeline_factory):
    """Verifies that a repairable failure retries and completes when subsequent verification passes."""
    plan = ProposedPlan(
        summary="Plan testing failure recovery and bounded retries.",
        tasks=[
            ProposedTask(
                id="TASK-RETRYABLE",
                title="Task with Retry Logic",
                description="Simulate initial test failure and subsequent repair.",
                objective="Deliver verified resilient component.",
                acceptance_criteria=["Passes after retry"],
                verification_commands=["pytest tests/"],
            ),
        ],
        dependencies=[],
    )
    call_count = {"count": 0}

    async def flappy_verifier(task_id, spec, workspace_boundary=None, run_id=None, **kwargs):
        call_count["count"] += 1
        if call_count["count"] == 1:
            # First attempt fails (repairable)
            return VerificationResult(
                task_id=task_id,
                passed=False,
                status=VerificationStatus.FAIL,
                summary="First try failed",
                evidence_hash=f"hash_fail_{task_id}",
            )
        # Second attempt passes
        return VerificationResult(
            task_id=task_id,
            passed=True,
            status=VerificationStatus.PASS,
            summary="Second try succeeded",
            evidence_hash=f"hash_pass_{task_id}",
        )

    env = e2e_pipeline_factory(plan, verif_mock_fn=flappy_verifier)
    service = env["service"]
    ws = env["tmp_dir"]

    proj = service.create_project("Retry Project", ws, "Spec")
    await service.generate_plan(proj.id)
    pres = service.get_plan_review(proj.id, 1)
    service.approve_plan(proj.id, 1, pres.content_hash)

    result = await service.execute_project(proj.id, 1)

    assert result.status == GraphExecutionStatus.COMPLETED
    assert call_count["count"] == 2
    assert "TASK-RETRYABLE" in result.tasks_completed


@pytest.mark.asyncio
async def test_e2e_interruption_and_resume(e2e_pipeline_factory):
    """Verifies that an interrupted pipeline can be resumed by a brand-new OrchestratorService instance."""
    plan = ProposedPlan(
        summary="Plan testing interruption and state recovery.",
        tasks=[
            ProposedTask(
                id="TASK-STEP-A",
                title="Execute Initial Step",
                description="Perform first phase of computation.",
                objective="Complete initial phase.",
                acceptance_criteria=["Step A complete"],
                verification_commands=["pytest tests/"],
            ),
            ProposedTask(
                id="TASK-STEP-B",
                title="Execute Interrupted Step",
                description="Perform second phase interrupted mid-flight.",
                objective="Complete second phase.",
                acceptance_criteria=["Step B complete"],
                verification_commands=["pytest tests/"],
            ),
        ],
        dependencies=[
            ProposedDependency(task_id="TASK-STEP-B", depends_on_task_id="TASK-STEP-A"),
        ],
    )
    env = e2e_pipeline_factory(plan)
    service = env["service"]
    repo = env["repo"]
    db_path = env["db_path"]
    ws = env["tmp_dir"]

    proj = service.create_project("Resume Test", ws, "Spec")
    await service.generate_plan(proj.id)
    pres = service.get_plan_review(proj.id, 1)
    service.approve_plan(proj.id, 1, pres.content_hash)

    # Simulate STEP-A completed, and STEP-B interrupted in RUNNING state
    repo.update_graph_status(proj.id, 1, GraphStatus.ACTIVE)
    repo.transition_task_status("TASK-STEP-A", TaskStatus.READY)
    repo.transition_task_status("TASK-STEP-A", TaskStatus.RUNNING)
    repo.transition_task_status("TASK-STEP-A", TaskStatus.VERIFYING)
    repo.transition_task_status("TASK-STEP-A", TaskStatus.COMPLETED)
    repo.transition_task_status("TASK-STEP-B", TaskStatus.READY)
    repo.transition_task_status("TASK-STEP-B", TaskStatus.RUNNING)

    # Simulate process crash and restart with a NEW DatabaseManager and OrchestratorService instance
    new_db = DatabaseManager(db_path=db_path)
    new_repo = PersistenceRepository(new_db)
    new_provider = MockPlannerProvider()
    new_provider.enqueue_response(plan.model_dump_json())
    new_planner = PlanningEngine(new_repo, new_provider)
    new_review = PlanReviewService(new_repo)
    new_verif = VerificationEngine(default_workspace_boundary=ws)
    new_verif.execute_verification = AsyncMock(
        return_value=VerificationResult(task_id="TASK-STEP-B", passed=True, status=VerificationStatus.PASS, summary="Pass")
    )
    new_chk = CheckpointManager(new_repo)
    new_runtime = MagicMock()
    new_runtime.execute_task = AsyncMock(
        return_value=AgentExecutionResult(
            status=RuntimeStatus.COMPLETED,
            text_output="Completed resumed mock action.",
        )
    )
    new_loop = SingleTaskExecutionLoop(
        repository=new_repo,
        runtime=new_runtime,
        verification_engine=new_verif,
        checkpoint_manager=new_chk,
    )
    new_scheduler = GraphExecutionScheduler(
        repository=new_repo,
        runtime=new_runtime,
        verification_engine=new_verif,
        checkpoint_manager=new_chk,
        single_task_loop=new_loop,
    )

    restarted_service = OrchestratorService(
        repository=new_repo,
        planning_engine=new_planner,
        review_service=new_review,
        scheduler=new_scheduler,
    )

    # Resume the project
    resume_result = await restarted_service.resume_project(proj.id, 1)

    assert resume_result.status == GraphExecutionStatus.COMPLETED
    assert "TASK-STEP-B" in resume_result.tasks_completed

    summary = restarted_service.get_project_status(proj.id)
    assert summary.status == ProjectStatus.COMPLETED
    assert summary.tasks_completed == 2
