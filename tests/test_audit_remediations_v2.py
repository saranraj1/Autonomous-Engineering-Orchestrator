"""Regression test suite verifying all user-perspective and engineering audit remediations."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import typing
from pathlib import Path
from unittest.mock import MagicMock
import pytest
from click.testing import CliRunner

from src.cli.factory import _load_dotenv_safe, build_orchestrator_service
from src.cli.formatters import format_plan_generated
from src.cli.main import cli
from src.distributed.dispatcher import DistributedTaskDispatcher
from src.documentation.doctest_runner import DocTestSnippet, SandboxedDocTestRunner
from src.persistence.backend import SQLiteBackend
from src.persistence.repository import PersistenceRepository, _safe_json_loads
from src.persistence.postgres_migrations import POSTGRES_SCHEMA_DDL
from src.planner.antigravity_provider import AntigravityPlannerProvider
from src.planner.models import PlannerRequest
from src.project.models import Project
from src.runtime.custom_models import CustomModelRegistry
from src.runtime.interface import AgentRuntime
from src.runtime.local_action_runtime import LocalWorkspaceActionRuntime
from src.runtime.models import AgentExecutionResult, AuthenticationError, RuntimeConfig, RuntimeStatus
from src.runtime.provider_adapter import DahlInferenceProviderAdapter, ProviderRuntimeAdapter
from src.runtime.provider_models import ModelExecutionRequest, ModelExecutionResult
from src.runtime.resilient_runtime import LLMDrivenActionRuntime, ResilientAgentRuntime
from src.scheduler.single_task_loop import SingleTaskExecutionLoop
from src.tasks.graph import GraphStatus, TaskGraph
from src.tasks.models import Task, TaskStatus
from src.verification.engine import VerificationEngine
from src.verification.models import VerificationSpec
from src.checkpoints.manager import CheckpointManager


class TestModelResolutionAndMultiTurnLoop:
    @pytest.mark.asyncio
    async def test_llm_runtime_uses_adapter_model_not_default_literal(self, tmp_path):
        captured_requests: list[ModelExecutionRequest] = []

        class InspectingAdapter(DahlInferenceProviderAdapter):
            async def execute(self, request: ModelExecutionRequest) -> ModelExecutionResult:
                captured_requests.append(request)
                return ModelExecutionResult(
                    provider="dahl",
                    model=request.selected_model,
                    category=request.category,
                    text_output="```write_file: out.txt\nok\n```",
                    stdout="ok",
                    input_tokens=10,
                    output_tokens=5,
                    is_success=True,
                )

        adapter = InspectingAdapter(api_keys=["k1"], default_model="deepseek-ai/DeepSeek-V4")
        rt = LLMDrivenActionRuntime(provider_adapter=adapter, model_name=None)

        res = await rt.execute_task("Create out.txt", workspace_path=str(tmp_path))
        assert res.status == RuntimeStatus.COMPLETED
        assert len(captured_requests) == 1
        assert captured_requests[0].selected_model == "deepseek-ai/DeepSeek-V4"
        assert (tmp_path / "out.txt").read_text(encoding="utf-8") == "ok\n"

    @pytest.mark.asyncio
    async def test_llm_runtime_multi_turn_read_then_edit(self, tmp_path):
        (tmp_path / "app.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
        turn = 0

        class MultiTurnAdapter(ProviderRuntimeAdapter):
            @property
            def provider_name(self) -> str:
                return "mock-multi"

            async def check_health(self, model=None):
                return None

            async def execute(self, request: ModelExecutionRequest) -> ModelExecutionResult:
                nonlocal turn
                turn += 1
                if turn == 1:
                    assert "app.py" in request.prompt_text
                    return ModelExecutionResult(
                        provider="mock-multi",
                        model="m1",
                        category="coding",
                        text_output="```read_file: app.py\n```",
                        input_tokens=20,
                        output_tokens=10,
                        is_success=True,
                    )
                assert "def add(a, b):" in request.prompt_text
                return ModelExecutionResult(
                    provider="mock-multi",
                    model="m1",
                    category="coding",
                    text_output=(
                        "```edit_file: app.py\n"
                        "<<<<<<< SEARCH\n"
                        "def add(a, b):\n    return a + b\n"
                        "=======\n"
                        "def add(a, b):\n    return a + b\n\ndef sub(a, b):\n    return a - b\n"
                        ">>>>>>> REPLACE\n"
                        "```"
                    ),
                    input_tokens=30,
                    output_tokens=20,
                    is_success=True,
                )

        rt = LLMDrivenActionRuntime(provider_adapter=MultiTurnAdapter(), model_name="m1", max_turns=4)
        res = await rt.execute_task("Add sub function", workspace_path=str(tmp_path))
        assert res.status == RuntimeStatus.COMPLETED
        assert turn == 2
        assert res.prompt_tokens == 50
        assert res.candidates_tokens == 30
        assert "def sub(a, b):" in (tmp_path / "app.py").read_text(encoding="utf-8")

    @pytest.mark.asyncio
    async def test_local_runtime_read_file_denies_sensitive_and_escape(self, tmp_path):
        (tmp_path / ".env").write_text("SECRET=123", encoding="utf-8")
        rt = LocalWorkspaceActionRuntime()

        res_env = await rt.execute_task("```read_file: .env\n```", workspace_path=str(tmp_path))
        assert res_env.status == RuntimeStatus.FAILED
        assert res_env.policy_violations

        res_esc = await rt.execute_task("```read_file: ../../outside.txt\n```", workspace_path=str(tmp_path))
        assert res_esc.status == RuntimeStatus.FAILED
        assert res_esc.policy_violations


class TestFailClosedFalseSuccessPrevention:
    @pytest.mark.asyncio
    async def test_resilient_runtime_fails_when_llm_fails_and_prompt_has_no_actions(self, tmp_path):
        failing_sdk = MagicMock(spec=AgentRuntime)
        failing_sdk.execute_task = MagicMock(side_effect=AuthenticationError("HTTP 402 payment required"))

        resilient = ResilientAgentRuntime(
            runtimes=[failing_sdk, LocalWorkspaceActionRuntime()],
            tier_names=["antigravity-sdk", "local-action"],
        )
        res = await resilient.execute_task(
            prompt="Add subtract(a, b) function and test",
            workspace_path=str(tmp_path),
        )
        assert res.status == RuntimeStatus.FAILED
        assert not res.is_success
        assert "antigravity-sdk" in (res.error_message or "")

    @pytest.mark.asyncio
    async def test_single_task_loop_rejects_failed_runtime_even_when_existing_tests_pass(self, tmp_path):
        (tmp_path / "test_existing.py").write_text("def test_ok(): assert True\n", encoding="utf-8")
        db_path = str(tmp_path / "loop.db")
        backend = SQLiteBackend(db_path)
        repo = PersistenceRepository(backend)

        proj = Project(id="P-FAIL", name="FailClosed", root_path=str(tmp_path), specification="Spec")
        repo.create_project(proj)
        task = Task(id="T-1", project_id="P-FAIL", graph_version=1, title="Implement feature", status=TaskStatus.PENDING)
        repo.create_task(task)

        failing_rt = MagicMock(spec=AgentRuntime)
        failing_rt.execute_task = MagicMock(
            return_value=asyncio.Future()
        )
        failing_rt.execute_task.return_value.set_result(
            AgentExecutionResult(status=RuntimeStatus.FAILED, error_message="All LLM tiers failed")
        )

        loop = SingleTaskExecutionLoop(
            repository=repo,
            runtime=failing_rt,
            verification_engine=VerificationEngine(),
            checkpoint_manager=CheckpointManager(repo),
        )
        spec = VerificationSpec(name="pytest", commands=("python -m pytest test_existing.py",), working_directory=str(tmp_path))
        result_task = await loop.execute_task(task_id="T-1", verification_spec=spec, workspace_path=str(tmp_path), use_worktree=False)
        assert result_task.status == TaskStatus.FAILED
        assert "All LLM tiers failed" in (result_task.metadata or {}).get("runtime_error", "")
        backend.close()


class TestPlannerExecutionResultCompatibility:
    @pytest.mark.asyncio
    async def test_planner_consumes_standard_agent_execution_result(self):
        plan_json = json.dumps({
            "summary": "Live plan",
            "tasks": [
                {
                    "id": "TASK-001",
                    "title": "Build module",
                    "description": "Implement feature cleanly",
                    "objective": "Working feature",
                    "priority": "HIGH",
                    "acceptance_criteria": ["Passes unit tests"],
                    "verification_commands": ["pytest"],
                }
            ],
            "dependencies": [],
        })

        class LiveAgentRuntime(AgentRuntime):
            async def initialize(self, config: RuntimeConfig) -> None:
                pass

            async def execute_task(self, prompt: str, workspace_path: str, timeout_seconds=None, event_callback=None):
                return AgentExecutionResult(
                    status=RuntimeStatus.COMPLETED,
                    text_output=plan_json,
                    prompt_tokens=42,
                    candidates_tokens=88,
                    total_tokens=130,
                )

            async def cancel(self) -> None:
                pass

            async def close(self) -> None:
                pass

        provider = AntigravityPlannerProvider(runtime=LiveAgentRuntime())
        resp = await provider.generate_plan_raw(PlannerRequest(project_id="P-1", specification="Build module"))
        assert resp.metadata["source"] == "live_model"
        assert resp.prompt_tokens == 42
        assert resp.completion_tokens == 88
        assert resp.total_tokens == 130

    def test_format_plan_generated_surfaces_fallback_reason(self):
        graph = TaskGraph(
            id="g-1",
            project_id="P-1",
            version=1,
            metadata={
                "planner_source": "deterministic_fallback",
                "planner_model": "gemini-2.5-pro",
                "fallback_reason": "HTTP 404 model not found",
            },
        )
        rendered = format_plan_generated(graph)
        assert "Fallback Note: [WARN] HTTP 404 model not found" in rendered


class TestOnboardingEnvModelsAndCLI:
    def test_dotenv_loading_respects_existing_env(self, tmp_path, monkeypatch):
        env_file = tmp_path / ".env"
        env_file.write_text("AEO_TEST_VAR=from_dotenv\nAEO_EXISTING_VAR=from_dotenv\n", encoding="utf-8")
        monkeypatch.setenv("AEO_EXISTING_VAR", "from_shell")
        monkeypatch.delenv("AEO_TEST_VAR", raising=False)

        _load_dotenv_safe(str(env_file))
        assert os.environ["AEO_TEST_VAR"] == "from_dotenv"
        assert os.environ["AEO_EXISTING_VAR"] == "from_shell"

    def test_custom_model_registry_supports_endpoints_schema(self, tmp_path, monkeypatch):
        cfg_file = tmp_path / "models.json"
        cfg_file.write_text(json.dumps({
            "endpoints": {
                "vllm_local": {
                    "provider_name": "openai_compatible",
                    "base_url": "http://127.0.0.1:8000/v1",
                    "api_keys": ["EMPTY"],
                    "default_model": "deepseek-coder",
                }
            }
        }), encoding="utf-8")
        monkeypatch.setenv("AEO_MODELS_CONFIG", str(cfg_file))

        reg = CustomModelRegistry()
        reg.load_from_environment()
        ep = reg.get_endpoint("vllm_local")
        assert ep is not None
        assert ep.model_id == "deepseek-coder"
        assert ep.base_url == "http://127.0.0.1:8000/v1"

    def test_cli_new_commands_and_deduped_groups(self, tmp_path):
        md_file = tmp_path / "README.md"
        md_file.write_text("# Doc\n```python\nprint(1 + 2)\n# Output: 3\n```\n", encoding="utf-8")

        runner = CliRunner()
        res_doc = runner.invoke(cli, ["doc", "doctest", str(md_file)], obj={})
        assert res_doc.exit_code == 0, res_doc.output
        assert "1/1 snippets passed" in res_doc.output

        db_path = str(tmp_path / "dyn.db")
        res_dyn = runner.invoke(cli, ["--db-path", db_path, "routing", "dynamic-test", "--title", "Add auth middleware"], obj={})
        assert res_dyn.exit_code == 0, res_dyn.output
        assert "Dynamic Route:" in res_dyn.output


class TestDoctestSecurityAndPostgresParity:
    def test_doctest_sanitizes_secrets_and_supports_interactive_doctests(self, tmp_path, monkeypatch):
        monkeypatch.setenv("GEMINI_API_KEY", "AIzaSySuperSecretKeyDoNotLeak12345")
        runner = SandboxedDocTestRunner(workspace_root=tmp_path)

        secret_snip = DocTestSnippet(
            file_path="doc.md",
            line_number=1,
            code="import os\nprint('KEY=' + os.environ.get('GEMINI_API_KEY', 'MISSING'))",
            expected_output="KEY=MISSING",
        )
        res_sec = runner.execute_snippet(secret_snip)
        assert res_sec.passed is True, res_sec.error
        assert "AIzaSySuperSecretKeyDoNotLeak12345" not in res_sec.output

        interactive_snip = DocTestSnippet(
            file_path="doc.md",
            line_number=10,
            code=">>> 2 + 2\n4",
            is_interactive_doctest=True,
        )
        res_dt = runner.execute_snippet(interactive_snip)
        assert res_dt.passed is True, res_dt.error

    def test_postgres_schema_parity_and_dual_sql(self):
        import re
        from src.persistence.migrations import apply_migrations
        import sqlite3

        conn = sqlite3.connect(":memory:")
        apply_migrations(conn)
        sqlite_tables = {
            r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()
        }
        conn.close()

        pg_tables = set(re.findall(r"CREATE TABLE IF NOT EXISTS\s+(\w+)", POSTGRES_SCHEMA_DDL))
        assert sqlite_tables.issubset(pg_tables), f"Missing tables in Postgres DDL: {sqlite_tables - pg_tables}"

        repo_src = Path("src/persistence/repository.py").read_text(encoding="utf-8")
        assert "INSERT OR REPLACE" not in repo_src
        assert _safe_json_loads({"already": "parsed"}) == {"already": "parsed"}
        assert _safe_json_loads('{"a": 1}') == {"a": 1}
        assert _safe_json_loads(None, {}) == {}

    def test_distributed_dispatcher_type_hints_resolve(self):
        hints = typing.get_type_hints(DistributedTaskDispatcher.dispatch_task)
        assert "return" in hints
