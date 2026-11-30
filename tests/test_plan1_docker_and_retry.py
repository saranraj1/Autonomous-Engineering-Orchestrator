"""Integration tests for Plan 1 Phase B & C: Docker Sandbox, Fuzzy Edits/Grep/JSON Tools, and Task Retry-with-Guidance."""

from __future__ import annotations

import asyncio
from pathlib import Path
import subprocess

import pytest

from src.cli.factory import build_orchestrator_service
from src.policies.docker_sandbox import (
    ContainerSandboxRunner,
    DockerSandboxStatus,
    resolve_execution_sandbox_mode,
)
from src.runtime.local_action_runtime import LocalWorkspaceActionRuntime
from src.runtime.models import RuntimeStatus
from src.tasks.models import TaskStatus


def _init_git_repo(repo_dir: Path) -> None:
    repo_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo_dir, check=True, capture_output=True)
    (repo_dir / "calc.py").write_text(
        "class Calculator:\n    def add(self, a, b):\n        return a - b\n",
        encoding="utf-8",
    )
    (repo_dir / "test_calc.py").write_text(
        "from calc import Calculator\ndef test_add():\n    assert Calculator().add(2, 3) == 5\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "add", "."], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "initial buggy"], cwd=repo_dir, check=True, capture_output=True)


def test_docker_sandbox_hardened_args_and_fail_closed(tmp_path: Path) -> None:
    runner = ContainerSandboxRunner(image="python:3.11-slim", memory_limit="1g", cpu_limit="1", pids_limit=64, network_mode="none")
    argv = runner.build_docker_run_args(["python", "-m", "pytest", "-q"], str(tmp_path))
    assert "--cap-drop=ALL" in argv
    assert "--security-opt=no-new-privileges" in argv
    assert "--network=none" in argv
    assert any(a.endswith(":/workspace") for a in argv)

    offline = DockerSandboxStatus(available=False, docker_binary=None, detail="no daemon")
    with pytest.raises(RuntimeError, match="requires an active Docker daemon"):
        resolve_execution_sandbox_mode("docker_container", docker_status=offline)

    mode, _ = resolve_execution_sandbox_mode("auto", docker_status=offline)
    assert mode == "worktree_local"


def test_fuzzy_edit_grep_search_and_json_tool_payload(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    target = ws / "service.py"
    target.write_text(
        "class Auth:\n    def check(self, token):\n        # verify token\n        return False\n",
        encoding="utf-8",
    )

    rt = LocalWorkspaceActionRuntime()

    # 1. Test grep_search via fenced block
    grep_res = asyncio.run(rt.execute_task("```grep_search: def check\n```", str(ws)))
    assert grep_res.status == RuntimeStatus.COMPLETED
    assert "service.py:" in grep_res.text_output

    # 2. Test JSON tool block + indentation-tolerant fuzzy edit_file (search has 0 indent instead of 8 spaces!)
    json_prompt = (
        '```json\n'
        '{\n'
        '  "actions": [\n'
        '    {\n'
        '      "action": "edit_file",\n'
        '      "path": "service.py",\n'
        '      "search": "# verify token\\nreturn False",\n'
        '      "replace": "# verified\\n        return bool(token)"\n'
        '    }\n'
        '  ]\n'
        '}\n'
        '```'
    )
    edit_res = asyncio.run(rt.execute_task(json_prompt, str(ws)))
    assert edit_res.status == RuntimeStatus.COMPLETED
    updated = target.read_text(encoding="utf-8")
    assert "return bool(token)" in updated


def test_single_task_retry_with_operator_hint_and_worktree_browser(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AEO_RUNTIME", "local")
    repo_dir = tmp_path / "retry_repo"
    _init_git_repo(repo_dir)
    db_path = tmp_path / "retry.db"

    service, _ = build_orchestrator_service(
        db_path=str(db_path),
        enable_int5_recovery=False,
        runtime=LocalWorkspaceActionRuntime(),
    )
    proj = service.create_project(
        name="retry-demo",
        root_path=str(repo_dir),
        specification="Fix Calculator.add to return a + b.",
        metadata={"target_branch": "master", "execution_strategy": "single", "execution_sandbox": "worktree_local"},
    )
    updated_summary = service.update_project_settings(proj.id, execution_strategy="adaptive")
    assert updated_summary.metadata["execution_strategy"] == "adaptive"

    # Build a 1-task plan using a no-op prompt initially so verification fails, then retry with fix action!
    from src.tasks.graph import TaskGraph, GraphStatus
    from src.tasks.models import Task

    graph = TaskGraph(
        project_id=proj.id,
        version=1,
        status=GraphStatus.APPROVED,
        tasks={
            "TASK-FIX": Task(
                id="TASK-FIX",
                project_id=proj.id,
                graph_version=1,
                title="Fix add method",
                description="Change return a - b to return a + b in calc.py.",
                verification_commands=("python -m pytest -q",),
                metadata={"expected_files": ["calc.py"]},
            )
        },
    )
    service.repository.create_graph(graph)
    service.repository.update_project(
        service.get_project(proj.id)
    )

    # First run fails verification because Mock/Action runtime gets a non-mutating description
    exec_res = asyncio.run(service.execute_project(proj.id, version=1))
    assert exec_res.status.value == "FAILED"

    # Retry single task with explicit hint + direct patch in hint-aware prompt, overriding cmd cleanly
    service.update_project_settings(proj.id, execution_strategy="single")
    hint_with_patch = (
        "Replace subtraction with addition:\n"
        "```edit_file: calc.py\n"
        "<<<<<<< SEARCH\n"
        "        return a - b\n"
        "=======\n"
        "        return a + b\n"
        ">>>>>>> REPLACE\n"
        "```"
    )
    retried = asyncio.run(
        service.retry_task(
            project_id=proj.id,
            task_id="TASK-FIX",
            hint=hint_with_patch,
            override_verification_cmd="python -m pytest test_calc.py -q",
        )
    )
    assert retried.status in (TaskStatus.READY_FOR_INTEGRATION, TaskStatus.INTEGRATED, TaskStatus.COMPLETED)

    # Worktree file browser API works with confinement & redaction
    wt_files = service.list_worktree_files(proj.id, "TASK-FIX")
    paths = [f["path"] for f in wt_files["files"]]
    assert "calc.py" in paths

    file_data = service.read_worktree_file(proj.id, "TASK-FIX", "calc.py")
    assert "return a + b" in file_data["content"]

    with pytest.raises(ValueError, match="escapes"):
        service.read_worktree_file(proj.id, "TASK-FIX", "../outside.txt")
