"""End-to-end pilot execution test verifying AEO against a real Git repository."""

import asyncio
import json
import os
import re
import subprocess
import pytest
from click.testing import CliRunner

from src.cli.factory import build_orchestrator_service
from src.cli.main import cli
from src.policies.confinement import get_sanitized_git_env
from src.scheduler.models import GraphExecutionStatus
from src.tasks.models import TaskStatus
from src.worktree.models import IntegrationPolicy


def _init_git_repo(path: str) -> None:
    """Initializes a valid Git repository with initial commit."""
    env = get_sanitized_git_env()
    subprocess.run(["git", "init"], cwd=path, check=True, capture_output=True, env=env)
    subprocess.run(["git", "config", "user.name", "AEO Operator"], cwd=path, check=True, capture_output=True, env=env)
    subprocess.run(["git", "config", "user.email", "aeo-operator@example.com"], cwd=path, check=True, capture_output=True, env=env)
    
    readme = os.path.join(path, "README.md")
    with open(readme, "w", encoding="utf-8") as f:
        f.write("# Pilot Test Repository\nInitial baseline commit.\n")
    
    subprocess.run(["git", "add", "README.md"], cwd=path, check=True, capture_output=True, env=env)
    subprocess.run(["git", "commit", "-m", "Initial commit"], cwd=path, check=True, capture_output=True, env=env)


@pytest.mark.asyncio
async def test_end_to_end_pilot_real_repo(tmp_path, monkeypatch):
    """Executes the complete AEO lifecycle: init -> plan -> review -> execute -> integrate against a real repo."""
    monkeypatch.setenv("AEO_RUNTIME", "action")
    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    _init_git_repo(str(repo_dir))
    
    db_file = tmp_path / "pilot_orchestrator.db"
    service, db_mgr = build_orchestrator_service(
        db_path=str(db_file),
        integration_policy=IntegrationPolicy.DIRECT_MERGE,
    )

    task_desc = (
        "Write math_tools.py and tests/test_math_tools.py.\n\n"
        "```write_file: math_tools.py\n"
        '"""Mathematical calculation utility functions."""\n\n'
        "def add(a: float, b: float) -> float:\n"
        "    return a + b\n\n"
        "def multiply(a: float, b: float) -> float:\n"
        "    return a * b\n\n"
        "def factorial(n: int) -> int:\n"
        "    if n < 0:\n"
        '        raise ValueError("Factorial is not defined for negative integers.")\n'
        "    if n in (0, 1):\n"
        "        return 1\n"
        "    result = 1\n"
        "    for i in range(2, n + 1):\n"
        "        result *= i\n"
        "    return result\n"
        "```\n\n"
        "```write_file: tests/test_math_tools.py\n"
        "import pytest\n"
        "from math_tools import add, multiply, factorial\n\n"
        "def test_add():\n"
        "    assert add(2, 3) == 5\n"
        "    assert add(-1, 1) == 0\n\n"
        "def test_multiply():\n"
        "    assert multiply(3, 4) == 12\n"
        "    assert multiply(0, 100) == 0\n\n"
        "def test_factorial():\n"
        "    assert factorial(0) == 1\n"
        "    assert factorial(1) == 1\n"
        "    assert factorial(5) == 120\n"
        "    with pytest.raises(ValueError):\n"
        "        factorial(-1)\n"
        "```\n"
    )

    plan_json = {
        "summary": "Implement math_tools module with unit tests and verification",
        "tasks": [
            {
                "id": "TASK-001",
                "title": "Implement math_tools.py and tests/test_math_tools.py",
                "description": task_desc,
                "objective": "Provide verified math operations",
                "priority": "HIGH",
                "acceptance_criteria": [
                    "math_tools.py is implemented",
                    "tests/test_math_tools.py is implemented",
                    "pytest passes cleanly",
                ],
                "verification_commands": [
                    "python -m pytest tests/test_math_tools.py -v",
                ],
            }
        ],
    }

    specification = f"Implement math_tools module with unit tests.\n\n```json\n{json.dumps(plan_json, indent=2)}\n```\n"

    # 1. Create Project
    project = service.create_project(
        name="PilotMathProject",
        root_path=str(repo_dir),
        specification=specification,
    )
    assert project.id is not None
    assert project.name == "PilotMathProject"

    # 2. Inspect Repository
    inspection = service.inspect_repository(project.id)
    assert inspection["exists"] is True
    assert inspection["is_git_repository"] is True
    assert "README.md" in inspection["files"]

    # 3. Generate Plan
    graph, plan_resp = await service.generate_plan(project_id=project.id)
    assert graph.version == 1
    assert len(graph.tasks) >= 1
    tasks_list = list(graph.tasks.values())
    task0 = tasks_list[0]
    assert task0.id == "TASK-001"

    # 4. Review & Approve Plan
    review = service.get_plan_review(project_id=project.id)
    assert review.content_hash is not None

    approved_graph, approval_event = service.approve_plan(
        project_id=project.id,
        expected_content_hash=review.content_hash,
        notes="Operator approved pilot plan",
    )
    assert approved_graph.status.value == "APPROVED"

    # 5. Execute Project
    exec_result = await service.execute_project(
        project_id=project.id,
        workspace_path=str(repo_dir),
    )
    assert exec_result.status == GraphExecutionStatus.COMPLETED

    # 6. Integrate into main repository branch
    integ_results = service.integrate_project(
        project_id=project.id,
        policy=IntegrationPolicy.DIRECT_MERGE,
    )
    assert len(integ_results["results"]) >= 1
    assert integ_results["results"][0]["success"] is True

    # 7. Verify filesystem state in target repo
    math_tools_file = repo_dir / "math_tools.py"
    test_file = repo_dir / "tests" / "test_math_tools.py"
    assert math_tools_file.exists(), "math_tools.py was not created in the target workspace"
    assert test_file.exists(), "tests/test_math_tools.py was not created in the target workspace"

    # 8. Execute independent test verification via subprocess
    test_run = subprocess.run(
        ["python", "-m", "pytest", "tests/test_math_tools.py", "-v"],
        cwd=str(repo_dir),
        capture_output=True,
        text=True,
    )
    assert test_run.returncode == 0, f"Pytest failed in target repo:\n{test_run.stdout}\n{test_run.stderr}"
    assert "3 passed" in test_run.stdout

    # 9. Verify Project Status
    summary = service.get_project_status(project.id)
    assert summary.status.value == "COMPLETED"
    assert summary.tasks_completed >= 1
    assert summary.tasks_failed == 0


def test_end_to_end_cli_pilot(tmp_path, monkeypatch):
    """Verifies that the aeo CLI commands execute the complete pilot workflow."""
    monkeypatch.setenv("AEO_RUNTIME", "action")
    repo_dir = tmp_path / "cli_repo"
    repo_dir.mkdir()
    _init_git_repo(str(repo_dir))
    
    db_file = tmp_path / "cli_orchestrator.db"
    runner = CliRunner()

    task_desc = (
        "Implement greeting module.\n\n"
        "```write_file: greet.py\n"
        "def hello(name: str) -> str:\n"
        '    return f"Hello, {name}!"\n'
        "```\n\n"
        "```write_file: test_greet.py\n"
        "from greet import hello\n"
        "def test_hello():\n"
        '    assert hello("AEO") == "Hello, AEO!"\n'
        "```\n"
    )

    plan_json = {
        "summary": "Implement greeting module with test",
        "tasks": [
            {
                "id": "TASK-001",
                "title": "Create greet module and test",
                "description": task_desc,
                "objective": "Provide greeting functionality",
                "priority": "HIGH",
                "acceptance_criteria": ["greet.py exists", "pytest passes"],
                "verification_commands": ["python -m pytest test_greet.py -v"],
            }
        ],
    }

    spec = f"Greeting service.\n\n```json\n{json.dumps(plan_json, indent=2)}\n```\n"

    # 1. aeo init
    init_res = runner.invoke(cli, [
        "--db-path", str(db_file),
        "init",
        "--name", "CliPilotProject",
        "--path", str(repo_dir),
        "--spec", spec,
    ])
    assert init_res.exit_code == 0, f"Init failed: {init_res.output}"
    assert "PROJECT INITIALIZED SUCCESSFULLY" in init_res.output
    # Extract project ID
    m = re.search(r"Project ID:\s+([a-f0-9-]+)", init_res.output)
    assert m is not None
    project_id = m.group(1)

    # 2. aeo plan
    plan_res = runner.invoke(cli, [
        "--db-path", str(db_file),
        "plan",
        project_id,
    ])
    assert plan_res.exit_code == 0, f"Plan failed: {plan_res.output}"

    # 3. aeo review show (to get canonical content hash)
    show_res = runner.invoke(cli, [
        "--db-path", str(db_file),
        "--json",
        "review",
        "show",
        project_id,
    ])
    assert show_res.exit_code == 0, f"Review show failed: {show_res.output}"
    review_json = json.loads(show_res.output)
    content_hash = review_json.get("content_hash")
    assert content_hash is not None

    # 4. aeo review approve
    approve_res = runner.invoke(cli, [
        "--db-path", str(db_file),
        "review",
        "approve",
        project_id,
        "--hash", content_hash,
        "--notes", "Approved via CLI runner",
    ])
    assert approve_res.exit_code == 0, f"Review approve failed: {approve_res.output}"
    assert "APPROVED" in approve_res.output

    # 5. aeo run
    run_res = runner.invoke(cli, [
        "--db-path", str(db_file),
        "run",
        project_id,
    ])
    assert run_res.exit_code == 0, f"Run failed: {run_res.output}"
    assert "COMPLETED" in run_res.output

    # 6. aeo integrate
    integ_res = runner.invoke(cli, [
        "--db-path", str(db_file),
        "integrate",
        project_id,
    ])
    assert integ_res.exit_code == 0, f"Integrate failed: {integ_res.output}"

    # 7. aeo status
    status_res = runner.invoke(cli, [
        "--db-path", str(db_file),
        "status",
        project_id,
    ])
    assert status_res.exit_code == 0, f"Status failed: {status_res.output}"
    assert "COMPLETED" in status_res.output

    # 8. Verify generated files in real workspace
    assert (repo_dir / "greet.py").exists(), "greet.py does not exist in repo root"
    assert (repo_dir / "test_greet.py").exists(), "test_greet.py does not exist in repo root"
