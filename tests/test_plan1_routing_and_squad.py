"""Integration tests for Plan 1 Phase A: Live DynamicModelRouter failover, Adaptive 4+1 Squad, and Distributed Gate."""

from __future__ import annotations

import asyncio
from pathlib import Path
import subprocess

import pytest

from src.agents.runtime_handlers import (
    _detect_public_api_changes,
    build_live_role_handlers,
    select_execution_strategy,
)
from src.agents.roles import AgentRole
from src.distributed.gate import evaluate_distributed_readiness
from src.observability.events import OrchestrationEvent
from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository
from src.project.models import Project
from src.routing.dynamic_router import DynamicModelRouter
from src.runtime.local_action_runtime import LocalWorkspaceActionRuntime
from src.tasks.models import Task
from src.verification.engine import VerificationEngine
from src.verification.models import VerificationSpec


def _init_git_repo(repo_dir: Path) -> None:
    repo_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo_dir, check=True, capture_output=True)
    (repo_dir / "app.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    (repo_dir / "test_app.py").write_text(
        "from app import add\ndef test_add():\n    assert add(1, 2) == 3\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "add", "."], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "initial"], cwd=repo_dir, check=True, capture_output=True)


def test_dynamic_router_429_opens_circuit_and_fails_over(tmp_path: Path) -> None:
    db = DatabaseManager(db_path=str(tmp_path / "router.db"))
    repo = PersistenceRepository(db)

    pool = [
        ("gemini", "gemini-3.1-pro"),
        ("dahl", "DeepSeek-V4"),
    ]
    router = DynamicModelRouter(repository=repo, default_candidate_pool=pool)
    task = Task(
        id="TASK-R1",
        project_id="PRJ-R1",
        title="Implement RS256 JWT verifier",
        description="Verify RSA signatures cleanly.",
    )
    first = router.route_task(task)
    first_provider = first.selected_provider
    first_model = first.selected_model
    assert first_provider in ("gemini", "dahl")

    # Simulate repeated 429 rate-limit failures until circuit trips
    for _ in range(3):
        router.record_execution_outcome(
            provider=first_provider,
            model=first_model,
            success=False,
            error_message="HTTP 429 Too Many Requests",
            status_code=429,
        )

    second = router.route_task(task)
    assert second.selected_provider != first_provider
    db.close()


def test_execution_strategy_selection_per_project_opt_in() -> None:
    assert select_execution_strategy(None, complexity_tier="COMPLEX", risk_level="HIGH_RISK") == "single"
    assert select_execution_strategy("single", complexity_tier="CRITICAL", risk_level="HIGH_RISK") == "single"
    assert select_execution_strategy("adaptive", complexity_tier="TRIVIAL", risk_level="LOW_RISK") == "single"
    assert select_execution_strategy("adaptive", complexity_tier="COMPLEX", risk_level="MEDIUM_RISK") == "squad"
    assert select_execution_strategy("adaptive", complexity_tier="SIMPLE", risk_level="HIGH_RISK") == "squad"
    assert select_execution_strategy("squad", complexity_tier="TRIVIAL", risk_level="LOW_RISK") == "squad"


def test_squad_4_plus_1_executes_in_repo_and_triggers_tech_writer_on_public_api(tmp_path: Path) -> None:
    repo_dir = tmp_path / "squad_repo"
    _init_git_repo(repo_dir)

    prompt = (
        "```write_file: app.py\n"
        "def add(a: int, b: int) -> int:\n"
        "    return a + b\n"
        "\n"
        "def multiply(a: int, b: int) -> int:\n"
        "    return a * b\n"
        "```\n"
        "```write_file: test_app.py\n"
        "from app import add, multiply\n"
        "def test_math():\n"
        "    assert add(2, 3) == 5\n"
        "    assert multiply(3, 4) == 12\n"
        "```\n"
    )
    events: list[OrchestrationEvent] = []
    choreographer = build_live_role_handlers(
        runtime=LocalWorkspaceActionRuntime(),
        verification_engine=VerificationEngine(),
        workspace_path=str(repo_dir),
        verification_spec=VerificationSpec(name="v1", commands=("python -m pytest -q",)),
        base_prompt=prompt,
        event_emitter=lambda et, tid, p: events.append(OrchestrationEvent(event_type=et, task_id=tid, payload=p)),
        task_id="TASK-SQ1",
        run_id="run-sq1",
    )
    task = Task(
        id="TASK-SQ1",
        project_id="PRJ-SQ1",
        title="Add multiply helper",
        description="Expose multiply() cleanly.",
        metadata={"expected_files": ["app.py", "test_app.py"]},
    )
    res = choreographer.execute_team_lifecycle(
        task=task,
        project_id="PRJ-SQ1",
        run_id="run-sq1",
        initial_context={"expected_files": ["app.py", "test_app.py"]},
    )
    assert res.status.value == "SUCCESS"
    assert _detect_public_api_changes(str(repo_dir), ["app.py"]) is True
    roles_seen = {ev.payload.get("role") for ev in events if "role" in ev.payload}
    assert AgentRole.ARCHITECT.value in roles_seen
    assert AgentRole.VERIFIER.value in roles_seen
    assert AgentRole.CODER.value in roles_seen
    assert AgentRole.CRITIC.value in roles_seen
    assert AgentRole.TECH_WRITER.value in roles_seen


def test_distributed_gate_disabled_unless_opted_in_and_postgres(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AEO_DISTRIBUTED_ENABLED", raising=False)
    off = evaluate_distributed_readiness(db_backend=type("SQLiteDB", (), {"backend_name": "sqlite"})())
    assert off.enabled is False

    monkeypatch.setenv("AEO_DISTRIBUTED_ENABLED", "true")
    sqlite_blocked = evaluate_distributed_readiness(db_backend=type("SQLiteDB", (), {"backend_name": "sqlite"})())
    assert sqlite_blocked.enabled is False
    assert "PostgreSQL" in sqlite_blocked.reason

    no_nodes = evaluate_distributed_readiness(
        db_backend=type("PostgresDB", (), {"backend_name": "postgres"})(),
        min_free_ram_mb=1,
        online_nodes_count=0,
    )
    assert no_nodes.enabled is False

    ready = evaluate_distributed_readiness(
        db_backend=type("PostgresDB", (), {"backend_name": "postgres"})(),
        min_free_ram_mb=1,
        online_nodes_count=2,
    )
    assert ready.enabled is True


def test_routed_non_antigravity_provider_bridges_llm_actions_and_commits_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verifies non-antigravity providers routed via DynamicModelRouter run workspace actions and meter tokens."""
    from src.cli.factory import build_orchestrator_service
    from src.observability.events import OrchestrationEventType
    from src.runtime.provider_adapter import ProviderRuntimeAdapter
    from src.runtime.provider_models import ModelExecutionRequest, ModelExecutionResult
    from src.economics.models import MetricOrigin
    from src.tasks.graph import TaskGraph, GraphStatus
    from src.tasks.models import TaskStatus

    monkeypatch.setenv("AEO_DYNAMIC_ROUTING", "true")
    repo_dir = tmp_path / "bridged_repo"
    _init_git_repo(repo_dir)
    db_file = tmp_path / "bridged.db"
    events: list[OrchestrationEvent] = []

    service, _ = build_orchestrator_service(db_path=str(db_file), event_sink=events.append)

    class _FakeGeminiAdapter(ProviderRuntimeAdapter):
        def __init__(self) -> None:
            self.calls = 0

        @property
        def provider_name(self) -> str:
            return "gemini"

        async def check_health(self, model: str | None = None):
            from src.routing.models import ProviderHealth
            return ProviderHealth(provider="gemini", model=model or "gemini-2.5-pro", is_available=True)

        async def execute(self, request: ModelExecutionRequest) -> ModelExecutionResult:
            self.calls += 1
            if self.calls == 1:
                text = '{"actions": [{"action": "grep_search", "path": ".", "pattern": "def add"}]}'
            else:
                text = (
                    '{"tool": "apply_patch", "arguments": {'
                    '"file_path": "app.py", '
                    '"old_text": "return a + b", '
                    '"new_text": "return (a + b)"}}'
                )
            return ModelExecutionResult(
                provider="gemini",
                model=request.selected_model,
                category=request.category,
                text_output=text,
                stdout=text,
                input_tokens=40,
                output_tokens=20,
                token_usage_origin=MetricOrigin.PROVIDER_REPORTED,
                latency_ms=12.0,
                is_success=True,
            )

    fake_gemini = _FakeGeminiAdapter()
    service.scheduler.single_task_loop.model_executor.provider_registry.register_adapter(fake_gemini)
    # Configure router pool to select fake_gemini explicitly
    service.model_router.default_candidate_pool = [("gemini", "gemini-2.5-pro")]

    proj = service.create_project(
        name="bridge-test",
        root_path=str(repo_dir),
        specification="Update add formatting.",
        metadata={"execution_strategy": "single", "execution_sandbox": "worktree_local"},
    )
    graph = TaskGraph(
        project_id=proj.id,
        version=1,
        status=GraphStatus.APPROVED,
        tasks={
            "TASK-BR": Task(
                id="TASK-BR",
                project_id=proj.id,
                graph_version=1,
                title="Update helper formatting",
                description="Wrap add return expression in parentheses.",
                verification_commands=("python -m pytest -q",),
            )
        },
    )
    service.repository.create_graph(graph)
    service.repository.update_project(service.get_project(proj.id))

    res = asyncio.run(service.execute_project(proj.id, version=1))
    task_after = service.repository.get_task("TASK-BR")
    ev_summary = [(e.event_type.value, e.payload) for e in events]
    assert res.status.value == "COMPLETED", f"reason={res.reason}, calls={fake_gemini.calls}, task_status={task_after.status}, meta={task_after.metadata}, events={ev_summary}"
    assert fake_gemini.calls == 2
    wt_file = service.read_worktree_file(proj.id, "TASK-BR", "app.py")
    assert "return (a + b)" in wt_file["content"]
    routed_events = [e for e in events if e.event_type == OrchestrationEventType.MODEL_ROUTED]
    completed_events = [e for e in events if e.event_type == OrchestrationEventType.MODEL_INVOCATION_COMPLETED]
    assert len(routed_events) >= 1 and routed_events[0].payload["provider"] == "gemini"
    assert len(completed_events) >= 1 and completed_events[0].payload["success"] is True
    econ = service.get_project_economics(proj.id)
    assert econ["total_tokens"] == 120  # 2 turns * (40 + 20)

