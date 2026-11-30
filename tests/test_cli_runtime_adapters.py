"""Unit & integration tests for native `agy-cli` and `gemini-cli` runtime backends."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from src.cli.factory import build_orchestrator_service
from src.economics.models import MetricOrigin
from src.routing.models import TaskCategory
from src.runtime.adapter import (
    AgyCLIAdapter,
    GeminiCLIAdapter,
    _parse_cli_json_payload,
    _resolve_cli_binary,
    _wrap_command_for_platform,
)
from src.runtime.events import AgentFailed, UsageUpdated
from src.runtime.models import RuntimeConfig, RuntimeStatus
from src.runtime.provider_adapter import AgyCLIProviderAdapter, GeminiCLIProviderAdapter
from src.runtime.provider_models import ModelExecutionRequest
from src.runtime.resilient_runtime import ResilientAgentRuntime
from src.ui_server.app import create_ui_app


def _write_fake_python_shim(directory: Path, stem: str, script_path: Path) -> Path:
    """Writes a runnable cross-platform fake CLI shim (.cmd on Windows, sh on POSIX)."""
    if os.name == "nt":
        shim = directory / f"{stem}.cmd"
        shim.write_text(f'@echo off\r\n"{sys.executable}" "{script_path}" %*\r\n', encoding="utf-8")
        return shim
    shim = directory / stem
    shim.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script_path}" "$@"\n', encoding="utf-8")
    os.chmod(shim, 0o755)
    return shim


def test_windows_cli_resolution_prefers_cmd_exe_over_ps1_and_extensionless(monkeypatch, tmp_path):
    bin_dir = tmp_path / "fakebin"
    bin_dir.mkdir()
    # Extensionless shim + .ps1 + .cmd
    (bin_dir / "gemini").write_text("#!/bin/sh\necho bad\n", encoding="utf-8")
    (bin_dir / "gemini.ps1").write_text("Write-Output bad\n", encoding="utf-8")
    gem_cmd = bin_dir / "gemini.cmd"
    gem_cmd.write_text("@echo off\r\necho ok\r\n", encoding="utf-8")

    agy_ps1 = bin_dir / "agy.ps1"
    agy_ps1.write_text("Write-Output bad\n", encoding="utf-8")
    agy_exe = bin_dir / "agy.exe"
    agy_exe.write_text("binary-placeholder", encoding="utf-8")

    monkeypatch.setenv("PATH", str(bin_dir))
    monkeypatch.delenv("GEMINI_CLI_PATH", raising=False)
    monkeypatch.delenv("ANTIGRAVITY_CLI_PATH", raising=False)

    if os.name == "nt":
        resolved_gem = _resolve_cli_binary(("gemini.cmd", "gemini.exe", "gemini"))
        resolved_agy = _resolve_cli_binary(("agy.exe", "agy"))
        assert resolved_gem == str(gem_cmd.resolve())
        assert resolved_agy == str(agy_exe.resolve())
        wrapped = _wrap_command_for_platform(resolved_gem, ["-p", ""])
        assert wrapped[1:4] == ["/d", "/c", resolved_gem]
    else:
        assert _resolve_cli_binary(("gemini",)) is not None


@pytest.mark.asyncio
async def test_agy_and_gemini_cli_stdin_large_prompt_json_tokens_and_redaction(monkeypatch, tmp_path):
    ws = tmp_path / "workspace"
    ws.mkdir()
    bin_dir = tmp_path / "shims"
    bin_dir.mkdir()

    # Fake agy CLI script validating args + reading NDJSON stdin + emitting stream-json telemetry
    agy_py = tmp_path / "fake_agy.py"
    agy_py.write_text(
        """
import json, os, sys
args = sys.argv[1:]
if args == ["--version"]:
    print("1.5.18-fake")
    sys.exit(0)
assert "--input-format" in args and "stream-json" in args, args
assert "--output-format" in args and "stream-json" in args, args
assert "--add-dir" in args, args
raw_in = sys.stdin.readline().strip()
msg = json.loads(raw_in)
assert msg["event"] == "user"
content = msg["message"]["content"]
print(json.dumps({"event": "init", "conversation_id": "conv-agy-77", "init": {"cwd": os.getcwd()}}))
print(json.dumps({
    "event": "result",
    "result": {
        "conversation_id": "conv-agy-77",
        "status": "OK",
        "response": f"LEN={len(content)} LEAK=AIzaSySecretFakeKey1234567890",
        "usage": {"input_tokens": 111, "output_tokens": 22, "total_tokens": 133},
        "finished_reason": "stop",
    },
}))
""".strip(),
        encoding="utf-8",
    )

    # Fake gemini CLI script validating -p "" -o json --skip-trust --include-directories --approval-mode + stdin
    gem_py = tmp_path / "fake_gemini.py"
    gem_py.write_text(
        """
import json, os, sys
args = sys.argv[1:]
if args == ["--version"]:
    print("0.55.1-fake")
    sys.exit(0)
assert "-p" in args and "-o" in args and "json" in args, args
assert "--skip-trust" in args and "--include-directories" in args, args
assert "--approval-mode" in args and "yolo" in args, args
prompt = sys.stdin.read()
out = {
    "session_id": "gem-sess-99",
    "response": f"GEM_LEN={len(prompt)}",
    "stats": {"models": {"gemini-2.5-pro": {"tokens": {"prompt": 0, "candidates": 0, "total": 0}}}},
}
print(json.dumps(out))
""".strip(),
        encoding="utf-8",
    )

    agy_shim = _write_fake_python_shim(bin_dir, "fake_agy", agy_py)
    gem_shim = _write_fake_python_shim(bin_dir, "fake_gemini", gem_py)

    long_prompt = ("multi-line 'quoted' \"$tricky\" & | prompt line\n") * 300  # >12 KB

    # 1. Verify AgyCLIAdapter & AgyCLIProviderAdapter (PROVIDER_REPORTED tokens + secret redaction)
    agy_rt = AgyCLIAdapter(cli_executable=str(agy_shim))
    h_agy = await agy_rt.check_health()
    assert h_agy.is_available is True
    assert "1.5.18-fake" in h_agy.reason

    agy_prov = AgyCLIProviderAdapter(runtime=agy_rt)
    agy_res = await agy_prov.execute(
        ModelExecutionRequest(
            project_id="p1",
            graph_version=1,
            run_id="r1",
            selected_provider="agy-cli",
            selected_model="agy-subscription",
            category=TaskCategory.CODE_GENERATION.value,
            risk_level="LOW_RISK",
            prompt_text=long_prompt,
            workspace_path=str(ws),
        )
    )
    assert agy_res.is_success is True
    assert f"LEN={len(long_prompt)}" in agy_res.text_output
    assert "AIzaSySecretFakeKey1234567890" not in agy_res.text_output
    assert agy_res.token_usage_origin == MetricOrigin.PROVIDER_REPORTED
    assert agy_res.input_tokens == 111
    assert agy_res.output_tokens == 22

    # 2. Verify GeminiCLIAdapter & GeminiCLIProviderAdapter (0 reported tokens -> MetricOrigin.ESTIMATED)
    gem_rt = GeminiCLIAdapter(cli_executable=str(gem_shim))
    h_gem = await gem_rt.check_health()
    assert h_gem.is_available is True
    assert "0.55.1-fake" in h_gem.reason

    gem_prov = GeminiCLIProviderAdapter(runtime=gem_rt)
    gem_res = await gem_prov.execute(
        ModelExecutionRequest(
            project_id="p1",
            graph_version=1,
            run_id="r1",
            selected_provider="gemini-cli",
            selected_model="gemini-cli-subscription",
            category=TaskCategory.CODE_GENERATION.value,
            risk_level="LOW_RISK",
            prompt_text=long_prompt,
            workspace_path=str(ws),
        )
    )
    assert gem_res.is_success is True
    assert f"GEM_LEN={len(long_prompt)}" in gem_res.text_output
    assert gem_res.token_usage_origin == MetricOrigin.ESTIMATED
    assert gem_res.input_tokens > 0


@pytest.mark.asyncio
async def test_cli_adapter_auth_error_timeout_cancellation_and_missing_binary(monkeypatch, tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()

    # 1. Fail-closed on missing executable
    monkeypatch.setenv("ANTIGRAVITY_CLI_PATH", str(tmp_path / "does_not_exist_agy.exe"))
    monkeypatch.setenv("GEMINI_CLI_PATH", str(tmp_path / "does_not_exist_gemini.cmd"))
    missing_agy = AgyCLIAdapter(cli_executable=str(tmp_path / "does_not_exist_agy.exe"))
    assert (await missing_agy.check_health()).is_available is False
    fail_res = await missing_agy.execute_task("hello", str(ws))
    assert fail_res.status == RuntimeStatus.FAILED
    assert "not found" in (fail_res.error_message or "").lower()

    # 2. Auth gating failure (e.g. IneligibleTierError) surfaced honestly
    events = []
    auth_fail_rt = GeminiCLIAdapter(
        default_config=RuntimeConfig(
            extra_options={
                "cli_path": sys.executable,
                "cli_args": ["-c", "import sys; sys.stderr.write('Error authenticating: IneligibleTierError'); sys.exit(1)"],
            }
        )
    )
    res_auth = await auth_fail_rt.execute_task("hi", str(ws), event_callback=events.append)
    assert res_auth.status == RuntimeStatus.FAILED
    assert any(isinstance(e, AgentFailed) and e.error_type == "AuthenticationError" for e in events)

    # 3. Timeout kills process cleanly
    sleep_rt = AgyCLIAdapter(
        default_config=RuntimeConfig(
            extra_options={
                "cli_path": sys.executable,
                "cli_args": ["-c", "import time; time.sleep(15)"],
            }
        )
    )
    res_to = await sleep_rt.execute_task("hi", str(ws), timeout_seconds=0.4)
    assert res_to.status == RuntimeStatus.TIMEOUT

    # 4. Explicit cancellation cleanup kills active process cleanly
    cancel_rt = AgyCLIAdapter(
        default_config=RuntimeConfig(
            extra_options={
                "cli_path": sys.executable,
                "cli_args": ["-c", "import time; time.sleep(15)"],
            }
        )
    )
    cancel_task = asyncio.create_task(cancel_rt.execute_task("hi", str(ws), timeout_seconds=15.0))
    await asyncio.sleep(0.25)
    await cancel_rt.cancel()
    res_cancel = await cancel_task
    assert res_cancel.status in (RuntimeStatus.CANCELLED, RuntimeStatus.FAILED)


def test_parse_cli_json_payload_variants():
    # Single-object agy json with usage
    single = json.dumps({
        "conversation_id": "c-1",
        "status": "SUCCESS",
        "response": "PONG",
        "usage": {"input_tokens": 12, "output_tokens": 3, "total_tokens": 15},
    })
    parsed = _parse_cli_json_payload(single)
    assert parsed is not None
    assert parsed["text"] == "PONG"
    assert parsed["total_tokens"] == 15

    # Mixed warning + gemini JSON
    gem_mix = 'Warning: something\n{"response":"OK_GEM","stats":{"tokens":{"input":40,"output":10,"total":50}}}'
    p_gem = _parse_cli_json_payload(gem_mix)
    assert p_gem is not None
    assert p_gem["text"] == "OK_GEM"
    assert p_gem["prompt_tokens"] == 40
    assert p_gem["candidates_tokens"] == 10


def test_factory_runtime_selection_and_health_exposure(monkeypatch, tmp_path):
    db_file = str(tmp_path / "cli_factory.db")
    monkeypatch.setenv("AEO_RUNTIME", "agy-cli")
    svc_agy, _ = build_orchestrator_service(db_path=db_file)
    assert isinstance(svc_agy.scheduler.single_task_loop.runtime, AgyCLIAdapter)

    monkeypatch.setenv("AEO_RUNTIME", "gemini-cli")
    svc_gem, _ = build_orchestrator_service(db_path=db_file)
    assert isinstance(svc_gem.scheduler.single_task_loop.runtime, GeminiCLIAdapter)

    # In auto mode, includes SDK + CLI fallbacks (when detected) + local-action
    monkeypatch.setenv("AEO_RUNTIME", "auto")
    svc_auto, _ = build_orchestrator_service(db_path=db_file)
    rt = svc_auto.scheduler.single_task_loop.runtime
    assert isinstance(rt, ResilientAgentRuntime)
    assert "antigravity-sdk" in rt.tier_names
    assert "local-action" in rt.tier_names
    if AgyCLIAdapter().resolve_cli_path():
        assert "agy-cli" in rt.tier_names
    if GeminiCLIAdapter().resolve_cli_path():
        assert "gemini-cli" in rt.tier_names

    # Health, models, and .env schema expose CLI runtimes
    app = create_ui_app(db_path=db_file, env_path=str(tmp_path / ".env"))
    with TestClient(app) as client:
        h = client.get("/api/health").json()
        check_ids = {c["id"] for c in h["preflight_checks"]}
        assert {"agy_cli", "gemini_cli"}.issubset(check_ids)
        assert "agy_cli" in h["cli_runtimes"] and "gemini_cli" in h["cli_runtimes"]

        m = client.get("/api/models").json()
        assert {c["name"] for c in m["cli_runtimes"]} == {"agy-cli", "gemini-cli"}

        env_keys = {e["key"] for e in client.get("/api/settings/env").json()["entries"]}
        assert {"ANTIGRAVITY_CLI_PATH", "AGY_MODEL", "GEMINI_CLI_PATH", "GEMINI_CLI_MODEL"}.issubset(env_keys)


@pytest.mark.asyncio
async def test_resilient_runtime_cooldown_and_agentic_cli_no_bridge(tmp_path):
    """Verifies ResilientAgentRuntime cools down hung/dead tiers and SingleTaskExecutionLoop runs agentic CLIs directly."""
    from src.runtime.interface import AgentRuntime
    from src.runtime.models import AgentExecutionResult, RuntimeStatus
    from src.runtime.local_action_runtime import LocalWorkspaceActionRuntime

    class _CountingTimeoutRuntime(AgentRuntime):
        def __init__(self) -> None:
            self.calls = 0

        async def initialize(self, config: RuntimeConfig) -> None:
            pass

        async def execute_task(self, prompt: str, workspace_path: str, timeout_seconds=None, event_callback=None):
            self.calls += 1
            return AgentExecutionResult(
                status=RuntimeStatus.TIMEOUT,
                error_message="Task timed out after 5 seconds",
            )

        async def cancel(self) -> None:
            pass

        async def close(self) -> None:
            pass

    timeout_tier = _CountingTimeoutRuntime()
    local_tier = LocalWorkspaceActionRuntime()
    resilient = ResilientAgentRuntime(
        runtimes=[timeout_tier, local_tier],
        tier_names=["agy-cli", "local-action"],
        cooldown_seconds=60.0,
    )

    action_prompt = '```write_file: ok.txt\nhello\n```'
    r1 = await resilient.execute_task(action_prompt, str(tmp_path))
    assert r1.is_success
    r2 = await resilient.execute_task(action_prompt, str(tmp_path))
    assert r2.is_success
    # Hung tier was tripped into cooldown after r1, so r2 bypassed it cleanly
    assert timeout_tier.calls == 1
    assert (tmp_path / "ok.txt").read_text(encoding="utf-8").strip() == "hello"

    # SingleTaskExecutionLoop executes agentic CLIs directly (no 5-turn LLMDrivenActionRuntime bridge)
    from src.persistence.database import DatabaseManager
    from src.persistence.repository import PersistenceRepository
    from src.routing.models import RoutingDecision
    from src.runtime.provider_adapter import AgyCLIProviderAdapter, ProviderRuntimeRegistry
    from src.runtime.provider_models import ModelExecutionResult
    from src.runtime.executor import VerifiedModelExecutor
    from src.economics.budget_guard import BudgetGuard
    from src.economics.meter import UsageMeter
    from src.economics.pricing import PricingRegistry
    from src.economics.models import MetricOrigin
    from src.scheduler.single_task_loop import SingleTaskExecutionLoop
    from src.verification.engine import VerificationEngine
    from src.verification.models import VerificationSpec
    from src.checkpoints.manager import CheckpointManager
    from src.project.models import Project
    from src.tasks.models import Task
    from src.tasks.graph import TaskGraph, GraphStatus
    from unittest.mock import MagicMock

    db = DatabaseManager(str(tmp_path / "loop_cli.db"))
    repo = PersistenceRepository(db)
    proj = Project(id="P-CLI-NB", name="p", root_path=str(tmp_path), specification="spec")
    repo.create_project(proj)
    t = Task(id="T-CLI-NB", project_id="P-CLI-NB", graph_version=1, title="t", description="d", verification_commands=("python -c 'assert True'",))
    repo.create_graph(TaskGraph(project_id="P-CLI-NB", version=1, status=GraphStatus.APPROVED, tasks={"T-CLI-NB": t}))

    reg = ProviderRuntimeRegistry()
    agy_prov = AgyCLIProviderAdapter()
    calls = 0

    async def _fake_exec(req):
        nonlocal calls
        calls += 1
        return ModelExecutionResult(
            provider="agy-cli",
            model="agy-subscription",
            category=req.category,
            text_output="Applied change directly in workspace",
            input_tokens=10,
            output_tokens=5,
            token_usage_origin=MetricOrigin.ESTIMATED,
            latency_ms=5.0,
            is_success=True,
        )

    agy_prov.execute = _fake_exec  # type: ignore[method-assign]
    reg.register_adapter(agy_prov)
    router = MagicMock()
    router.route_task.return_value = RoutingDecision(
        category="CODE_GENERATION",
        risk_level="HIGH_RISK",
        selected_provider="agy-cli",
        selected_model="agy-subscription",
        decision_reason="CLI selected",
        policy_version="1.0.0",
    )
    meter = UsageMeter(PricingRegistry())
    executor = VerifiedModelExecutor(budget_guard=BudgetGuard(repo, meter), provider_registry=reg, usage_meter=meter)
    loop = SingleTaskExecutionLoop(
        repository=repo,
        runtime=AgyCLIAdapter(),
        verification_engine=VerificationEngine(),
        checkpoint_manager=CheckpointManager(repo),
        model_router=router,
        model_executor=executor,
    )
    await loop.execute_task(
        task_id="T-CLI-NB",
        verification_spec=VerificationSpec(name="v", commands=("python -c \"print('ok')\"",)),
        workspace_path=str(tmp_path),
    )
    assert calls == 1
    db.close()

    # Candidate pool respects explicit AEO_RUNTIME=local mode
    from src.routing.dynamic_router import DynamicModelRouter
    old_rt = os.environ.get("AEO_RUNTIME")
    try:
        os.environ["AEO_RUNTIME"] = "local"
        svc_local, _ = build_orchestrator_service(db_path=str(tmp_path / "local_rt.db"))
        assert isinstance(svc_local.model_router, DynamicModelRouter)
        provs = {p for p, _ in (svc_local.model_router.default_candidate_pool or [])}
        assert provs == {"antigravity"}
    finally:
        if old_rt is None:
            os.environ.pop("AEO_RUNTIME", None)
        else:
            os.environ["AEO_RUNTIME"] = old_rt
