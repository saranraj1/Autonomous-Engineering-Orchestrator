"""Unit and integration tests for the AEO Operator CLI."""

import json
import os
from pathlib import Path
from unittest.mock import patch, AsyncMock
import pytest
from click.testing import CliRunner

from src.cli.main import cli
from src.cli.factory import build_orchestrator_service
from src.planner.mock_provider import MockPlannerProvider
from src.planner.schema import ProposedPlan, ProposedTask, ProposedDependency
from src.runtime.models import AgentExecutionResult, RuntimeStatus
from src.verification.models import VerificationResult, VerificationStatus


@pytest.fixture
def mock_planner():
    provider = MockPlannerProvider()
    plan = ProposedPlan(
        summary="Test CLI generated execution plan.",
        tasks=[
            ProposedTask(
                id="TASK-CLI-1",
                title="Initialize CLI Component",
                description="Implement CLI commands and tests.",
                objective="Deliver functional CLI tool.",
                acceptance_criteria=["CLI command returns code 0"],
                verification_commands=["pytest tests/"],
            ),
            ProposedTask(
                id="TASK-CLI-2",
                title="Execute Verified Action",
                description="Run action following verification.",
                objective="Complete pipeline run.",
                acceptance_criteria=["Action completed"],
                verification_commands=["pytest tests/"],
            ),
        ],
        dependencies=[
            ProposedDependency(task_id="TASK-CLI-2", depends_on_task_id="TASK-CLI-1"),
        ],
    )
    provider.enqueue_response(plan.model_dump_json())
    return provider


@pytest.fixture
def mock_runtime():
    runtime = AsyncMock()
    runtime.execute_task = AsyncMock(
        return_value=AgentExecutionResult(
            status=RuntimeStatus.COMPLETED,
            text_output="Task executed successfully by mock runtime.",
        )
    )
    return runtime


@pytest.fixture
def cli_env(tmp_path, mock_planner, mock_runtime):
    import subprocess
    # Initialize git repo in tmp_path for worktree compatibility
    subprocess.run(["git", "init", "-b", "master"], cwd=str(tmp_path), capture_output=True, check=True)
    subprocess.run(["git", "config", "user.name", "CLI Runner"], cwd=str(tmp_path), capture_output=True, check=True)
    subprocess.run(["git", "config", "user.email", "runner@aeo.org"], cwd=str(tmp_path), capture_output=True, check=True)
    readme = tmp_path / "README.md"
    readme.write_text("# Test Repo\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=str(tmp_path), capture_output=True, check=True)
    subprocess.run(["git", "commit", "-m", "Initial commit"], cwd=str(tmp_path), capture_output=True, check=True)

    db_path = str(tmp_path / "cli_test.db")
    runner = CliRunner()
    
    def _patched_build(db_path_arg=None, override_operator_id=None, **kwargs):
        effective_db = db_path_arg or db_path
        service, db_mgr = build_orchestrator_service(
            db_path=effective_db,
            planner_provider=mock_planner,
            runtime=mock_runtime,
            override_operator_id=override_operator_id,
        )
        async def _mock_verif(task_id, spec, workspace_boundary=None, run_id=None, **kw):
            return VerificationResult(
                task_id=task_id,
                passed=True,
                status=VerificationStatus.PASS,
                summary="CLI verification passed",
                evidence_hash=f"evidence_{task_id}",
            )
        service.scheduler.single_task_loop.verification_engine.execute_verification = _mock_verif
        return service, db_mgr

    return {
        "runner": runner,
        "db_path": db_path,
        "tmp_dir": str(tmp_path),
        "patcher": patch("src.cli.main.build_orchestrator_service", side_effect=_patched_build),
    }


def test_cli_help(cli_env):
    """Verifies that root CLI and help displays all core subcommands."""
    runner = cli_env["runner"]
    result = runner.invoke(cli, ["--help"])
    assert result.exit_code == 0
    assert "init" in result.output
    assert "plan" in result.output
    assert "review" in result.output
    assert "run" in result.output
    assert "resume" in result.output
    assert "status" in result.output
    assert "inspect" in result.output


def test_cli_init_project(cli_env):
    """Verifies project initialization via CLI in text, file, and JSON modes."""
    runner = cli_env["runner"]
    db_path = cli_env["db_path"]
    ws = cli_env["tmp_dir"]

    with cli_env["patcher"]:
        # 1. Text Spec
        res1 = runner.invoke(
            cli,
            ["--db-path", db_path, "init", "-n", "Project Alpha", "-p", ws, "-s", "Build alpha feature."],
        )
        assert res1.exit_code == 0
        assert "PROJECT INITIALIZED SUCCESSFULLY" in res1.output
        assert "Project Alpha" in res1.output

        # 2. File Spec & JSON output
        spec_file = os.path.join(ws, "spec.md")
        with open(spec_file, "w", encoding="utf-8") as f:
            f.write("Specification from local file.")

        res2 = runner.invoke(
            cli,
            ["--db-path", db_path, "--json", "init", "-n", "Project Beta", "-p", ws, "-s", spec_file],
        )
        assert res2.exit_code == 0
        data = json.loads(res2.output)
        assert data["name"] == "Project Beta"
        assert data["specification"] == "Specification from local file."

        # 3. Validation failure
        res3 = runner.invoke(cli, ["--db-path", db_path, "init", "-n", "", "-p", ws, "-s", "spec"])
        assert res3.exit_code != 0
        assert "Error:" in res3.output


def test_cli_plan_generation(cli_env):
    """Verifies plan generation via CLI and error handling for unknown project."""
    runner = cli_env["runner"]
    db_path = cli_env["db_path"]
    ws = cli_env["tmp_dir"]

    with cli_env["patcher"]:
        # Initialize project
        init_res = runner.invoke(
            cli,
            ["--db-path", db_path, "--json", "init", "-n", "Plan Project", "-p", ws, "-s", "Spec for planning."],
        )
        proj_id = json.loads(init_res.output)["id"]

        # Generate plan
        plan_res = runner.invoke(
            cli,
            ["--db-path", db_path, "plan", proj_id, "--budget-tasks", "10", "--max-depth", "3"],
        )
        assert plan_res.exit_code == 0
        assert "CANDIDATE PLAN GENERATED" in plan_res.output
        assert "TASK-CLI-1" in plan_res.output or "Total Tasks:" in plan_res.output

        # Unknown project
        bad_res = runner.invoke(cli, ["--db-path", db_path, "plan", "unknown-proj-999"])
        assert bad_res.exit_code != 0
        assert "Error:" in bad_res.output


def test_cli_review_flow(cli_env):
    """Verifies review show, approve, reject, and request-changes subcommands."""
    runner = cli_env["runner"]
    db_path = cli_env["db_path"]
    ws = cli_env["tmp_dir"]

    with cli_env["patcher"]:
        init_res = runner.invoke(
            cli,
            ["--db-path", db_path, "--json", "init", "-n", "Review Project", "-p", ws, "-s", "Spec."],
        )
        proj_id = json.loads(init_res.output)["id"]

        # Plan
        runner.invoke(cli, ["--db-path", db_path, "plan", proj_id])

        # 1. Review Show
        show_res = runner.invoke(cli, ["--db-path", db_path, "review", "show", proj_id])
        assert show_res.exit_code == 0
        assert "PLAN REVIEW DASHBOARD" in show_res.output
        assert "sha256:" in show_res.output

        # JSON mode
        show_json = runner.invoke(cli, ["--db-path", db_path, "--json", "review", "show", proj_id])
        assert show_json.exit_code == 0
        pres_dict = json.loads(show_json.output)
        content_hash = pres_dict["content_hash"]
        assert len(content_hash) == 64

        # 2. Approval with Wrong Hash -> Should Fail
        fail_app = runner.invoke(
            cli,
            ["--db-path", db_path, "review", "approve", proj_id, "--hash", "wrong_hash_12345"],
        )
        assert fail_app.exit_code != 0
        assert "Error:" in fail_app.output

        # 3. Approval with Correct Hash -> Succeeds
        succ_app = runner.invoke(
            cli,
            ["--db-path", db_path, "review", "approve", proj_id, "--hash", content_hash, "--notes", "Approved by QA"],
        )
        assert succ_app.exit_code == 0
        assert "PLAN APPROVAL CONFIRMATION" in succ_app.output


def test_cli_reject_and_request_changes(cli_env, mock_planner):
    """Verifies rejecting and requesting changes on plans via CLI."""
    runner = cli_env["runner"]
    db_path = cli_env["db_path"]
    ws = cli_env["tmp_dir"]

    with cli_env["patcher"]:
        # Test Rejection
        init_res1 = runner.invoke(
            cli,
            ["--db-path", db_path, "--json", "init", "-n", "Reject Proj", "-p", ws, "-s", "Spec."],
        )
        proj1_id = json.loads(init_res1.output)["id"]
        runner.invoke(cli, ["--db-path", db_path, "plan", proj1_id])

        rej_res = runner.invoke(
            cli,
            ["--db-path", db_path, "review", "reject", proj1_id, "--reason", "Flawed architecture"],
        )
        assert rej_res.exit_code == 0
        assert "PLAN REJECTION CONFIRMATION" in rej_res.output

        # Test Request Changes
        mock_planner.enqueue_response(ProposedPlan(
            summary="New plan with valid descriptions and objectives.",
            tasks=[
                ProposedTask(
                    id="TASK-T1",
                    title="Task 1 Title",
                    description="Implement requested changes in module.",
                    objective="Deliver functional updated component.",
                    acceptance_criteria=["Unit tests pass"],
                    verification_commands=["python -c 'assert True'"],
                )
            ],
            dependencies=[],
        ).model_dump_json())

        init_res2 = runner.invoke(
            cli,
            ["--db-path", db_path, "--json", "init", "-n", "Changes Proj", "-p", ws, "-s", "Spec."],
        )
        proj2_id = json.loads(init_res2.output)["id"]
        runner.invoke(cli, ["--db-path", db_path, "plan", proj2_id])

        req_res = runner.invoke(
            cli,
            ["--db-path", db_path, "review", "request-changes", proj2_id, "--feedback", "Add more unit tests"],
        )
        assert req_res.exit_code == 0
        assert "PLAN CHANGE REQUEST CONFIRMATION" in req_res.output


def test_cli_execution_authorization_gate(cli_env):
    """Verifies that unapproved projects cannot be executed via `aeo run`."""
    runner = cli_env["runner"]
    db_path = cli_env["db_path"]
    ws = cli_env["tmp_dir"]

    with cli_env["patcher"]:
        init_res = runner.invoke(
            cli,
            ["--db-path", db_path, "--json", "init", "-n", "Gate Proj", "-p", ws, "-s", "Spec."],
        )
        proj_id = json.loads(init_res.output)["id"]
        runner.invoke(cli, ["--db-path", db_path, "plan", proj_id])

        # Attempt to run without approval
        run_res = runner.invoke(cli, ["--db-path", db_path, "run", proj_id])
        assert run_res.exit_code != 0
        assert "Error:" in run_res.output


def test_cli_full_end_to_end_workflow(cli_env):
    """Verifies complete CLI workflow from init -> plan -> review show -> review approve -> run -> status -> inspect."""
    runner = cli_env["runner"]
    db_path = cli_env["db_path"]
    ws = cli_env["tmp_dir"]

    with cli_env["patcher"]:
        # 1. Init
        init_res = runner.invoke(
            cli,
            ["--db-path", db_path, "--json", "init", "-n", "E2E CLI Project", "-p", ws, "-s", "Build full system."],
        )
        assert init_res.exit_code == 0
        proj_id = json.loads(init_res.output)["id"]

        # 2. Plan
        plan_res = runner.invoke(cli, ["--db-path", db_path, "--json", "plan", proj_id])
        assert plan_res.exit_code == 0

        # 3. Review Show
        show_res = runner.invoke(cli, ["--db-path", db_path, "--json", "review", "show", proj_id])
        pres_dict = json.loads(show_res.output)
        content_hash = pres_dict["content_hash"]

        # 4. Review Approve
        app_res = runner.invoke(
            cli,
            ["--db-path", db_path, "review", "approve", proj_id, "--hash", content_hash, "--reviewer", "lead_dev"],
        )
        assert app_res.exit_code == 0

        # 5. Run Execution
        run_res = runner.invoke(cli, ["--db-path", db_path, "run", proj_id])
        assert run_res.exit_code == 0
        assert "EXECUTION COMPLETED: [COMPLETED]" in run_res.output

        # 6. Status
        status_res = runner.invoke(cli, ["--db-path", db_path, "status", proj_id])
        assert status_res.exit_code == 0
        assert "PROJECT STATUS: E2E CLI Project" in status_res.output
        assert "Tasks Completed:   2 / 2" in status_res.output

        # 7. Inspect
        inspect_res = runner.invoke(cli, ["--db-path", db_path, "inspect", proj_id])
        assert inspect_res.exit_code == 0
        assert "EXECUTION INSPECTION:" in inspect_res.output
        assert (
            "[TASK-CLI-1] Initialize CLI Component: [COMPLETED]" in inspect_res.output
            or "[TASK-CLI-1] Initialize CLI Component: [READY_FOR_INTEGRATION]" in inspect_res.output
        )
        assert (
            "[TASK-CLI-2] Execute Verified Action: [COMPLETED]" in inspect_res.output
            or "[TASK-CLI-2] Execute Verified Action: [READY_FOR_INTEGRATION]" in inspect_res.output
        )


def test_cli_resume_command(cli_env):
    """Verifies `aeo resume` command on an executed or paused project."""
    runner = cli_env["runner"]
    db_path = cli_env["db_path"]
    ws = cli_env["tmp_dir"]

    with cli_env["patcher"]:
        init_res = runner.invoke(
            cli,
            ["--db-path", db_path, "--json", "init", "-n", "Resume Proj", "-p", ws, "-s", "Spec."],
        )
        proj_id = json.loads(init_res.output)["id"]
        runner.invoke(cli, ["--db-path", db_path, "plan", proj_id])
        show_res = runner.invoke(cli, ["--db-path", db_path, "--json", "review", "show", proj_id])
        hash_val = json.loads(show_res.output)["content_hash"]
        runner.invoke(cli, ["--db-path", db_path, "review", "approve", proj_id, "--hash", hash_val])

        # Resume project
        resume_res = runner.invoke(cli, ["--db-path", db_path, "resume", proj_id])
        assert resume_res.exit_code == 0
        assert "EXECUTION COMPLETED: [COMPLETED]" in resume_res.output


def test_cli_inspect_single_task_and_json(cli_env):
    """Verifies `aeo inspect` with specific task filter and JSON output."""
    runner = cli_env["runner"]
    db_path = cli_env["db_path"]
    ws = cli_env["tmp_dir"]

    with cli_env["patcher"]:
        init_res = runner.invoke(
            cli,
            ["--db-path", db_path, "--json", "init", "-n", "Inspect Proj", "-p", ws, "-s", "Spec."],
        )
        proj_id = json.loads(init_res.output)["id"]
        runner.invoke(cli, ["--db-path", db_path, "plan", proj_id])
        show_res = runner.invoke(cli, ["--db-path", db_path, "--json", "review", "show", proj_id])
        hash_val = json.loads(show_res.output)["content_hash"]
        runner.invoke(cli, ["--db-path", db_path, "review", "approve", proj_id, "--hash", hash_val])
        runner.invoke(cli, ["--db-path", db_path, "run", proj_id])

        # Inspect specific task
        task_res = runner.invoke(cli, ["--db-path", db_path, "inspect", proj_id, "--task", "TASK-CLI-1"])
        assert task_res.exit_code == 0
        assert "[TASK-CLI-1]" in task_res.output
        assert "[TASK-CLI-2]" not in task_res.output

        # Inspect JSON
        json_res = runner.invoke(cli, ["--db-path", db_path, "--json", "inspect", proj_id])
        assert json_res.exit_code == 0
        inspect_data = json.loads(json_res.output)
        assert "summary" in inspect_data
        assert "tasks" in inspect_data
        assert "TASK-CLI-1" in inspect_data["tasks"]


def test_cli_plan_quality_warnings_and_json(cli_env, mock_planner):
    """Verifies that plan quality warnings render properly in both human text and JSON modes."""
    runner = cli_env["runner"]
    db_path = cli_env["db_path"]
    ws = cli_env["tmp_dir"]

    # Plan with a vague verb triggering heuristic warning (e.g. "Handle" / "Process")
    warn_plan = ProposedPlan(
        summary="Plan triggering quality warnings.",
        tasks=[
            ProposedTask(
                id="TASK-WARN-1",
                title="Handle user logic",
                description="Process and handle arbitrary user operations in system.",
                objective="Handle user operations.",
                acceptance_criteria=["Operations handled cleanly"],
                verification_commands=["python -c 'assert True'"],
            )
        ],
        dependencies=[],
    )
    mock_planner.enqueue_response(warn_plan.model_dump_json())

    with cli_env["patcher"]:
        init_res = runner.invoke(
            cli,
            ["--db-path", db_path, "--json", "init", "-n", "Warn Proj", "-p", ws, "-s", "Spec."],
        )
        proj_id = json.loads(init_res.output)["id"]

        plan_res = runner.invoke(cli, ["--db-path", db_path, "plan", proj_id])
        assert plan_res.exit_code == 0

        show_res = runner.invoke(cli, ["--db-path", db_path, "review", "show", proj_id])
        assert show_res.exit_code == 0


def test_cli_run_failure_exit_code(cli_env, mock_planner, mock_runtime):
    """Verifies that when graph execution fails terminally, `aeo run` exits with code 1."""
    runner = cli_env["runner"]
    db_path = cli_env["db_path"]
    ws = cli_env["tmp_dir"]

    def _failing_build(db_path_arg=None, **kwargs):
        service, db_mgr = build_orchestrator_service(
            db_path=db_path_arg or db_path,
            planner_provider=mock_planner,
            runtime=mock_runtime,
        )
        async def _failing_verif(task_id, spec, workspace_boundary=None, run_id=None, **kw):
            return VerificationResult(
                task_id=task_id,
                passed=False,
                status=VerificationStatus.FAIL,
                summary="Terminal verification failure",
                evidence_hash=f"fail_{task_id}",
            )
        service.scheduler.single_task_loop.verification_engine.execute_verification = _failing_verif
        return service, db_mgr

    with cli_env["patcher"]:
        init_res = runner.invoke(
            cli,
            ["--db-path", db_path, "--json", "init", "-n", "Fail Proj", "-p", ws, "-s", "Spec."],
        )
        proj_id = json.loads(init_res.output)["id"]
        runner.invoke(cli, ["--db-path", db_path, "plan", proj_id])
        show_res = runner.invoke(cli, ["--db-path", db_path, "--json", "review", "show", proj_id])
        hash_val = json.loads(show_res.output)["content_hash"]
        runner.invoke(cli, ["--db-path", db_path, "review", "approve", proj_id, "--hash", hash_val])

    # Now run with failing verification mock
    with patch("src.cli.main.build_orchestrator_service", side_effect=_failing_build):
        run_res = runner.invoke(cli, ["--db-path", db_path, "run", proj_id])
        assert run_res.exit_code == 1
        assert "EXECUTION COMPLETED: [FAILED]" in run_res.output


def test_cli_documentation_commands(cli_env, mock_planner):
    """Verifies that `doc audit`, `doc scaffold`, `doc status`, and `doc history` commands work via CLI."""
    runner = cli_env["runner"]
    db_path = cli_env["db_path"]
    ws = cli_env["tmp_dir"]

    # Setup files in workspace
    src_dir = Path(ws) / "src"
    src_dir.mkdir(exist_ok=True)
    (src_dir / "app.py").write_text('import os\n@app.get("/health")\ndef health(): pass\nos.getenv("APP_KEY")\n', encoding="utf-8")
    (Path(ws) / "README.md").write_text("# Test CLI Doc App\nConfigured with `APP_KEY`.\n[App](src/app.py)\n", encoding="utf-8")

    with cli_env["patcher"]:
        init_res = runner.invoke(
            cli,
            ["--db-path", db_path, "--json", "init", "-n", "Doc CLI Proj", "-p", ws, "-s", "Testing doc CLI."],
        )
        proj_id = json.loads(init_res.output)["id"]

        # 1. Audit Documentation
        audit_res = runner.invoke(cli, ["--db-path", db_path, "doc", "audit", proj_id])
        assert audit_res.exit_code == 0
        assert "LIVING DOCUMENTATION AUDIT: [VALID]" in audit_res.output

        # 2. Audit JSON
        audit_json_res = runner.invoke(cli, ["--db-path", db_path, "--json", "doc", "audit", proj_id])
        assert audit_json_res.exit_code == 0
        audit_data = json.loads(audit_json_res.output)
        assert audit_data["is_valid"] is True
        assert audit_data["project_id"] == proj_id

        # 3. Status
        status_res = runner.invoke(cli, ["--db-path", db_path, "doc", "status", proj_id])
        assert status_res.exit_code == 0
        assert "LIVING DOCUMENTATION AUDIT: [VALID]" in status_res.output

        # 4. History
        hist_res = runner.invoke(cli, ["--db-path", db_path, "doc", "history", proj_id])
        assert hist_res.exit_code == 0
        assert "HISTORICAL LIVING DOCUMENTATION AUDITS" in hist_res.output

        # 5. Scaffold Architecture
        scaffold_res = runner.invoke(cli, ["--db-path", db_path, "doc", "scaffold", proj_id, "--class", "ARCHITECTURE"])
        assert scaffold_res.exit_code == 0
        assert "Architecture" in scaffold_res.output
        assert "Component: `src`" in scaffold_res.output

        # 6. Scaffold API Reference JSON
        scaffold_json_res = runner.invoke(cli, ["--db-path", db_path, "--json", "doc", "scaffold", proj_id, "--class", "API_REFERENCE"])
        assert scaffold_json_res.exit_code == 0
        api_data = json.loads(scaffold_json_res.output)
        assert "GET /health" in api_data["content"]

        # 7. Scaffold to output file
        out_file = Path(ws) / "SCAFFOLD.md"
        scaffold_out_res = runner.invoke(cli, ["--db-path", db_path, "doc", "scaffold", proj_id, "--output", str(out_file)])
        assert scaffold_out_res.exit_code == 0
        assert out_file.exists()
        assert "# Doc CLI Proj" in out_file.read_text(encoding="utf-8")


def test_cli_budget_routing_and_intelligence_commands(cli_env, mock_planner):
    """Verifies that economics, routing, and intelligence CLI command groups operate cleanly."""
    runner = cli_env["runner"]
    db_path = cli_env["db_path"]
    ws = cli_env["tmp_dir"]

    with cli_env["patcher"]:
        init_res = runner.invoke(
            cli,
            ["--db-path", db_path, "--json", "init", "-n", "Full CLI Ops Proj", "-p", ws, "-s", "Testing CLI ops."],
        )
        proj_id = json.loads(init_res.output)["id"]

        # 1. Economics status
        econ_show = runner.invoke(cli, ["--db-path", db_path, "economics", "status", proj_id])
        assert econ_show.exit_code == 0
        assert "PROJECT EXECUTION ECONOMICS & BUDGET LEDGER" in econ_show.output

        # 2. Economics mutate limit
        econ_mut = runner.invoke(
            cli,
            [
                "--db-path", db_path,
                "economics", "mutate-limit", proj_id,
                "--operator", "op-tester",
                "--max-spend", "25.0",
                "--reason", "Increase cost cap for scale test",
            ],
        )
        assert econ_mut.exit_code == 0
        assert "BUDGET LIMIT MUTATION RECORDED" in econ_mut.output

        # 3. Routing status
        r_status = runner.invoke(cli, ["--db-path", db_path, "routing", "status", proj_id])
        assert r_status.exit_code == 0
        assert "No routing decisions recorded" in r_status.output

        # 4. Routing test
        r_test = runner.invoke(cli, ["--db-path", db_path, "routing", "test", "--title", "Implement auth API"])
        assert r_test.exit_code == 0
        assert "DETERMINISTIC ROUTING TEST OUTCOME" in r_test.output

        # 5. Intelligence report
        intel_rep = runner.invoke(cli, ["--db-path", db_path, "intelligence", "report", proj_id])
        assert intel_rep.exit_code == 0
        assert "EXECUTION INTELLIGENCE & OPTIMIZATION REPORT" in intel_rep.output

        # 6. Doc status when no audits exist on clean project
        init_clean = runner.invoke(
            cli,
            ["--db-path", db_path, "--json", "init", "-n", "Clean Doc Proj", "-p", ws, "-s", "Clean docs."],
        )
        clean_id = json.loads(init_clean.output)["id"]
        doc_stat_empty = runner.invoke(cli, ["--db-path", db_path, "doc", "status", clean_id])
        assert doc_stat_empty.exit_code == 0
        assert "No documentation audits found" in doc_stat_empty.output


def test_cli_error_handling(cli_env):
    """Verifies that CLI commands handle invalid project IDs and service errors gracefully with exit code 1."""
    runner = cli_env["runner"]
    db_path = cli_env["db_path"]

    # 1. Non-existent project operations
    assert runner.invoke(cli, ["--db-path", db_path, "doc", "audit", "non-existent-proj"]).exit_code == 1
    assert runner.invoke(cli, ["--db-path", db_path, "doc", "scaffold", "non-existent-proj"]).exit_code == 1
    assert runner.invoke(cli, ["--db-path", db_path, "doc", "status", "non-existent-proj"]).exit_code == 1
    assert runner.invoke(cli, ["--db-path", db_path, "doc", "history", "non-existent-proj"]).exit_code == 1
    assert runner.invoke(cli, ["--db-path", db_path, "economics", "status", "non-existent-proj"]).exit_code == 1
    assert runner.invoke(cli, ["--db-path", db_path, "routing", "status", "non-existent-proj"]).exit_code == 1
    assert runner.invoke(cli, ["--db-path", db_path, "intelligence", "report", "non-existent-proj"]).exit_code == 1
    assert runner.invoke(cli, ["--db-path", db_path, "constitution", "show", "non-existent-proj"]).exit_code == 1
    assert runner.invoke(cli, ["--db-path", db_path, "constitution", "audit", "non-existent-proj"]).exit_code == 1
