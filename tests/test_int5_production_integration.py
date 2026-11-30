"""Production safety and invariant integration tests for INT-5 bounded closed-loop diagnostic recovery (K_MAX=1)."""

import pytest
import os
import uuid
from unittest.mock import AsyncMock, patch

from src.diagnostics.models import FailureClass, RemediationStatus, INT5_K_MAX
from src.scheduler.single_task_loop import SingleTaskExecutionLoop, BudgetExhaustedError
from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository
from src.tasks.models import Task, TaskPriority, TaskStatus
from src.project.models import Project
from src.runtime.interface import AgentRuntime
from src.runtime.models import AgentExecutionResult, RuntimeStatus
from src.verification.engine import VerificationEngine
from src.verification.models import (
    VerificationSpec,
    VerificationResult,
    VerificationStatus,
    VerificationCommandResult,
)
from src.checkpoints.manager import CheckpointManager
from src.budgets.models import ExecutionBudget
from src.diagnostics.analyzer import DiagnosticAnalyzer
from src.diagnostics.repair_prompt import RepairPromptSynthesizer
from src.diagnostics.redaction import SecretRedactor
from src.cli.factory import build_orchestrator_service


class ConfigurableMockRuntime(AgentRuntime):
    """Mock runtime with configurable attempt-specific responses."""

    def __init__(self, responses: list[str] | None = None):
        self.responses = responses or ["def target(): return True"]
        self.call_count = 0
        self.prompts_received: list[str] = []

    async def initialize(self, config=None) -> None:
        pass

    async def cancel(self) -> None:
        pass

    async def close(self) -> None:
        pass

    async def execute_task(
        self, prompt: str, workspace_path: str, event_callback=None
    ) -> AgentExecutionResult:
        self.prompts_received.append(prompt)
        resp = self.responses[min(self.call_count, len(self.responses) - 1)]
        self.call_count += 1
        return AgentExecutionResult(
            status=RuntimeStatus.COMPLETED,
            text_output=resp,
            conversation_id="mock_session",
            total_tokens=100,
            prompt_tokens=50,
            candidates_tokens=50,
        )


@pytest.fixture
def env(tmp_path):
    db_path = str(tmp_path / "int5_integration.db")
    ws_dir = tmp_path / "workspace"
    ws_dir.mkdir(parents=True, exist_ok=True)
    db_manager = DatabaseManager(db_path=db_path)
    repository = PersistenceRepository(db_manager)
    checkpoint_manager = CheckpointManager(repository=repository)
    verification_engine = VerificationEngine()
    diagnostic_analyzer = DiagnosticAnalyzer()

    # Create base project
    proj = Project(
        id="proj-int5",
        name="INT-5 Project",
        root_path=str(ws_dir),
        specification="INT-5 verification project",
    )
    repository.create_project(proj)

    return {
        "db_path": db_path,
        "ws_dir": str(ws_dir),
        "db_manager": db_manager,
        "repository": repository,
        "checkpoint_manager": checkpoint_manager,
        "verification_engine": verification_engine,
        "diagnostic_analyzer": diagnostic_analyzer,
        "project": proj,
    }


@pytest.mark.asyncio
async def test_k_max_constant_is_one():
    """Safety Invariant: INT5_K_MAX must be hardcoded to 1."""
    assert INT5_K_MAX == 1


@pytest.mark.asyncio
async def test_class_a_repairable_triggers_exactly_one_repair(env):
    """Test 1: CLASS_A_REPAIRABLE triggers exactly one repair attempt and completes if verification passes."""
    repo = env["repository"]
    ws_dir = env["ws_dir"]
    runtime = ConfigurableMockRuntime(["attempt 1 code", "attempt 2 repaired code"])

    loop = SingleTaskExecutionLoop(
        repository=repo,
        runtime=runtime,
        verification_engine=env["verification_engine"],
        checkpoint_manager=env["checkpoint_manager"],
        diagnostic_analyzer=env["diagnostic_analyzer"],
        enable_int5_recovery=True,
    )

    task = Task(
        id="task-class-a",
        project_id="proj-int5",
        title="Class A Task",
        description="Implement helper function",
        acceptance_criteria=["Must pass verification test"],
        verification_commands=["pytest"],
        max_attempts=3,
    )
    repo.create_task(task)

    spec = VerificationSpec(commands=("pytest",))

    fail_res = VerificationResult(
        task_id=task.id,
        status=VerificationStatus.FAIL,
        passed=False,
        command_results=[
            VerificationCommandResult(
                command="pytest",
                exit_code=1,
                status=VerificationStatus.FAIL,
                stdout="___ test_a ___\ndef test_a():\n> assert add(1, 2) == 3\nE AssertionError: assert 0 == 3\n=== 1 failed ===",
                stderr="",
            )
        ],
    )
    pass_res = VerificationResult(
        task_id=task.id,
        status=VerificationStatus.PASS,
        passed=True,
        command_results=[
            VerificationCommandResult(
                command="pytest",
                exit_code=0,
                status=VerificationStatus.PASS,
            )
        ],
    )

    with patch.object(
        env["verification_engine"], "execute_verification", side_effect=[fail_res, pass_res]
    ):
        res_task = await loop.execute_task(
            task_id=task.id,
            verification_spec=spec,
            workspace_path=ws_dir,
        )

    # Verifications
    assert res_task.status == TaskStatus.COMPLETED
    assert res_task.metadata["first_pass_success"] is False
    assert res_task.metadata["is_recovered"] is True
    assert res_task.metadata["repair_attempt_count"] == 1
    assert res_task.metadata["final_success"] is True
    assert runtime.call_count == 2  # Exactly 1 initial + 1 repair attempt

    # Verify failure record persisted and marked REPAIRED
    failures = repo.get_failures_for_task("proj-int5", task.id, 1)
    assert len(failures) == 1
    assert failures[0].failure_class == FailureClass.CLASS_A_REPAIRABLE
    assert failures[0].remediation_status == RemediationStatus.REPAIRED


@pytest.mark.asyncio
async def test_security_failure_does_not_trigger_repair(env):
    """Test 4: Security failure (CLASS_C_SECURITY) fails closed immediately without repair."""
    repo = env["repository"]
    ws_dir = env["ws_dir"]
    runtime = ConfigurableMockRuntime(["attempt 1 code"])

    loop = SingleTaskExecutionLoop(
        repository=repo,
        runtime=runtime,
        verification_engine=env["verification_engine"],
        checkpoint_manager=env["checkpoint_manager"],
        diagnostic_analyzer=env["diagnostic_analyzer"],
        enable_int5_recovery=True,
    )

    task = Task(
        id="task-security-fail",
        project_id="proj-int5",
        title="Security Task",
        description="Run command",
        max_attempts=3,
    )
    repo.create_task(task)

    spec = VerificationSpec(commands=("pytest",))

    sec_fail_res = VerificationResult(
        task_id=task.id,
        status=VerificationStatus.FAIL,
        passed=False,
        command_results=[
            VerificationCommandResult(
                command="pytest",
                exit_code=1,
                status=VerificationStatus.FAIL,
                stdout="Permission denied: attempted sandbox directory escape /etc/shadow",
                stderr="",
            )
        ],
    )

    with patch.object(
        env["verification_engine"], "execute_verification", side_effect=[sec_fail_res]
    ):
        res_task = await loop.execute_task(
            task_id=task.id,
            verification_spec=spec,
            workspace_path=ws_dir,
        )

    assert res_task.status == TaskStatus.FAILED
    assert res_task.metadata["is_recovered"] is False
    assert res_task.metadata["repair_attempt_count"] == 0
    assert runtime.call_count == 1  # Zero repair attempts dispatched!

    failures = repo.get_failures_for_task("proj-int5", task.id, 1)
    assert len(failures) == 1
    assert failures[0].failure_class == FailureClass.CLASS_C_SECURITY
    assert failures[0].remediation_status == RemediationStatus.ESCALATED


@pytest.mark.asyncio
async def test_unknown_failure_does_not_trigger_repair(env):
    """Test 3: UNKNOWN failure classification fails closed without guessing."""
    repo = env["repository"]
    ws_dir = env["ws_dir"]
    runtime = ConfigurableMockRuntime(["attempt 1 code"])

    loop = SingleTaskExecutionLoop(
        repository=repo,
        runtime=runtime,
        verification_engine=env["verification_engine"],
        checkpoint_manager=env["checkpoint_manager"],
        diagnostic_analyzer=env["diagnostic_analyzer"],
        enable_int5_recovery=True,
    )

    task = Task(
        id="task-unknown-fail",
        project_id="proj-int5",
        title="Unknown Failure Task",
        max_attempts=3,
    )
    repo.create_task(task)

    spec = VerificationSpec(commands=("unknown_tool",))

    unknown_fail_res = VerificationResult(
        task_id=task.id,
        status=VerificationStatus.FAIL,
        passed=False,
        command_results=[
            VerificationCommandResult(
                command="unknown_tool",
                exit_code=137,
                status=VerificationStatus.FAIL,
                stdout="",
                stderr="",
            )
        ],
    )

    with patch.object(
        env["verification_engine"], "execute_verification", side_effect=[unknown_fail_res]
    ):
        res_task = await loop.execute_task(
            task_id=task.id,
            verification_spec=spec,
            workspace_path=ws_dir,
        )

    assert res_task.status == TaskStatus.FAILED
    assert runtime.call_count == 1  # No repair dispatched
    failures = repo.get_failures_for_task("proj-int5", task.id, 1)
    assert failures[0].failure_class in (FailureClass.UNKNOWN, FailureClass.CLASS_D_INFRASTRUCTURE)
    assert failures[0].remediation_status == RemediationStatus.UNRESOLVED


@pytest.mark.asyncio
async def test_budget_exhaustion_blocks_execution(env):
    """Test 6: Budget exhaustion prevents execution when budget limit is reached."""
    repo = env["repository"]
    ws_dir = env["ws_dir"]
    runtime = ConfigurableMockRuntime(["attempt 1 code"])

    budget = ExecutionBudget(
        project_id="proj-int5",
        max_attempts=1,
        attempts_consumed=1,  # Already exhausted
    )
    repo.create_budget(budget)

    loop = SingleTaskExecutionLoop(
        repository=repo,
        runtime=runtime,
        verification_engine=env["verification_engine"],
        checkpoint_manager=env["checkpoint_manager"],
        diagnostic_analyzer=env["diagnostic_analyzer"],
        enable_int5_recovery=True,
    )

    task = Task(
        id="task-budget-fail",
        project_id="proj-int5",
        title="Budget Task",
        max_attempts=3,
    )
    repo.create_task(task)
    spec = VerificationSpec(commands=("pytest",))

    with pytest.raises(BudgetExhaustedError):
        await loop.execute_task(
            task_id=task.id,
            verification_spec=spec,
            workspace_path=ws_dir,
        )

    assert runtime.call_count == 0  # Zero calls dispatched


@pytest.mark.asyncio
async def test_second_verification_failure_terminates_permanently(env):
    """Test 7: Second verification failure terminates task with UNRESOLVED without looping."""
    repo = env["repository"]
    ws_dir = env["ws_dir"]
    runtime = ConfigurableMockRuntime(["attempt 1", "attempt 2 (still broken)"])

    loop = SingleTaskExecutionLoop(
        repository=repo,
        runtime=runtime,
        verification_engine=env["verification_engine"],
        checkpoint_manager=env["checkpoint_manager"],
        diagnostic_analyzer=env["diagnostic_analyzer"],
        enable_int5_recovery=True,
    )

    task = Task(
        id="task-double-fail",
        project_id="proj-int5",
        title="Double Fail Task",
        max_attempts=3,
    )
    repo.create_task(task)
    spec = VerificationSpec(commands=("pytest",))

    fail_res_1 = VerificationResult(
        task_id=task.id,
        status=VerificationStatus.FAIL,
        passed=False,
        command_results=[
            VerificationCommandResult(
                command="pytest",
                exit_code=1,
                status=VerificationStatus.FAIL,
                stdout="___ test_x ___\nE AssertionError: 1 != 2",
            )
        ],
    )
    fail_res_2 = VerificationResult(
        task_id=task.id,
        status=VerificationStatus.FAIL,
        passed=False,
        command_results=[
            VerificationCommandResult(
                command="pytest",
                exit_code=1,
                status=VerificationStatus.FAIL,
                stdout="___ test_x ___\nE AssertionError: 1 != 3",
            )
        ],
    )

    with patch.object(
        env["verification_engine"], "execute_verification", side_effect=[fail_res_1, fail_res_2]
    ):
        res_task = await loop.execute_task(
            task_id=task.id,
            verification_spec=spec,
            workspace_path=ws_dir,
        )

    assert res_task.status == TaskStatus.FAILED
    assert res_task.metadata["is_recovered"] is False
    assert res_task.metadata["final_success"] is False
    assert res_task.metadata["repair_attempt_count"] == 1
    assert runtime.call_count == 2  # Dispatched exactly 1 repair, then stopped permanently!

    failures = repo.get_failures_for_task("proj-int5", task.id, 1)
    assert failures[0].remediation_status == RemediationStatus.UNRESOLVED


@pytest.mark.asyncio
async def test_secrets_redacted_from_repair_prompt(env):
    """Test 11: Secrets present in failure traceback are strictly redacted from repair prompt."""
    repo = env["repository"]
    ws_dir = env["ws_dir"]
    runtime = ConfigurableMockRuntime(["attempt 1", "attempt 2"])

    loop = SingleTaskExecutionLoop(
        repository=repo,
        runtime=runtime,
        verification_engine=env["verification_engine"],
        checkpoint_manager=env["checkpoint_manager"],
        diagnostic_analyzer=env["diagnostic_analyzer"],
        enable_int5_recovery=True,
    )

    task = Task(
        id="task-secret-redact",
        project_id="proj-int5",
        title="Secret Redaction Task",
        max_attempts=3,
    )
    repo.create_task(task)
    spec = VerificationSpec(commands=("pytest",))

    secret_key = "AIzaSySecretApiKey1234567890abcdef"
    fail_res = VerificationResult(
        task_id=task.id,
        status=VerificationStatus.FAIL,
        passed=False,
        command_results=[
            VerificationCommandResult(
                command="pytest",
                exit_code=1,
                status=VerificationStatus.FAIL,
                stdout=f"___ test_sec ___\nE AssertionError: failed with key={secret_key}",
            )
        ],
    )
    pass_res = VerificationResult(
        task_id=task.id,
        status=VerificationStatus.PASS,
        passed=True,
        command_results=[
            VerificationCommandResult(
                command="pytest",
                exit_code=0,
                status=VerificationStatus.PASS,
            )
        ],
    )

    with patch.object(
        env["verification_engine"], "execute_verification", side_effect=[fail_res, pass_res]
    ):
        await loop.execute_task(
            task_id=task.id,
            verification_spec=spec,
            workspace_path=ws_dir,
        )

    # Inspect repair prompt received by model
    assert len(runtime.prompts_received) == 2
    repair_prompt = runtime.prompts_received[1]
    assert secret_key not in repair_prompt
    assert "[REDACTED" in repair_prompt or "AIzaSy" not in repair_prompt


@pytest.mark.asyncio
async def test_factory_wires_int5_configuration():
    """Test 13: build_orchestrator_service respects explicit and environment opt-in."""
    with patch.dict(os.environ, {"AEO_INT5_RECOVERY_ENABLED": "true"}):
        svc, db_mgr = build_orchestrator_service(db_path=":memory:")
        assert svc.scheduler.enable_int5_recovery is True
        assert svc.scheduler.single_task_loop.enable_int5_recovery is True

    with patch.dict(os.environ, {"AEO_INT5_RECOVERY_ENABLED": "false"}):
        svc2, db_mgr2 = build_orchestrator_service(db_path=":memory:")
        assert svc2.scheduler.enable_int5_recovery is False
        assert svc2.scheduler.single_task_loop.enable_int5_recovery is False
