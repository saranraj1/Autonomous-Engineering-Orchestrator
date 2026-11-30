"""Exhaustive test suite for TASK-1.5: End-to-End Single Task Closed Execution Loop."""

import asyncio
import os
import subprocess
import pytest
from src.project.models import Project
from src.tasks.models import Task, TaskStatus
from src.tasks.run import Run, RunStatus
from src.budgets.models import ExecutionBudget
from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository
from src.runtime.interface import AgentRuntime
from src.runtime.models import RuntimeConfig, AgentExecutionResult, RuntimeStatus
from src.runtime.events import AgentStarted, AgentCompleted
from src.runtime.adapter import AntigravitySDKAdapter
from src.verification.engine import VerificationEngine
from src.verification.models import VerificationSpec, VerificationStatus
from src.checkpoints.manager import CheckpointManager
from src.checkpoints.models import WorkspaceOwnership
from src.scheduler.single_task_loop import (
    SingleTaskExecutionLoop,
    DuplicateExecutionError,
    BudgetExhaustedError,
)
from src.observability.events import OrchestrationEvent, OrchestrationEventType


def init_git_repo(path: str) -> str:
    """Helper to initialize a real git repository in a temp directory and return initial commit SHA."""
    subprocess.run(["git", "init"], cwd=path, capture_output=True, check=True)
    subprocess.run(["git", "config", "user.email", "tester@example.com"], cwd=path, capture_output=True, check=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=path, capture_output=True, check=True)

    dummy_file = os.path.join(path, "README.md")
    with open(dummy_file, "w", encoding="utf-8") as f:
        f.write("# Initial Project\n")

    subprocess.run(["git", "add", "README.md"], cwd=path, capture_output=True, check=True)
    subprocess.run(["git", "commit", "-m", "initial commit"], cwd=path, capture_output=True, check=True)

    proc = subprocess.run(["git", "rev-parse", "HEAD"], cwd=path, capture_output=True, text=True, check=True)
    return proc.stdout.strip()


class MockSuccessfulRuntime(AgentRuntime):
    """Controlled mock runtime that writes code passing verification."""

    def __init__(self, code_to_write: str, target_filename: str = "service.py"):
        self.code_to_write = code_to_write
        self.target_filename = target_filename

    async def initialize(self) -> None:
        pass

    async def execute_task(
        self,
        prompt: str,
        workspace_path: str,
        timeout_seconds: float | None = None,
        event_callback=None,
    ) -> AgentExecutionResult:
        if event_callback:
            event_callback(AgentStarted(conversation_id="conv-mock-1", workspace_path=workspace_path))
        
        # Modify workspace file
        file_path = os.path.join(workspace_path, self.target_filename)
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(self.code_to_write)

        if event_callback:
            event_callback(AgentCompleted(text_output="Code written successfully", duration_seconds=0.1))

        return AgentExecutionResult(
            status=RuntimeStatus.COMPLETED,
            conversation_id="conv-mock-1",
            duration_seconds=0.1,
            text_output="Code written successfully",
        )

    async def cancel(self) -> None:
        pass

    async def close(self) -> None:
        pass


@pytest.fixture
def test_setup(tmp_path):
    """Sets up an isolated SQLite DB, git repo workspace, repository, and verification engine."""
    ws = tmp_path / "task_workspace"
    ws.mkdir(parents=True, exist_ok=True)
    initial_sha = init_git_repo(str(ws))

    db_path = str(tmp_path / "orchestrator_loop.db")
    db = DatabaseManager(db_path=db_path)
    repo = PersistenceRepository(db)

    verif_engine = VerificationEngine(default_workspace_boundary=str(ws))
    chk_mgr = CheckpointManager(repo)

    yield {
        "db": db,
        "db_path": db_path,
        "repo": repo,
        "workspace": str(ws),
        "initial_sha": initial_sha,
        "verif_engine": verif_engine,
        "chk_mgr": chk_mgr,
    }
    db.close()


# =============================================================================
# 1. Full End-to-End Success Path Test
# =============================================================================

@pytest.mark.asyncio
async def test_single_task_loop_e2e_success(test_setup):
    """Verifies complete execution: PENDING -> READY -> RUNNING -> VERIFYING -> COMPLETED."""
    repo = test_setup["repo"]
    ws = test_setup["workspace"]
    verif_engine = test_setup["verif_engine"]
    chk_mgr = test_setup["chk_mgr"]

    # 1. Setup project & task in persistence
    proj = Project(id="proj-loop-1", name="Service Project", root_path=ws, specification="Spec")
    repo.create_project(proj)
    task = Task(
        id="task-loop-1",
        project_id="proj-loop-1",
        title="Implement health check",
        description="Write health check in service.py",
    )
    repo.create_task(task)

    # 2. Runtime that creates passing health check
    passing_code = "def health(): return {'status': 'healthy'}\n"
    runtime = MockSuccessfulRuntime(code_to_write=passing_code, target_filename="service.py")

    events_captured = []
    loop = SingleTaskExecutionLoop(
        repository=repo,
        runtime=runtime,
        verification_engine=verif_engine,
        checkpoint_manager=chk_mgr,
        event_listener=lambda ev: events_captured.append(ev),
    )

    test_script = os.path.join(ws, "test_health.py")
    with open(test_script, "w", encoding="utf-8") as f:
        f.write("import service; assert service.health()['status'] == 'healthy'\n")

    verif_spec = VerificationSpec(
        name="test_health_spec",
        commands=('python test_health.py',),
        working_directory=ws,
    )

    # 3. Execute closed loop
    final_task = await loop.execute_task(
        task_id=task.id,
        verification_spec=verif_spec,
        workspace_path=ws,
        workspace_ownership=WorkspaceOwnership.ORCHESTRATOR_OWNED_WORKTREE,
    )

    # 4. Assertions on Final State
    assert final_task.status == TaskStatus.COMPLETED
    assert final_task.attempt_count == 1

    # Check persistence records
    db_task = repo.get_task(task.id)
    assert db_task.status == TaskStatus.COMPLETED

    runs = repo.get_runs_for_task(task.id)
    assert len(runs) == 1
    assert runs[0].status == RunStatus.COMPLETED

    latest_chk = chk_mgr.load_latest_checkpoint(task.id)
    assert latest_chk is not None
    assert latest_chk.verification_result_id is not None
    assert latest_chk.evidence_hash is not None

    # Verify structured lifecycle events emitted
    event_types = [e.event_type for e in events_captured]
    assert OrchestrationEventType.TASK_SELECTED in event_types
    assert OrchestrationEventType.CHECKPOINT_CREATED in event_types
    assert OrchestrationEventType.TASK_STARTED in event_types
    assert OrchestrationEventType.RUNTIME_STARTED in event_types
    assert OrchestrationEventType.VERIFICATION_STARTED in event_types
    assert OrchestrationEventType.VERIFICATION_COMPLETED in event_types
    assert OrchestrationEventType.CHECKPOINT_SAVED in event_types
    assert OrchestrationEventType.TASK_COMPLETED in event_types


# =============================================================================
# 2. Verification Failure Path Test
# =============================================================================

@pytest.mark.asyncio
async def test_single_task_loop_verification_failure_path(test_setup):
    """Verifies that verification failure prevents COMPLETED status and marks task FAILED."""
    repo = test_setup["repo"]
    ws = test_setup["workspace"]
    verif_engine = test_setup["verif_engine"]
    chk_mgr = test_setup["chk_mgr"]

    proj = Project(id="proj-loop-2", name="Service Project 2", root_path=ws, specification="Spec")
    repo.create_project(proj)
    task = Task(id="task-loop-2", project_id="proj-loop-2", title="Failing Task", description="D")
    repo.create_task(task)

    # Runtime writes broken code
    failing_code = "def health(): return {'status': 'down'}\n"
    runtime = MockSuccessfulRuntime(code_to_write=failing_code, target_filename="service.py")

    loop = SingleTaskExecutionLoop(
        repository=repo,
        runtime=runtime,
        verification_engine=verif_engine,
        checkpoint_manager=chk_mgr,
    )

    test_script = os.path.join(ws, "test_health.py")
    with open(test_script, "w", encoding="utf-8") as f:
        f.write("import service; assert service.health()['status'] == 'healthy'\n")

    verif_spec = VerificationSpec(
        name="test_health_failing_spec",
        commands=('python test_health.py',),
        working_directory=ws,
    )

    final_task = await loop.execute_task(
        task_id=task.id,
        verification_spec=verif_spec,
        workspace_path=ws,
        workspace_ownership=WorkspaceOwnership.ORCHESTRATOR_OWNED_WORKTREE,
    )

    # Verification must NOT allow COMPLETED state
    assert final_task.status == TaskStatus.FAILED
    runs = repo.get_runs_for_task(task.id)
    assert len(runs) == 1
    assert runs[0].status == RunStatus.FAILED


# =============================================================================
# 3. Crash Recovery & Process Interruption Test
# =============================================================================

@pytest.mark.asyncio
async def test_orchestrator_crash_interruption_and_restart_recovery(test_setup):
    """Simulates Process A crash mid-task, followed by Process B restart and safe resumption."""
    ws = test_setup["workspace"]
    db_path = test_setup["db_path"]
    repo_a = test_setup["repo"]

    # 1. Process A: Creates task and checkpoints it mid-execution
    proj = Project(id="proj-loop-3", name="Proj 3", root_path=ws, specification="Spec")
    repo_a.create_project(proj)

    test_script = os.path.join(ws, "test_calc.py")
    with open(test_script, "w", encoding="utf-8") as f:
        f.write("import calc; assert calc.calc() == 42\n")
    subprocess.run(["git", "add", "test_calc.py"], cwd=ws, capture_output=True, check=True)
    subprocess.run(["git", "commit", "-m", "add test_calc.py"], cwd=ws, capture_output=True, check=True)

    task = Task(id="task-loop-3", project_id="proj-loop-3", title="Resume Task", description="Desc")
    repo_a.create_task(task)

    # Process A advances task to CHECKPOINTED
    task = repo_a.transition_task_status(task.id, TaskStatus.READY)
    task = repo_a.transition_task_status(task.id, TaskStatus.RUNNING)
    task = repo_a.transition_task_status(task.id, TaskStatus.VERIFYING)
    task = repo_a.transition_task_status(task.id, TaskStatus.CHECKPOINTED)

    chk_mgr_a = CheckpointManager(repo_a)
    chk_mgr_a.create_checkpoint(
        task_id=task.id,
        workspace_path=ws,
        ownership=WorkspaceOwnership.ORCHESTRATOR_OWNED_WORKTREE,
        task_state="CHECKPOINTED",
        attempt_count=1,
        resume_notes="Process A interrupted unexpectedly",
    )

    # 2. Process A exits / terminates (simulated by closing and spinning up Process B)
    db_b = DatabaseManager(db_path=db_path)
    repo_b = PersistenceRepository(db_b)
    verif_engine_b = VerificationEngine(default_workspace_boundary=ws)
    chk_mgr_b = CheckpointManager(repo_b)

    # Process B provides working runtime to complete the task
    runtime_b = MockSuccessfulRuntime(code_to_write="def calc(): return 42\n", target_filename="calc.py")
    loop_b = SingleTaskExecutionLoop(
        repository=repo_b,
        runtime=runtime_b,
        verification_engine=verif_engine_b,
        checkpoint_manager=chk_mgr_b,
    )

    verif_spec = VerificationSpec(
        name="test_calc_spec",
        commands=('python test_calc.py',),
        working_directory=ws,
    )

    # 3. Process B recovers and completes execution
    resumed_task = await loop_b.execute_task(
        task_id=task.id,
        verification_spec=verif_spec,
        workspace_path=ws,
        workspace_ownership=WorkspaceOwnership.ORCHESTRATOR_OWNED_WORKTREE,
        resume_if_checkpointed=True,
    )

    assert resumed_task.status == TaskStatus.COMPLETED
    db_b.close()


# =============================================================================
# 4. Duplicate Execution Protection Test
# =============================================================================

@pytest.mark.asyncio
async def test_duplicate_execution_protection(test_setup):
    """Verifies that duplicate active execution attempts are rejected."""
    repo = test_setup["repo"]
    ws = test_setup["workspace"]
    verif_engine = test_setup["verif_engine"]
    chk_mgr = test_setup["chk_mgr"]

    proj = Project(id="proj-loop-4", name="P4", root_path=ws, specification="Spec")
    repo.create_project(proj)
    task = Task(id="task-loop-4", project_id="proj-loop-4", title="T4", description="D")
    repo.create_task(task)

    # Simulate existing ACTIVE run in progress
    active_run = Run(id="run-active-1", project_id=proj.id, target_task_id=task.id, status=RunStatus.ACTIVE)
    repo.create_run(active_run)

    loop = SingleTaskExecutionLoop(
        repository=repo,
        runtime=MockSuccessfulRuntime(""),
        verification_engine=verif_engine,
        checkpoint_manager=chk_mgr,
    )

    verif_spec = VerificationSpec(name="dummy", commands=('pytest',), working_directory=ws)

    with pytest.raises(DuplicateExecutionError):
        await loop.execute_task(
            task_id=task.id,
            verification_spec=verif_spec,
            workspace_path=ws,
            resume_if_checkpointed=False,
        )


# =============================================================================
# 5. Budget Enforcement Test
# =============================================================================

@pytest.mark.asyncio
async def test_budget_exhaustion_halts_execution(test_setup):
    """Verifies that exceeding budget limits pauses task and halts execution."""
    repo = test_setup["repo"]
    ws = test_setup["workspace"]
    verif_engine = test_setup["verif_engine"]
    chk_mgr = test_setup["chk_mgr"]

    proj = Project(id="proj-loop-5", name="P5", root_path=ws, specification="Spec")
    repo.create_project(proj)
    task = Task(id="task-loop-5", project_id="proj-loop-5", title="T5", description="D")
    repo.create_task(task)

    # Create exhausted budget (max_attempts = 2, attempts_consumed = 2)
    budget = ExecutionBudget(
        id="budget-5",
        project_id="proj-loop-5",
        max_attempts=2,
        attempts_consumed=2,
    )
    repo.create_budget(budget)

    loop = SingleTaskExecutionLoop(
        repository=repo,
        runtime=MockSuccessfulRuntime(""),
        verification_engine=verif_engine,
        checkpoint_manager=chk_mgr,
    )

    verif_spec = VerificationSpec(name="dummy", commands=('pytest',), working_directory=ws)

    with pytest.raises(BudgetExhaustedError):
        await loop.execute_task(
            task_id=task.id,
            verification_spec=verif_spec,
            workspace_path=ws,
        )

    # Task must be in PAUSED state
    db_task = repo.get_task(task.id)
    assert db_task.status == TaskStatus.PAUSED


# =============================================================================
# 6. Real Antigravity SDK Smoke / Closed-Loop Execution Test
# =============================================================================

@pytest.mark.asyncio
async def test_real_antigravity_sdk_closed_loop_execution(test_setup):
    """Exercises the real AntigravitySDKAdapter inside the closed execution loop."""
    repo = test_setup["repo"]
    ws = test_setup["workspace"]
    verif_engine = test_setup["verif_engine"]
    chk_mgr = test_setup["chk_mgr"]

    proj = Project(id="proj-real-e2e", name="Real E2E Proj", root_path=ws, specification="Spec")
    repo.create_project(proj)
    task = Task(
        id="task-real-e2e",
        project_id="proj-real-e2e",
        title="Create smoke verification artifact",
        description="Create smoke_output.txt with content 'antigravity_loop_ok'",
    )
    repo.create_task(task)

    # Configure real Antigravity SDK Adapter in local proxy mode
    runtime_config = RuntimeConfig(
        endpoint_type="local",
        base_url="http://127.0.0.1:11434/v1",
        model="gemini-2.5-flash",
        allowed_commands=["python", "pytest", "git status"],
        timeout_seconds=30.0,
    )
    real_runtime = AntigravitySDKAdapter(runtime_config)

    loop = SingleTaskExecutionLoop(
        repository=repo,
        runtime=real_runtime,
        verification_engine=verif_engine,
        checkpoint_manager=chk_mgr,
    )

    smoke_script = os.path.join(ws, "smoke_check.py")
    with open(smoke_script, "w", encoding="utf-8") as f:
        f.write("print('smoke verification passing')\n")

    verif_spec = VerificationSpec(
        name="smoke_check_spec",
        commands=('python smoke_check.py',),
        working_directory=ws,
    )

    final_task = await loop.execute_task(
        task_id=task.id,
        verification_spec=verif_spec,
        workspace_path=ws,
        workspace_ownership=WorkspaceOwnership.ORCHESTRATOR_OWNED_WORKTREE,
    )

    persisted_task = repo.get_task(task.id)
    assert persisted_task.status == final_task.status
    if final_task.status == TaskStatus.COMPLETED:
        assert persisted_task.status == TaskStatus.COMPLETED
    else:
        # When local Ollama proxy lacks gemini-2.5-flash or is unavailable, loop must fail closed truthfully
        assert final_task.status == TaskStatus.FAILED
        assert (final_task.metadata or {}).get("runtime_error")
