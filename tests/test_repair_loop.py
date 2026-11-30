"""Integration tests for closed-loop diagnostic repair, failure persistence, security hard-stop, and CLI inspection."""

import json
import pytest
from unittest.mock import AsyncMock, patch
from click.testing import CliRunner

from src.cli.main import cli
from src.cli.factory import build_orchestrator_service
from src.tasks.models import Task, TaskPriority, TaskStatus
from src.tasks.graph import TaskGraph, GraphStatus
from src.project.models import Project
from src.runtime.interface import AgentRuntime
from src.runtime.models import AgentExecutionResult, RuntimeStatus
from src.verification.models import VerificationResult, VerificationStatus, VerificationCommandResult
from src.diagnostics.models import FailureClass, RemediationStatus
from src.planner.schema import ProposedPlan, ProposedTask
from src.planner.mock_provider import MockPlannerProvider


class MockRuntime(AgentRuntime):
    """Mock AgentRuntime returning successful execution results without invoking real Antigravity subprocess."""

    async def initialize(self, config=None) -> None:
        pass

    async def cancel(self) -> None:
        pass

    async def close(self) -> None:
        pass

    async def execute_task(self, prompt: str, workspace_path: str, event_callback=None) -> AgentExecutionResult:
        return AgentExecutionResult(
            status=RuntimeStatus.COMPLETED,
            text_output="Mock execution succeeded.",
            conversation_id="mock_session",
        )


@pytest.fixture
def repair_env(tmp_path):
    db_path = str(tmp_path / "repair_orchestrator.db")
    ws_dir = tmp_path / "workspace"
    ws_dir.mkdir(parents=True, exist_ok=True)
    runner = CliRunner()
    return {"db_path": db_path, "ws_dir": str(ws_dir), "runner": runner}


@pytest.mark.asyncio
async def test_closed_loop_diagnostic_repair(repair_env):
    """Verifies that an initial verification failure triggers diagnostic extraction, repair prompt synthesis, and successful remediation on retry."""
    db_path = repair_env["db_path"]
    ws_dir = repair_env["ws_dir"]
    service, db_mgr = build_orchestrator_service(db_path=db_path, runtime=MockRuntime())

    # 1. Create project
    proj = service.create_project(name="Repair Project", root_path=ws_dir, specification="Build shopping cart.")
    
    # 2. Plan and approve
    t1 = Task(
        id="TASK-CART",
        project_id=proj.id,
        title="Shopping Cart Component",
        description="Implement Cart with total() method.",
        status=TaskStatus.READY,
        priority=TaskPriority.HIGH,
        acceptance_criteria=["total() returns sum of items"],
        verification_commands=["pytest tests/test_cart.py"],
    )
    g = TaskGraph(project_id=proj.id, version=1, status=GraphStatus.APPROVED, tasks={"TASK-CART": t1})
    service.repository.save_graph(g)

    # Mock verification: Attempt 1 FAILS with pytest AssertionError; Attempt 2 PASSES
    attempt_count = 0
    async def _mock_verif(task_id, spec, workspace_boundary=None, run_id=None, **kw):
        nonlocal attempt_count
        attempt_count += 1
        if attempt_count == 1:
            cmd_res = VerificationCommandResult(
                command="pytest tests/test_cart.py",
                exit_code=1,
                status=VerificationStatus.FAIL,
                stdout="",
                stderr="""
                ________________________________ test_cart_total _______________________________
                    def test_cart_total():
                >       assert cart.total() == 30
                E       AssertionError: assert 0 == 30
                tests/test_cart.py:12: AssertionError
                """,
                duration_seconds=0.1,
            )
            return VerificationResult(
                task_id=task_id,
                passed=False,
                status=VerificationStatus.FAIL,
                summary="Tests failed with AssertionError",
                command_results=(cmd_res,),
                evidence_hash="fail_hash_1",
            )
        else:
            cmd_res = VerificationCommandResult(
                command="pytest tests/test_cart.py",
                exit_code=0,
                status=VerificationStatus.PASS,
                stdout="1 passed in 0.05s",
                stderr="",
                duration_seconds=0.05,
            )
            return VerificationResult(
                task_id=task_id,
                passed=True,
                status=VerificationStatus.PASS,
                summary="All tests passed cleanly",
                command_results=(cmd_res,),
                evidence_hash="pass_hash_2",
            )

    service.scheduler.single_task_loop.verification_engine.execute_verification = _mock_verif

    # Execute project
    result = await service.execute_project(proj.id)

    # Assertions
    assert result.status.value == "COMPLETED"
    assert "TASK-CART" in result.tasks_completed
    assert attempt_count == 2

    # Check failure record in SQLite
    failures = service.repository.get_failures_for_task(proj.id, "TASK-CART", 1)
    assert len(failures) == 1
    fail_rec = failures[0]
    assert fail_rec.failure_class == FailureClass.CLASS_A_REPAIRABLE
    assert fail_rec.diagnostic.error_type == "AssertionError"
    assert fail_rec.diagnostic.failed_test_name == "test_cart_total"
    assert "tests/test_cart.py" in fail_rec.diagnostic.suspect_files
    assert fail_rec.remediation_status == RemediationStatus.REPAIRED


@pytest.mark.asyncio
async def test_security_violation_hard_stop(repair_env):
    """Verifies that Class C security violations halt execution immediately with zero retries."""
    db_path = repair_env["db_path"]
    ws_dir = repair_env["ws_dir"]
    service, db_mgr = build_orchestrator_service(db_path=db_path, runtime=MockRuntime())

    proj = service.create_project(name="Security Project", root_path=ws_dir, specification="Spec")
    t1 = Task(
        id="TASK-SEC",
        project_id=proj.id,
        title="Sec Task",
        description="D",
        status=TaskStatus.READY,
        priority=TaskPriority.HIGH,
        verification_commands=["pytest"],
    )
    g = TaskGraph(project_id=proj.id, version=1, status=GraphStatus.APPROVED, tasks={"TASK-SEC": t1})
    service.repository.save_graph(g)

    attempts = 0
    async def _mock_sec_verif(task_id, spec, workspace_boundary=None, run_id=None, **kw):
        nonlocal attempts
        attempts += 1
        cmd_res = VerificationCommandResult(
            command="pytest",
            exit_code=1,
            status=VerificationStatus.FAIL,
            stdout="",
            stderr="SecurityError: Sandbox confinement policy violation: path escape outside workspace boundary",
            duration_seconds=0.1,
        )
        return VerificationResult(
            task_id=task_id,
            passed=False,
            status=VerificationStatus.FAIL,
            summary="Security policy breach",
            command_results=(cmd_res,),
            evidence_hash="sec_hash",
        )

    service.scheduler.single_task_loop.verification_engine.execute_verification = _mock_sec_verif

    result = await service.execute_project(proj.id)

    # Graph pauses immediately; zero automatic retries
    assert result.status.value == "PAUSED"
    assert attempts == 1
    assert "TASK-SEC" in result.tasks_paused

    failures = service.repository.get_failures_for_task(proj.id, "TASK-SEC", 1)
    assert len(failures) == 1
    assert failures[0].failure_class == FailureClass.CLASS_C_SECURITY
    assert failures[0].remediation_status == RemediationStatus.ESCALATED


def test_cli_inspect_failures_flag(repair_env):
    """Verifies that `aeo inspect <project_id> --failures` renders structured failure history."""
    db_path = repair_env["db_path"]
    ws_dir = repair_env["ws_dir"]
    runner = repair_env["runner"]

    mock_planner = MockPlannerProvider()
    plan = ProposedPlan(
        summary="Comprehensive test plan for failure inspection.",
        tasks=[
            ProposedTask(
                id="TASK-INSPECT-1",
                title="Inspect Failure Task",
                description="Task to test inspect.",
                objective="Test inspect.",
                acceptance_criteria=["Passes verification"],
                verification_commands=["pytest"],
            )
        ],
        dependencies=[],
    )
    mock_planner.enqueue_response(plan.model_dump_json())

    def _failing_build(db_path_arg=None, **kwargs):
        service, db_mgr = build_orchestrator_service(
            db_path=db_path_arg or db_path,
            planner_provider=mock_planner,
            runtime=MockRuntime(),
        )
        async def _failing_verif(task_id, spec, workspace_boundary=None, run_id=None, **kw):
            cmd_res = VerificationCommandResult(
                command="pytest",
                exit_code=1,
                status=VerificationStatus.FAIL,
                stdout="",
                stderr="""
                ________________________________ test_logic ____________________________________
                    def test_logic():
                >       assert 1 == 2
                E       AssertionError: assert 1 == 2
                tests/test_inspect.py:5: AssertionError
                """,
                duration_seconds=0.1,
            )
            return VerificationResult(
                task_id=task_id,
                passed=False,
                status=VerificationStatus.FAIL,
                summary="Assertion failed in test_logic",
                command_results=(cmd_res,),
                evidence_hash="fail_hash",
            )
        service.scheduler.single_task_loop.verification_engine.execute_verification = _failing_verif
        return service, db_mgr

    with patch("src.cli.main.build_orchestrator_service", side_effect=_failing_build):
        init_res = runner.invoke(cli, ["--db-path", db_path, "--json", "init", "-n", "Fail Inspect", "-p", ws_dir, "-s", "Spec."])
        proj_id = json.loads(init_res.output)["id"]
        runner.invoke(cli, ["--db-path", db_path, "plan", proj_id])
        show_res = runner.invoke(cli, ["--db-path", db_path, "--json", "review", "show", proj_id])
        hash_val = json.loads(show_res.output)["content_hash"]
        runner.invoke(cli, ["--db-path", db_path, "review", "approve", proj_id, "--hash", hash_val])
        runner.invoke(cli, ["--db-path", db_path, "run", proj_id])

        # Inspect with --failures
        inspect_res = runner.invoke(cli, ["--db-path", db_path, "inspect", proj_id, "--failures"])
        assert inspect_res.exit_code == 0
        assert "EXECUTION INSPECTION:" in inspect_res.output
        assert "AssertionError" in inspect_res.output
        assert "test_logic" in inspect_res.output
        assert "tests/test_inspect.py" in inspect_res.output
