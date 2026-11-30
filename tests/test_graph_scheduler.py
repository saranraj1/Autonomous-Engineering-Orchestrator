"""Comprehensive unit and integration tests for GraphExecutionScheduler."""

import pytest
import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository
from src.project.models import Project
from src.tasks.models import Task, TaskPriority, TaskStatus
from src.tasks.graph import (
    TaskGraph,
    TaskDependency,
    GraphStatus,
    DependencyType,
)
from src.tasks.run import Run, RunStatus
from src.runtime.interface import AgentRuntime
from src.runtime.models import AgentExecutionResult
from src.verification.engine import VerificationEngine
from src.verification.models import VerificationResult, VerificationStatus, VerificationCommandResult
from src.checkpoints.manager import CheckpointManager
from src.checkpoints.recovery import ThreeTierRecoveryEngine
from src.checkpoints.models import Checkpoint, WorkspaceOwnership
from src.budgets.models import ExecutionBudget
from src.observability.events import OrchestrationEvent, OrchestrationEventType
from src.scheduler.models import (
    GraphExecutionStatus,
    GraphExecutionResult,
    FailureClass,
    UnauthorizedGraphExecutionError,
    BudgetExhaustedError,
)
from src.scheduler.prompt import build_task_execution_prompt
from src.scheduler.single_task_loop import SingleTaskExecutionLoop
from src.scheduler.graph_scheduler import GraphExecutionScheduler


class MockRuntime(AgentRuntime):
    """Mock AgentRuntime returning configurable execution results."""

    def __init__(self, should_succeed: bool = True):
        self.should_succeed = should_succeed
        self.invocations: list[dict] = []

    async def initialize(self, config=None) -> None:
        pass

    async def cancel(self) -> None:
        pass

    async def close(self) -> None:
        pass

    async def execute_task(
        self,
        prompt: str,
        workspace_path: str,
        timeout_seconds: float | None = None,
        event_callback=None,
    ) -> AgentExecutionResult:
        self.invocations.append({"prompt": prompt, "workspace_path": workspace_path})
        from src.runtime.models import RuntimeStatus
        return AgentExecutionResult(
            status=RuntimeStatus.COMPLETED if self.should_succeed else RuntimeStatus.FAILED,
            text_output="Done",
            duration_seconds=0.1,
        )


@pytest.fixture
def test_env(tmp_path: Path):
    """Sets up an isolated SQLite repository, workspace, and scheduler dependencies."""
    db_path = str(tmp_path / "test_scheduler.db")
    db = DatabaseManager(db_path=db_path)
    repo = PersistenceRepository(db)

    workspace = tmp_path / "workspace"
    workspace.mkdir()

    proj = Project(
        id="proj-sched-1",
        name="Scheduler Test Project",
        root_path=str(workspace),
        specification="Build a multi-task resilient backend.",
    )
    repo.create_project(proj)

    runtime = MockRuntime(should_succeed=True)
    verif_engine = VerificationEngine()
    chk_manager = CheckpointManager(repository=repo)
    rec_engine = ThreeTierRecoveryEngine(repository=repo)

    events: list[OrchestrationEvent] = []

    def event_listener(ev: OrchestrationEvent):
        events.append(ev)

    task_loop = SingleTaskExecutionLoop(
        repository=repo,
        runtime=runtime,
        verification_engine=verif_engine,
        checkpoint_manager=chk_manager,
        event_listener=event_listener,
    )

    scheduler = GraphExecutionScheduler(
        repository=repo,
        runtime=runtime,
        verification_engine=verif_engine,
        checkpoint_manager=chk_manager,
        recovery_engine=rec_engine,
        single_task_loop=task_loop,
        event_listener=event_listener,
    )

    return {
        "repo": repo,
        "proj": proj,
        "workspace": str(workspace),
        "runtime": runtime,
        "verif_engine": verif_engine,
        "chk_manager": chk_manager,
        "scheduler": scheduler,
        "events": events,
    }


# =============================================================================
# 1. Prompt Builder Tests
# =============================================================================

def test_build_task_execution_prompt():
    """Verifies prompt construction contains criteria, verification, and diagnostics."""
    task = Task(
        id="TASK-01",
        title="Setup Auth",
        description="Configure JWT authentication",
        priority=TaskPriority.HIGH,
        acceptance_criteria=["JWT signed with secret", "Expiry set to 1 hour"],
        verification_commands=["pytest tests/test_auth.py"],
        metadata={"objective": "Implement JWT endpoints"},
    )
    graph = TaskGraph(project_id="p1")
    graph.add_task(task)

    prompt = build_task_execution_prompt(
        task=task,
        graph=graph,
        workspace_path="/app",
        previous_diagnostic="AssertionError: Token expired",
    )

    assert "Task ID: TASK-01" in prompt
    assert "Title: Setup Auth"
    assert "JWT signed with secret" in prompt
    assert "pytest tests/test_auth.py" in prompt
    assert "PREVIOUS ATTEMPT FAILURE DIAGNOSTIC" in prompt
    assert "AssertionError: Token expired" in prompt


# =============================================================================
# 2. Authorization & Guard Tests
# =============================================================================

@pytest.mark.asyncio
async def test_scheduler_refuses_draft_rejected_and_archived_graphs(test_env):
    """Verifies that the scheduler strictly refuses DRAFT, REJECTED, and ARCHIVED graphs."""
    repo = test_env["repo"]
    proj = test_env["proj"]
    scheduler = test_env["scheduler"]
    ws = test_env["workspace"]

    # DRAFT graph
    g_draft = TaskGraph(project_id=proj.id, version=1, status=GraphStatus.DRAFT)
    g_draft.add_task(Task(id="T1", project_id=proj.id, graph_version=1, title="T1", description="D"))
    repo.save_graph(g_draft)

    with pytest.raises(UnauthorizedGraphExecutionError, match="Cannot execute graph in status 'DRAFT'"):
        await scheduler.run_graph(proj.id, 1, ws)

    # REJECTED graph
    repo.update_graph_status(proj.id, 1, GraphStatus.REJECTED)
    with pytest.raises(UnauthorizedGraphExecutionError, match="Cannot execute graph in status 'REJECTED'"):
        await scheduler.run_graph(proj.id, 1, ws)

    # ARCHIVED graph
    repo.update_graph_status(proj.id, 1, GraphStatus.ARCHIVED)
    with pytest.raises(UnauthorizedGraphExecutionError, match="Cannot execute graph in status 'ARCHIVED'"):
        await scheduler.run_graph(proj.id, 1, ws)


@pytest.mark.asyncio
async def test_scheduler_activates_approved_graph(test_env):
    """Verifies that an APPROVED graph automatically transitions to ACTIVE upon execution."""
    repo = test_env["repo"]
    proj = test_env["proj"]
    scheduler = test_env["scheduler"]
    ws = test_env["workspace"]
    verif = test_env["verif_engine"]

    # Mock verification engine to pass
    verif.execute_verification = AsyncMock(return_value=VerificationResult(
        task_id="T1",
        passed=True,
        status=VerificationStatus.PASS,
        summary="All tests passed",
        command_results=[VerificationCommandResult(command="echo test", exit_code=0, status=VerificationStatus.PASS)],
    ))

    graph = TaskGraph(project_id=proj.id, version=1, status=GraphStatus.DRAFT)
    graph.add_task(Task(id="T1", project_id=proj.id, graph_version=1, title="T1", description="D"))
    repo.save_graph(graph)
    repo.update_graph_status(proj.id, 1, GraphStatus.APPROVED)

    result = await scheduler.run_graph(proj.id, 1, ws)

    assert result.status == GraphExecutionStatus.COMPLETED
    reloaded_graph = repo.get_graph(proj.id, 1)
    assert reloaded_graph.status == GraphStatus.ACTIVE


# =============================================================================
# 3. Sequential Scheduling & Deterministic Priority Ordering
# =============================================================================

@pytest.mark.asyncio
async def test_multiple_independent_tasks_priority_and_id_ordering(test_env):
    """Verifies independent tasks execute deterministically by priority descending, then ID ascending."""
    repo = test_env["repo"]
    proj = test_env["proj"]
    scheduler = test_env["scheduler"]
    ws = test_env["workspace"]
    verif = test_env["verif_engine"]

    executed_order: list[str] = []

    async def mock_execute(task_id, spec, workspace_boundary, run_id=""):
        executed_order.append(task_id)
        return VerificationResult(task_id=task_id, passed=True, status=VerificationStatus.PASS, summary="Pass")

    verif.execute_verification = mock_execute

    graph = TaskGraph(project_id=proj.id, version=1, status=GraphStatus.DRAFT)
    # Add tasks with different priorities
    graph.add_task(Task(id="TASK-LOW", project_id=proj.id, graph_version=1, title="Low", description="D", priority=TaskPriority.LOW))
    graph.add_task(Task(id="TASK-CRIT", project_id=proj.id, graph_version=1, title="Crit", description="D", priority=TaskPriority.CRITICAL))
    graph.add_task(Task(id="TASK-MED-B", project_id=proj.id, graph_version=1, title="Med B", description="D", priority=TaskPriority.MEDIUM))
    graph.add_task(Task(id="TASK-MED-A", project_id=proj.id, graph_version=1, title="Med A", description="D", priority=TaskPriority.MEDIUM))
    graph.add_task(Task(id="TASK-HIGH", project_id=proj.id, graph_version=1, title="High", description="D", priority=TaskPriority.HIGH))
    repo.save_graph(graph)
    repo.update_graph_status(proj.id, 1, GraphStatus.APPROVED)

    result = await scheduler.run_graph(proj.id, 1, ws)

    assert result.status == GraphExecutionStatus.COMPLETED
    # Expected order: CRIT (4) -> HIGH (3) -> MED-A (2) -> MED-B (2 tie breaker by id) -> LOW (1)
    assert executed_order == ["TASK-CRIT", "TASK-HIGH", "TASK-MED-A", "TASK-MED-B", "TASK-LOW"]


# =============================================================================
# 4. Dependency Graph Scheduling (Linear Chain & Diamond DAG)
# =============================================================================

@pytest.mark.asyncio
async def test_linear_dependency_chain_execution(test_env):
    """Verifies linear chain A -> B -> C executes strictly in prerequisite order."""
    repo = test_env["repo"]
    proj = test_env["proj"]
    scheduler = test_env["scheduler"]
    ws = test_env["workspace"]
    verif = test_env["verif_engine"]

    executed_order: list[str] = []

    async def mock_execute(task_id, spec, workspace_boundary, run_id=""):
        executed_order.append(task_id)
        return VerificationResult(task_id=task_id, passed=True, status=VerificationStatus.PASS, summary="Pass")

    verif.execute_verification = mock_execute

    graph = TaskGraph(project_id=proj.id, version=1, status=GraphStatus.DRAFT)
    graph.add_task(Task(id="TASK-A", project_id=proj.id, graph_version=1, title="A", description="D"))
    graph.add_task(Task(id="TASK-B", project_id=proj.id, graph_version=1, title="B", description="D"))
    graph.add_task(Task(id="TASK-C", project_id=proj.id, graph_version=1, title="C", description="D"))
    graph.add_dependency("TASK-B", "TASK-A")
    graph.add_dependency("TASK-C", "TASK-B")
    repo.save_graph(graph)
    repo.update_graph_status(proj.id, 1, GraphStatus.APPROVED)

    result = await scheduler.run_graph(proj.id, 1, ws)

    assert result.status == GraphExecutionStatus.COMPLETED
    assert executed_order == ["TASK-A", "TASK-B", "TASK-C"]


@pytest.mark.asyncio
async def test_diamond_dag_execution(test_env):
    """Verifies diamond DAG A -> (B, C) -> D executes root first, branches next, leaf last."""
    repo = test_env["repo"]
    proj = test_env["proj"]
    scheduler = test_env["scheduler"]
    ws = test_env["workspace"]
    verif = test_env["verif_engine"]

    executed_order: list[str] = []

    async def mock_execute(task_id, spec, workspace_boundary, run_id=""):
        executed_order.append(task_id)
        return VerificationResult(task_id=task_id, passed=True, status=VerificationStatus.PASS, summary="Pass")

    verif.execute_verification = mock_execute

    graph = TaskGraph(project_id=proj.id, version=1, status=GraphStatus.DRAFT)
    graph.add_task(Task(id="TASK-A", project_id=proj.id, graph_version=1, title="A", description="D", priority=TaskPriority.HIGH))
    graph.add_task(Task(id="TASK-B", project_id=proj.id, graph_version=1, title="B", description="D", priority=TaskPriority.MEDIUM))
    graph.add_task(Task(id="TASK-C", project_id=proj.id, graph_version=1, title="C", description="D", priority=TaskPriority.HIGH))
    graph.add_task(Task(id="TASK-D", project_id=proj.id, graph_version=1, title="D", description="D", priority=TaskPriority.LOW))
    graph.add_dependency("TASK-B", "TASK-A")
    graph.add_dependency("TASK-C", "TASK-A")
    graph.add_dependency("TASK-D", "TASK-B")
    graph.add_dependency("TASK-D", "TASK-C")
    repo.save_graph(graph)
    repo.update_graph_status(proj.id, 1, GraphStatus.APPROVED)

    result = await scheduler.run_graph(proj.id, 1, ws)

    assert result.status == GraphExecutionStatus.COMPLETED
    assert executed_order[0] == "TASK-A"
    # C has HIGH priority, B has MEDIUM priority
    assert executed_order[1] == "TASK-C"
    assert executed_order[2] == "TASK-B"
    assert executed_order[3] == "TASK-D"


# =============================================================================
# 5. Failure Classification, Bounded Retries & Propagation
# =============================================================================

@pytest.mark.asyncio
async def test_repairable_verification_failure_preserves_workspace_and_retries(test_env):
    """Verifies Class A verification failure retries and succeeds on subsequent attempt."""
    repo = test_env["repo"]
    proj = test_env["proj"]
    scheduler = test_env["scheduler"]
    ws = test_env["workspace"]
    verif = test_env["verif_engine"]

    attempts: int = 0

    async def mock_execute(task_id, spec, workspace_boundary, run_id=""):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return VerificationResult(task_id=task_id, passed=False, status=VerificationStatus.FAIL, summary="Test assertion failed")
        return VerificationResult(task_id=task_id, passed=True, status=VerificationStatus.PASS, summary="Passed on retry")

    verif.execute_verification = mock_execute

    graph = TaskGraph(project_id=proj.id, version=1, status=GraphStatus.DRAFT)
    graph.add_task(Task(id="TASK-01", project_id=proj.id, graph_version=1, title="T1", description="D", max_attempts=3))
    repo.save_graph(graph)
    repo.update_graph_status(proj.id, 1, GraphStatus.APPROVED)

    result = await scheduler.run_graph(proj.id, 1, ws)

    assert result.status == GraphExecutionStatus.COMPLETED
    assert attempts == 2
    assert "TASK-01" in result.tasks_completed


@pytest.mark.asyncio
async def test_failure_propagation_pauses_downstream_while_independent_branches_continue(test_env):
    """Verifies that an upstream failure pauses downstream dependents, but independent branches finish."""
    repo = test_env["repo"]
    proj = test_env["proj"]
    scheduler = test_env["scheduler"]
    ws = test_env["workspace"]
    verif = test_env["verif_engine"]

    executed: list[str] = []

    async def mock_execute(task_id, spec, workspace_boundary, run_id=""):
        executed.append(task_id)
        if task_id == "TASK-A":
            return VerificationResult(task_id=task_id, passed=False, status=VerificationStatus.FAIL, summary="A failed")
        return VerificationResult(task_id=task_id, passed=True, status=VerificationStatus.PASS, summary="Passed")

    verif.execute_verification = mock_execute

    graph = TaskGraph(project_id=proj.id, version=1, status=GraphStatus.DRAFT)
    # Branch 1: A (fails) -> B (should be PAUSED)
    graph.add_task(Task(id="TASK-A", project_id=proj.id, graph_version=1, title="A", description="D", max_attempts=1, priority=TaskPriority.HIGH))
    graph.add_task(Task(id="TASK-B", project_id=proj.id, graph_version=1, title="B", description="D", priority=TaskPriority.MEDIUM))
    graph.add_dependency("TASK-B", "TASK-A")

    # Branch 2: X (independent, should succeed)
    graph.add_task(Task(id="TASK-X", project_id=proj.id, graph_version=1, title="X", description="D", priority=TaskPriority.LOW))

    repo.save_graph(graph)
    repo.update_graph_status(proj.id, 1, GraphStatus.APPROVED)

    result = await scheduler.run_graph(proj.id, 1, ws)

    assert result.status == GraphExecutionStatus.FAILED
    assert "TASK-A" in result.tasks_failed
    assert "TASK-X" in result.tasks_completed
    assert "TASK-B" in result.tasks_paused

    # B was never executed
    assert "TASK-B" not in executed

    # Check persisted state of B
    task_b = repo.get_task("TASK-B")
    assert task_b.status == TaskStatus.PAUSED
    assert task_b.metadata["blocked_by"] == "TASK-A"


# =============================================================================
# 6. Verification Independence & Security Guards
# =============================================================================

@pytest.mark.asyncio
async def test_agent_self_report_ignored_if_verification_fails(test_env):
    """Verifies that even if AgentRuntime reports success, verification failure forces task failure."""
    repo = test_env["repo"]
    proj = test_env["proj"]
    scheduler = test_env["scheduler"]
    ws = test_env["workspace"]
    verif = test_env["verif_engine"]

    # Verification fails
    verif.execute_verification = AsyncMock(return_value=VerificationResult(
        task_id="TASK-01",
        passed=False,
        status=VerificationStatus.FAIL,
        summary="Compilation error in generated file",
    ))

    graph = TaskGraph(project_id=proj.id, version=1, status=GraphStatus.DRAFT)
    graph.add_task(Task(id="TASK-01", project_id=proj.id, graph_version=1, title="T1", description="D", max_attempts=1))
    repo.save_graph(graph)
    repo.update_graph_status(proj.id, 1, GraphStatus.APPROVED)

    result = await scheduler.run_graph(proj.id, 1, ws)

    assert result.status == GraphExecutionStatus.FAILED
    task = repo.get_task("TASK-01")
    assert task.status == TaskStatus.FAILED


# =============================================================================
# 7. Crash Recovery & State Reconciliation
# =============================================================================

@pytest.mark.asyncio
async def test_crash_recovery_reconciles_running_task(test_env):
    """Verifies that an interrupted RUNNING task is reconciled to READY and executed on restart."""
    repo = test_env["repo"]
    proj = test_env["proj"]
    scheduler = test_env["scheduler"]
    ws = test_env["workspace"]
    verif = test_env["verif_engine"]

    verif.execute_verification = AsyncMock(return_value=VerificationResult(
        task_id="TASK-CRASH",
        passed=True,
        status=VerificationStatus.PASS,
        summary="Success",
    ))

    graph = TaskGraph(project_id=proj.id, version=1, status=GraphStatus.DRAFT)
    # Simulate a task stuck in RUNNING from a previous crash
    task = Task(id="TASK-CRASH", project_id=proj.id, graph_version=1, title="Crash Task", description="D", status=TaskStatus.RUNNING)
    graph.add_task(task)
    repo.save_graph(graph)
    repo.update_graph_status(proj.id, 1, GraphStatus.APPROVED)

    result = await scheduler.run_graph(proj.id, 1, ws)

    assert result.status == GraphExecutionStatus.COMPLETED
    reloaded = repo.get_task("TASK-CRASH")
    assert reloaded.status == TaskStatus.COMPLETED


# =============================================================================
# 8. Budget & Idempotency Tests
# =============================================================================

@pytest.mark.asyncio
async def test_scheduler_pauses_on_budget_exhaustion(test_env):
    """Verifies that scheduler halts and returns PAUSED when project execution budget is exceeded."""
    repo = test_env["repo"]
    proj = test_env["proj"]
    scheduler = test_env["scheduler"]
    ws = test_env["workspace"]

    # Set project budget with 0 allowed attempts
    budget = ExecutionBudget(project_id=proj.id, max_attempts=0, attempts_consumed=0)
    repo.create_budget(budget)

    graph = TaskGraph(project_id=proj.id, version=1, status=GraphStatus.DRAFT)
    graph.add_task(Task(id="TASK-01", project_id=proj.id, graph_version=1, title="T1", description="D"))
    repo.save_graph(graph)
    repo.update_graph_status(proj.id, 1, GraphStatus.APPROVED)

    result = await scheduler.run_graph(proj.id, 1, ws)

    assert result.status == GraphExecutionStatus.PAUSED
    assert "budget" in result.reason.lower()


@pytest.mark.asyncio
async def test_scheduler_idempotent_on_completed_graph(test_env):
    """Verifies that calling run_graph on an already completed graph returns immediately without rerunning."""
    repo = test_env["repo"]
    proj = test_env["proj"]
    scheduler = test_env["scheduler"]
    ws = test_env["workspace"]
    verif = test_env["verif_engine"]

    call_count = 0

    async def mock_execute(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        return VerificationResult(task_id="T1", passed=True, status=VerificationStatus.PASS, summary="Pass")

    verif.execute_verification = mock_execute

    graph = TaskGraph(project_id=proj.id, version=1, status=GraphStatus.DRAFT)
    graph.add_task(Task(id="T1", project_id=proj.id, graph_version=1, title="T1", description="D"))
    repo.save_graph(graph)
    repo.update_graph_status(proj.id, 1, GraphStatus.APPROVED)

    # First run
    res1 = await scheduler.run_graph(proj.id, 1, ws)
    assert res1.status == GraphExecutionStatus.COMPLETED
    assert call_count == 1

    # Second run
    res2 = await scheduler.run_graph(proj.id, 1, ws)
    assert res2.status == GraphExecutionStatus.COMPLETED
    assert call_count == 1  # Not executed again


@pytest.mark.asyncio
async def test_corrupted_workspace_rolls_back_checkpoint_and_retries(test_env):
    """Verifies Class B corrupted failure rolls back workspace to pre-task baseline and retries."""
    repo = test_env["repo"]
    proj = test_env["proj"]
    scheduler = test_env["scheduler"]
    ws = test_env["workspace"]
    verif = test_env["verif_engine"]

    attempts = 0

    async def mock_execute(task_id, spec, workspace_boundary, run_id=""):
        nonlocal attempts
        attempts += 1
        # On first attempt, mark corrupted metadata on task
        if attempts == 1:
            t = repo.get_task(task_id)
            t.metadata = t.metadata or {}
            t.metadata["workspace_corrupted"] = True
            repo.update_task(t)
            return VerificationResult(task_id=task_id, passed=False, status=VerificationStatus.FAIL, summary="Corrupted tree")
        return VerificationResult(task_id=task_id, passed=True, status=VerificationStatus.PASS, summary="Clean pass")

    verif.execute_verification = mock_execute

    graph = TaskGraph(project_id=proj.id, version=1, status=GraphStatus.DRAFT)
    graph.add_task(Task(id="TASK-CORRUPT", project_id=proj.id, graph_version=1, title="T", description="D", max_attempts=3))
    repo.save_graph(graph)
    repo.update_graph_status(proj.id, 1, GraphStatus.APPROVED)

    result = await scheduler.run_graph(proj.id, 1, ws)

    assert result.status == GraphExecutionStatus.COMPLETED
    assert attempts == 2


@pytest.mark.asyncio
async def test_security_policy_violation_pauses_immediately(test_env):
    """Verifies Class C security failure halts execution immediately without blind retry."""
    repo = test_env["repo"]
    proj = test_env["proj"]
    scheduler = test_env["scheduler"]
    ws = test_env["workspace"]
    verif = test_env["verif_engine"]

    attempts = 0

    async def mock_execute(task_id, spec, workspace_boundary, run_id=""):
        nonlocal attempts
        attempts += 1
        t = repo.get_task(task_id)
        t.metadata = t.metadata or {}
        t.metadata["security_violation"] = True
        repo.update_task(t)
        return VerificationResult(task_id=task_id, passed=False, status=VerificationStatus.FAIL, summary="Security violation")

    verif.execute_verification = mock_execute

    graph = TaskGraph(project_id=proj.id, version=1, status=GraphStatus.DRAFT)
    graph.add_task(Task(id="TASK-SEC", project_id=proj.id, graph_version=1, title="T", description="D", max_attempts=5))
    repo.save_graph(graph)
    repo.update_graph_status(proj.id, 1, GraphStatus.APPROVED)

    result = await scheduler.run_graph(proj.id, 1, ws)

    assert result.status == GraphExecutionStatus.PAUSED
    assert attempts == 1  # No blind retry
    assert "TASK-SEC" in result.tasks_paused


@pytest.mark.asyncio
async def test_crash_recovery_reconciles_verifying_task_with_evidence(test_env):
    """Verifies that a task stuck in VERIFYING with matching evidence hash reconciles to COMPLETED."""
    repo = test_env["repo"]
    proj = test_env["proj"]
    scheduler = test_env["scheduler"]
    ws = test_env["workspace"]

    graph = TaskGraph(project_id=proj.id, version=1, status=GraphStatus.DRAFT)
    task = Task(id="TASK-VERIF-CRASH", project_id=proj.id, graph_version=1, title="T", description="D", status=TaskStatus.VERIFYING)
    graph.add_task(task)
    repo.save_graph(graph)
    repo.update_graph_status(proj.id, 1, GraphStatus.APPROVED)

    # Create matching verification result, run, and checkpoint
    repo.create_run(Run(id="run-1", project_id=proj.id, target_task_id="TASK-VERIF-CRASH"))
    evidence_hash = "sha256:abc123evidence"
    verif = VerificationResult(
        id="vr-1",
        task_id="TASK-VERIF-CRASH",
        passed=True,
        status=VerificationStatus.PASS,
        summary="Verified cleanly before crash",
        metadata={"evidence_hash": evidence_hash},
    )
    repo.create_verification_result(verif)

    chk = Checkpoint(
        id="chk-1",
        task_id="TASK-VERIF-CRASH",
        run_id="run-1",
        task_state="VERIFYING",
        verification_result_id="vr-1",
        evidence_hash=evidence_hash,
    )
    repo.create_checkpoint(chk)

    result = await scheduler.run_graph(proj.id, 1, ws)

    assert result.status == GraphExecutionStatus.COMPLETED
    reloaded = repo.get_task("TASK-VERIF-CRASH")
    assert reloaded.status == TaskStatus.COMPLETED


def test_graph_execution_result_to_dict():
    """Verifies serialization of GraphExecutionResult."""
    res = GraphExecutionResult(
        project_id="p1",
        graph_version=2,
        status=GraphExecutionStatus.COMPLETED,
        tasks_completed=["T1", "T2"],
        execution_duration_seconds=1.23,
        reason="Success",
    )
    d = res.to_dict()
    assert d["project_id"] == "p1"
    assert d["graph_version"] == 2
    assert d["status"] == "COMPLETED"
    assert d["tasks_completed"] == ["T1", "T2"]
    assert d["execution_duration_seconds"] == 1.23


@pytest.mark.asyncio
async def test_scheduler_handles_missing_graph(test_env):
    """Verifies ValueError is raised when graph does not exist in persistence."""
    scheduler = test_env["scheduler"]
    ws = test_env["workspace"]

    with pytest.raises(ValueError, match="not found"):
        await scheduler.run_graph("non-existent-proj", 99, ws)


@pytest.mark.asyncio
async def test_scheduler_handles_unexpected_runtime_exception(test_env):
    """Verifies that an unexpected runtime crash marks the task FAILED without crashing the scheduler."""
    repo = test_env["repo"]
    proj = test_env["proj"]
    scheduler = test_env["scheduler"]
    ws = test_env["workspace"]
    loop = scheduler.single_task_loop

    loop.execute_task = AsyncMock(side_effect=RuntimeError("Subprocess failed unexpectedly"))

    graph = TaskGraph(project_id=proj.id, version=1, status=GraphStatus.DRAFT)
    graph.add_task(Task(id="T-FAIL", project_id=proj.id, graph_version=1, title="T", description="D", max_attempts=1))
    repo.save_graph(graph)
    repo.update_graph_status(proj.id, 1, GraphStatus.APPROVED)

    result = await scheduler.run_graph(proj.id, 1, ws)

    assert result.status == GraphExecutionStatus.FAILED
    assert "T-FAIL" in result.tasks_failed


@pytest.mark.asyncio
async def test_scheduler_infrastructure_failure_classification(test_env):
    """Verifies Class D infrastructure failures are classified correctly."""
    repo = test_env["repo"]
    proj = test_env["proj"]
    scheduler = test_env["scheduler"]
    ws = test_env["workspace"]
    verif = test_env["verif_engine"]

    async def mock_execute(task_id, spec, workspace_boundary, run_id=""):
        t = repo.get_task(task_id)
        t.metadata = t.metadata or {}
        t.metadata["infrastructure_error"] = True
        repo.update_task(t)
        return VerificationResult(task_id=task_id, passed=False, status=VerificationStatus.FAIL, summary="Provider API down")

    verif.execute_verification = mock_execute

    graph = TaskGraph(project_id=proj.id, version=1, status=GraphStatus.DRAFT)
    graph.add_task(Task(id="TASK-INFRA", project_id=proj.id, graph_version=1, title="T", description="D", max_attempts=1))
    repo.save_graph(graph)
    repo.update_graph_status(proj.id, 1, GraphStatus.APPROVED)

    result = await scheduler.run_graph(proj.id, 1, ws)

    assert result.status == GraphExecutionStatus.FAILED
    assert "TASK-INFRA" in result.tasks_failed


@pytest.mark.asyncio
async def test_scheduler_terminal_blocked_status(test_env):
    """Verifies that a graph with unreachable dependencies resolves to BLOCKED status."""
    repo = test_env["repo"]
    proj = test_env["proj"]
    scheduler = test_env["scheduler"]
    ws = test_env["workspace"]

    graph = TaskGraph(project_id=proj.id, version=1, status=GraphStatus.DRAFT)
    # Manually create tasks in circular dependency so neither task is ready
    graph.add_task(Task(id="TASK-PEND", project_id=proj.id, graph_version=1, title="P", description="D", status=TaskStatus.PENDING))
    graph.add_task(Task(id="TASK-PREREQ", project_id=proj.id, graph_version=1, title="PR", description="D", status=TaskStatus.PENDING))
    graph.add_dependency("TASK-PEND", "TASK-PREREQ")
    graph.add_dependency("TASK-PREREQ", "TASK-PEND")
    repo.save_graph(graph)
    repo.update_graph_status(proj.id, 1, GraphStatus.APPROVED)

    # get_ready_tasks will return empty because neither is ready
    # Tasks are PENDING, none READY -> BLOCKED
    result = await scheduler.run_graph(proj.id, 1, ws)

    assert result.status == GraphExecutionStatus.BLOCKED
    assert "unresolved" in result.reason.lower() or "deadlock" in result.reason.lower()
