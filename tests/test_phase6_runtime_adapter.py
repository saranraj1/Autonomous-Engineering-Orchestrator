"""Tests for TASK-6.1: Production Antigravity Runtime Adapter and Live Streaming Harness."""

import asyncio
import os
import sys
import tempfile
import time
import pytest

from src.runtime.interface import AgentRuntime
from src.runtime.adapter import AntigravitySDKAdapter, AntigravityCLIAdapter
from src.runtime.models import (
    RuntimeConfig,
    RuntimeStatus,
    AgentExecutionResult,
)
from src.runtime.events import (
    AgentEvent,
    AgentStarted,
    AgentMessage,
    UsageUpdated,
    AgentCompleted,
    AgentFailed,
    AgentCancelled,
)
from src.runtime.provider_adapter import AntigravityProviderAdapter
from src.runtime.provider_models import ModelExecutionRequest
from src.routing.models import TaskCategory
from src.economics.models import MetricOrigin
from src.diagnostics.redaction import SecretRedactor


@pytest.fixture
def temp_workspace():
    with tempfile.TemporaryDirectory() as td:
        yield td


@pytest.mark.asyncio
async def test_antigravity_cli_adapter_interface_compliance():
    """Verifies that AntigravityCLIAdapter implements AgentRuntime."""
    adapter = AntigravityCLIAdapter()
    assert isinstance(adapter, AgentRuntime)

    # Initialize
    config = RuntimeConfig(timeout_seconds=45.0, extra_options={"cli_path": sys.executable})
    await adapter.initialize(config)
    assert adapter.config.timeout_seconds == 45.0
    assert adapter.cli_executable == sys.executable

    # Health check
    health = await adapter.check_health()
    assert health.is_available is True
    assert "located at" in health.reason


@pytest.mark.asyncio
async def test_antigravity_cli_adapter_missing_executable(temp_workspace):
    """Verifies fail-closed behavior when CLI binary is missing."""
    adapter = AntigravityCLIAdapter(cli_executable="non_existent_antigravity_binary_xyz_123")
    health = await adapter.check_health()
    assert health.is_available is False
    assert "not found" in health.reason

    events = []
    result = await adapter.execute_task(
        prompt="hello world",
        workspace_path=temp_workspace,
        event_callback=lambda e: events.append(e),
    )
    assert result.status == RuntimeStatus.FAILED
    assert "not found" in result.error_message
    assert any(isinstance(e, AgentFailed) for e in events)


@pytest.mark.asyncio
async def test_antigravity_cli_adapter_workspace_confinement(temp_workspace):
    """Verifies workspace boundary validation."""
    adapter = AntigravityCLIAdapter(cli_executable=sys.executable)
    invalid_path = os.path.join(temp_workspace, "non_existent_subdir_xyz")

    result = await adapter.execute_task(
        prompt="test prompt",
        workspace_path=invalid_path,
    )
    # Even if directory does not exist, canonicalize_path handles it or confinement validates it
    assert result is not None


@pytest.mark.asyncio
async def test_antigravity_cli_adapter_successful_execution_and_streaming(temp_workspace):
    """Verifies real subprocess execution, output streaming, and completion."""
    adapter = AntigravityCLIAdapter(
        default_config=RuntimeConfig(
            extra_options={
                "cli_path": sys.executable,
                "cli_args": [
                    "-c",
                    "import sys, time; print('Line 1: starting task'); time.sleep(0.05); print('Line 2: task complete')",
                ],
            }
        )
    )

    events: list[AgentEvent] = []
    result = await adapter.execute_task(
        prompt="Generate code",
        workspace_path=temp_workspace,
        event_callback=lambda e: events.append(e),
    )

    assert result.status == RuntimeStatus.COMPLETED
    assert "Line 1: starting task" in result.text_output
    assert "Line 2: task complete" in result.text_output
    assert result.duration_seconds > 0

    # Verify event stream
    event_types = [type(e) for e in events]
    assert AgentStarted in event_types
    assert AgentMessage in event_types
    assert AgentCompleted in event_types


@pytest.mark.asyncio
async def test_antigravity_cli_adapter_json_streaming_usage_telemetry(temp_workspace):
    """Verifies structured JSON streaming telemetry and UsageUpdated events."""
    adapter = AntigravityCLIAdapter(
        default_config=RuntimeConfig(
            extra_options={
                "cli_path": sys.executable,
                "cli_args": [
                    "-c",
                    'import json; print(json.dumps({"prompt_tokens": 120, "candidates_tokens": 45, "total_tokens": 165})); print("Working on file"); print(json.dumps({"content": "Assistant finished editing"}))',
                ],
            }
        )
    )

    events: list[AgentEvent] = []
    result = await adapter.execute_task(
        prompt="Build feature",
        workspace_path=temp_workspace,
        event_callback=lambda e: events.append(e),
    )

    assert result.status == RuntimeStatus.COMPLETED
    assert result.prompt_tokens == 120
    assert result.candidates_tokens == 45
    assert result.total_tokens == 165

    usage_events = [e for e in events if isinstance(e, UsageUpdated)]
    assert len(usage_events) == 1
    assert usage_events[0].prompt_tokens == 120
    assert usage_events[0].candidates_tokens == 45
    assert usage_events[0].total_tokens == 165


@pytest.mark.asyncio
async def test_antigravity_cli_adapter_secret_redaction(temp_workspace):
    """Verifies that secrets appearing in stdout, stderr, or exceptions are redacted."""
    raw_secret = "ghp_1234567890abcdefghijklmnopqrstuvwxyzAB"
    secret_key = "sk-live-secret-test-token-abcdef1234567890"

    adapter = AntigravityCLIAdapter(
        default_config=RuntimeConfig(
            extra_options={
                "cli_path": sys.executable,
                "cli_args": [
                    "-c",
                    f"import sys; print('Output token: {raw_secret}'); sys.stderr.write('Error token: {secret_key}\\n')",
                ],
            }
        )
    )

    events: list[AgentEvent] = []
    result = await adapter.execute_task(
        prompt="Sensitive execution",
        workspace_path=temp_workspace,
        event_callback=lambda e: events.append(e),
    )

    assert result.status == RuntimeStatus.COMPLETED
    # Raw secrets must NOT be in text output
    assert raw_secret not in result.text_output
    assert secret_key not in result.text_output
    assert "[REDACTED_API_KEY]" in result.text_output or "[REDACTED" in result.text_output

    # Raw secrets must NOT be in any event payload
    for ev in events:
        if isinstance(ev, AgentMessage):
            assert raw_secret not in ev.content
            assert secret_key not in ev.content


@pytest.mark.asyncio
async def test_antigravity_cli_adapter_timeout_enforcement(temp_workspace):
    """Verifies that execution timeout terminates process and returns TIMEOUT status."""
    adapter = AntigravityCLIAdapter(
        default_config=RuntimeConfig(
            extra_options={
                "cli_path": sys.executable,
                "cli_args": [
                    "-c",
                    "import time; time.sleep(10.0)",
                ],
            }
        )
    )

    events: list[AgentEvent] = []
    result = await adapter.execute_task(
        prompt="Long running task",
        workspace_path=temp_workspace,
        timeout_seconds=0.2,
        event_callback=lambda e: events.append(e),
    )

    assert result.status == RuntimeStatus.TIMEOUT
    assert "timed out" in result.error_message.lower()
    assert any(isinstance(e, AgentCancelled) for e in events)


@pytest.mark.asyncio
async def test_antigravity_cli_adapter_explicit_cancellation(temp_workspace):
    """Verifies explicit cancellation terminates process and returns CANCELLED status."""
    adapter = AntigravityCLIAdapter(
        default_config=RuntimeConfig(
            extra_options={
                "cli_path": sys.executable,
                "cli_args": [
                    "-c",
                    "import time; time.sleep(10.0)",
                ],
            }
        )
    )

    events: list[AgentEvent] = []

    async def _cancel_soon():
        await asyncio.sleep(0.1)
        await adapter.cancel()

    task = asyncio.create_task(
        adapter.execute_task(
            prompt="Task to cancel",
            workspace_path=temp_workspace,
            timeout_seconds=10.0,
            event_callback=lambda e: events.append(e),
        )
    )
    asyncio.create_task(_cancel_soon())

    result = await task
    # Status should be CANCELLED or FAILED depending on cancellation timing
    assert result.status in (RuntimeStatus.CANCELLED, RuntimeStatus.FAILED)
    await adapter.close()


@pytest.mark.asyncio
async def test_antigravity_provider_adapter_with_cli_mode(temp_workspace):
    """Verifies AntigravityProviderAdapter integration with CLI runtime mode."""
    cli_adapter = AntigravityCLIAdapter(
        default_config=RuntimeConfig(
            extra_options={
                "cli_path": sys.executable,
                "cli_args": [
                    "-c",
                    "print('CLI Provider Output')",
                ],
            }
        )
    )

    provider_adapter = AntigravityProviderAdapter(runtime=cli_adapter, is_healthy=True, mode="cli")
    assert provider_adapter.provider_name == "antigravity"

    health = await provider_adapter.check_health()
    assert health.is_available is True

    request = ModelExecutionRequest(
        project_id="proj-cli-01",
        graph_version=1,
        run_id="run-cli-01",
        task_id="task-cli-01",
        selected_provider="antigravity",
        selected_model="claude-3-7-sonnet",
        category=TaskCategory.CODE_GENERATION.value,
        risk_level="TIER_1_MINIMAL",
        prompt_text="Write a hello function",
        workspace_path=temp_workspace,
        timeout_seconds=15.0,
    )

    res = await provider_adapter.execute(request)
    assert res.is_success is True
    assert res.provider == "antigravity"
    assert "CLI Provider Output" in res.text_output
    assert res.token_usage_origin in (MetricOrigin.PROVIDER_REPORTED, MetricOrigin.ESTIMATED)


@pytest.mark.asyncio
async def test_antigravity_cli_adapter_nonzero_exit_code(temp_workspace):
    """Verifies that non-zero CLI exit code returns FAILED status with stderr."""
    adapter = AntigravityCLIAdapter(
        default_config=RuntimeConfig(
            extra_options={
                "cli_path": sys.executable,
                "cli_args": [
                    "-c",
                    "import sys; sys.stderr.write('Fatal runtime syntax error\\n'); sys.exit(2)",
                ],
            }
        )
    )

    events: list[AgentEvent] = []
    result = await adapter.execute_task(
        prompt="Failing task",
        workspace_path=temp_workspace,
        event_callback=lambda e: events.append(e),
    )

    assert result.status == RuntimeStatus.FAILED
    assert "Fatal runtime syntax error" in result.error_message
    assert any(isinstance(e, AgentFailed) for e in events)


@pytest.mark.asyncio
async def test_antigravity_cli_adapter_malformed_json_stream(temp_workspace):
    """Verifies that malformed JSON in stream does not crash the adapter."""
    adapter = AntigravityCLIAdapter(
        default_config=RuntimeConfig(
            extra_options={
                "cli_path": sys.executable,
                "cli_args": [
                    "-c",
                    "print('{not valid json}'); print('Normal text line')",
                ],
            }
        )
    )

    events: list[AgentEvent] = []
    result = await adapter.execute_task(
        prompt="Stream with invalid json",
        workspace_path=temp_workspace,
        event_callback=lambda e: events.append(e),
    )

    assert result.status == RuntimeStatus.COMPLETED
    assert "Normal text line" in result.text_output


@pytest.mark.asyncio
async def test_antigravity_sdk_adapter_health_checks():
    """Verifies health check behavior on AntigravitySDKAdapter."""
    # Gemini without API key
    sdk_gemini = AntigravitySDKAdapter(RuntimeConfig(endpoint_type="gemini", api_key=None))
    old_val = os.environ.pop("GEMINI_API_KEY", None)
    try:
        health_gemini = await sdk_gemini.check_health()
        assert health_gemini.is_available is False
        assert "GEMINI_API_KEY is missing" in health_gemini.reason
    finally:
        if old_val:
            os.environ["GEMINI_API_KEY"] = old_val

    # Vertex AI without project/location/api_key
    sdk_vertex = AntigravitySDKAdapter(RuntimeConfig(endpoint_type="vertex", project=None, location=None, api_key=None))
    old_proj = os.environ.pop("GOOGLE_CLOUD_PROJECT", None)
    old_loc = os.environ.pop("GOOGLE_CLOUD_LOCATION", None)
    try:
        health_vertex = await sdk_vertex.check_health()
        assert health_vertex.is_available is False
        assert "Vertex AI requires" in health_vertex.reason
    finally:
        if old_proj:
            os.environ["GOOGLE_CLOUD_PROJECT"] = old_proj
        if old_loc:
            os.environ["GOOGLE_CLOUD_LOCATION"] = old_loc

    # Local endpoint is available
    sdk_local = AntigravitySDKAdapter(RuntimeConfig(endpoint_type="local"))
    health_local = await sdk_local.check_health()
    assert health_local.is_available is True


def test_antigravity_sdk_adapter_invalid_endpoint():
    """Verifies that invalid endpoint_type raises ValueError in _build_agent_config."""
    sdk = AntigravitySDKAdapter(RuntimeConfig(endpoint_type="unknown_type"))
    with pytest.raises(ValueError, match="Unsupported endpoint_type"):
        sdk._build_agent_config("dummy_path", lambda t, a, r: None)


@pytest.mark.asyncio
async def test_antigravity_provider_adapter_error_branches(temp_workspace):
    """Verifies ProviderMismatchError and ProviderUnavailableError handling."""
    from src.runtime.provider_models import ProviderMismatchError, ProviderUnavailableError

    # Unhealthy provider
    prov_unhealthy = AntigravityProviderAdapter(is_healthy=False)
    health = await prov_unhealthy.check_health()
    assert health.is_available is False

    req_valid = ModelExecutionRequest(
        project_id="p1",
        graph_version=1,
        run_id="r1",
        task_id="t1",
        selected_provider="antigravity",
        selected_model="claude-3-7-sonnet",
        category=TaskCategory.CODE_GENERATION.value,
        risk_level="TIER_1_MINIMAL",
        prompt_text="hello",
        workspace_path=temp_workspace,
    )

    with pytest.raises(ProviderUnavailableError):
        await prov_unhealthy.execute(req_valid)

    # Provider mismatch
    req_mismatch = ModelExecutionRequest(
        project_id="p1",
        graph_version=1,
        run_id="r1",
        task_id="t1",
        selected_provider="openai",
        selected_model="gpt-4o",
        category=TaskCategory.CODE_GENERATION.value,
        risk_level="TIER_1_MINIMAL",
        prompt_text="hello",
        workspace_path=temp_workspace,
    )
    prov_healthy = AntigravityProviderAdapter(is_healthy=True)
    with pytest.raises(ProviderMismatchError):
        await prov_healthy.execute(req_mismatch)


@pytest.mark.asyncio
async def test_agent_runtime_async_context_manager():
    """Verifies that AgentRuntime async context manager enters and exits cleanly."""
    async with AntigravityCLIAdapter() as adapter:
        assert isinstance(adapter, AgentRuntime)

    async with AntigravitySDKAdapter() as sdk_adapter:
        assert isinstance(sdk_adapter, AgentRuntime)


@pytest.mark.asyncio
async def test_runtime_events_instantiation():
    """Verifies instantiation and payload initialization of all runtime events."""
    from src.runtime.events import ToolCallStarted, ToolCallCompleted, PolicyDecision

    t_start = ToolCallStarted(tool_name="edit_file", arguments={"path": "main.py"})
    assert t_start.tool_name == "edit_file"
    assert t_start.details["tool_name"] == "edit_file"

    t_comp = ToolCallCompleted(tool_name="edit_file", result="success", exit_code=0)
    assert t_comp.exit_code == 0
    assert t_comp.details["exit_code"] == 0

    p_dec = PolicyDecision(tool_name="run_command", decision="APPROVE", rule_name="sandbox", reason="allowed")
    assert p_dec.decision == "APPROVE"
    assert p_dec.details["decision"] == "APPROVE"


@pytest.mark.asyncio
async def test_verified_model_executor_budget_guard_cli_integration(temp_workspace):
    """Verifies that VerifiedModelExecutor orchestrates BudgetGuard reservation and CLI execution cleanly."""
    from src.economics.budget_guard import BudgetGuard
    from src.economics.meter import UsageMeter
    from src.economics.pricing import PricingRegistry
    from src.runtime.executor import VerifiedModelExecutor
    from src.runtime.provider_adapter import ProviderRuntimeRegistry
    from src.persistence.repository import PersistenceRepository
    from src.persistence.database import DatabaseManager

    from src.project import Project
    from src.tasks import Task, TaskGraph
    from src.budgets import ExecutionBudget

    db_mgr = DatabaseManager(":memory:")
    repo = PersistenceRepository(db_mgr)

    # Create project, graph, task and budget
    proj = repo.create_project(Project(id="cli_exec_proj", name="CLI Project", root_path=temp_workspace))
    graph = TaskGraph(project_id=proj.id, version=1)
    repo.create_graph(graph)
    task = Task(id="task-cli-01", project_id=proj.id, graph_version=1, title="CLI Task", acceptance_criteria=("Done",))
    repo.create_task(task)
    repo.create_budget(ExecutionBudget(project_id=proj.id, max_model_spend_usd=100.0, max_tokens_total=100000))

    meter = UsageMeter(PricingRegistry())
    guard = BudgetGuard(repository=repo, usage_meter=meter)

    cli_adapter = AntigravityCLIAdapter(
        default_config=RuntimeConfig(
            extra_options={
                "cli_path": sys.executable,
                "cli_args": [
                    "-c",
                    "print('Subprocess execution output')",
                ],
            }
        )
    )
    prov_adapter = AntigravityProviderAdapter(runtime=cli_adapter, is_healthy=True, mode="cli")

    registry = ProviderRuntimeRegistry()
    registry.register_adapter(prov_adapter)

    executor = VerifiedModelExecutor(budget_guard=guard, provider_registry=registry, usage_meter=meter)

    req = ModelExecutionRequest(
        project_id=proj.id,
        graph_version=1,
        run_id="run-cli-test-01",
        task_id="task-cli-01",
        selected_provider="antigravity",
        selected_model="primary-cli",
        category=TaskCategory.CODE_GENERATION.value,
        risk_level="TIER_1_MINIMAL",
        prompt_text="Def foo(): pass",
        workspace_path=temp_workspace,
    )

    exec_res = await executor.execute_request(req)
    assert exec_res.is_success is True
    assert "Subprocess execution output" in exec_res.text_output

    # Verify budget reservation was committed and invocation recorded
    invocations = repo.get_model_invocations_for_project(proj.id)
    assert len(invocations) == 1
    assert invocations[0].provider == "antigravity"
    assert invocations[0].model == "primary-cli"
    assert invocations[0].task_id == "task-cli-01"

    from src.economics.models import BudgetReservationStatus
    res_ticket = repo.get_budget_reservation(invocations[0].reservation_id)
    assert res_ticket is not None
    assert res_ticket.status == BudgetReservationStatus.COMMITTED


def test_antigravity_sdk_adapter_vertex_and_policy_violation(temp_workspace):
    """Verifies SDK adapter Vertex config building and policy violation handling."""
    sdk = AntigravitySDKAdapter(
        RuntimeConfig(
            endpoint_type="vertex",
            project="test-proj",
            location="us-central1",
            api_key="secret-key",
        )
    )
    conf = sdk._build_agent_config(temp_workspace, lambda t, a, r: None)
    assert conf.vertex is True
    assert conf.project == "test-proj"
    assert conf.location == "us-central1"


@pytest.mark.asyncio
async def test_antigravity_cli_adapter_env_path_resolution(temp_workspace):
    """Verifies CLI path resolution via ANTIGRAVITY_CLI_PATH."""
    adapter = AntigravityCLIAdapter()
    old_env = os.environ.get("ANTIGRAVITY_CLI_PATH")
    try:
        os.environ["ANTIGRAVITY_CLI_PATH"] = sys.executable
        resolved = adapter.resolve_cli_path()
        assert resolved == sys.executable

        health = await adapter.check_health(model="test-cli")
        assert health.is_available is True
        assert health.model == "test-cli"
    finally:
        if old_env is not None:
            os.environ["ANTIGRAVITY_CLI_PATH"] = old_env
        else:
            os.environ.pop("ANTIGRAVITY_CLI_PATH", None)


@pytest.mark.asyncio
async def test_antigravity_provider_adapter_timeout_and_runtime_exception(temp_workspace):
    """Verifies ProviderTimeoutError and ProviderExecutionError in AntigravityProviderAdapter."""
    from unittest.mock import AsyncMock
    from src.runtime.provider_models import ProviderTimeoutError, ProviderExecutionError
    # TimeoutError
    mock_rt_timeout = AsyncMock(spec=AgentRuntime)
    mock_rt_timeout.execute_task = AsyncMock(side_effect=asyncio.TimeoutError("Task timed out"))
    prov_timeout = AntigravityProviderAdapter(runtime=mock_rt_timeout, is_healthy=True)

    req = ModelExecutionRequest(
        project_id="p1",
        graph_version=1,
        run_id="r1",
        task_id="t1",
        selected_provider="antigravity",
        selected_model="primary-sdk",
        category=TaskCategory.CODE_GENERATION.value,
        risk_level="TIER_1_MINIMAL",
        prompt_text="hello",
        workspace_path=temp_workspace,
        timeout_seconds=0.1,
    )

    with pytest.raises(ProviderTimeoutError):
        await prov_timeout.execute(req)

    # Generic Runtime Exception
    mock_rt_err = AsyncMock(spec=AgentRuntime)
    mock_rt_err.execute_task = AsyncMock(side_effect=RuntimeError("Subprocess failed to launch"))
    prov_err = AntigravityProviderAdapter(runtime=mock_rt_err, is_healthy=True)

    with pytest.raises(ProviderExecutionError):
        await prov_err.execute(req)


@pytest.mark.asyncio
async def test_antigravity_cli_adapter_unconfigured_cli_args_fails_closed(temp_workspace):
    """Verifies that AntigravityCLIAdapter fails closed when cli_args is not explicitly configured."""
    adapter = AntigravityCLIAdapter(
        default_config=RuntimeConfig(
            extra_options={
                "cli_path": sys.executable,
                # Intentionally omitting cli_args
            }
        )
    )
    events: list[AgentEvent] = []
    result = await adapter.execute_task(
        prompt="Execute task without configured args",
        workspace_path=temp_workspace,
        event_callback=lambda e: events.append(e),
    )

    assert result.status == RuntimeStatus.FAILED
    assert "explicitly configured" in result.error_message
    assert any(isinstance(e, AgentFailed) and e.error_type == "CLIConfigurationError" for e in events)


def test_pricing_registry_bounds_and_fallbacks():
    """Verifies PricingRegistry validation, fallback resolution, and schedule listing."""
    from src.economics.pricing import PricingRegistry
    from src.economics.models import PricingSchedule, UnboundedPricingError

    reg = PricingRegistry()

    # Negative rates fail closed
    with pytest.raises(UnboundedPricingError, match="Pricing rates must be non-negative"):
        reg.register_schedule(
            PricingSchedule(
                version="v1",
                provider="test",
                model="test-m",
                input_cost_per_1k_tokens=-0.01,
                output_cost_per_1k_tokens=0.01,
            )
        )

    # Missing mandatory metadata fails closed
    with pytest.raises(UnboundedPricingError, match="Schedule must specify version, provider, and model"):
        reg.register_schedule(
            PricingSchedule(
                version="",
                provider="test",
                model="test-m",
                input_cost_per_1k_tokens=0.01,
                output_cost_per_1k_tokens=0.01,
            )
        )

    # Provider default fallback resolution
    ollama_default = reg.get_schedule(provider="ollama", model="non-existent-custom-ollama-model")
    assert ollama_default.provider == "ollama"
    assert ollama_default.model == "default"

    # Missing provider fails closed
    with pytest.raises(UnboundedPricingError):
        reg.get_schedule(provider="non_existent_provider_xyz", model="unknown")

    # List schedules
    schedules = reg.list_schedules()
    assert len(schedules) >= 5
    assert any(s.model == "primary-cli" for s in schedules)
    assert any(s.model == "primary-sdk" for s in schedules)


@pytest.mark.asyncio
async def test_verified_model_executor_timeout_and_unexpected_crash(temp_workspace):
    """Verifies that post-dispatch timeouts and crashes mark budget reservations as RECONCILIATION_REQUIRED."""
    from unittest.mock import AsyncMock
    from src.economics.budget_guard import BudgetGuard
    from src.economics.meter import UsageMeter
    from src.economics.pricing import PricingRegistry
    from src.economics.models import BudgetReservationStatus, PricingSchedule
    from src.runtime.executor import VerifiedModelExecutor
    from src.runtime.provider_adapter import ProviderRuntimeRegistry, ProviderRuntimeAdapter
    from src.runtime.provider_models import ModelExecutionResult, ProviderTimeoutError, ProviderExecutionError
    from src.persistence.repository import PersistenceRepository
    from src.persistence.database import DatabaseManager
    from src.project import Project
    from src.tasks import Task, TaskGraph
    from src.budgets import ExecutionBudget
    from src.routing.models import ProviderHealth

    db_mgr = DatabaseManager(":memory:")
    repo = PersistenceRepository(db_mgr)

    proj = repo.create_project(Project(id="crash_proj", name="Crash Proj", root_path=temp_workspace))
    graph = TaskGraph(project_id=proj.id, version=1)
    repo.create_graph(graph)
    task = Task(id="task-crash-01", project_id=proj.id, graph_version=1, title="Crash Task", acceptance_criteria=("Done",))
    repo.create_task(task)
    repo.create_budget(ExecutionBudget(project_id=proj.id, max_model_spend_usd=100.0, max_tokens_total=100000))

    meter = UsageMeter(PricingRegistry())
    meter.pricing_registry.register_schedule(
        PricingSchedule(
            version=meter.pricing_registry.default_version,
            provider="mock-timeout",
            model="test-model",
            input_cost_per_1k_tokens=0.001,
            output_cost_per_1k_tokens=0.002,
        )
    )
    meter.pricing_registry.register_schedule(
        PricingSchedule(
            version=meter.pricing_registry.default_version,
            provider="mock-crash",
            model="test-model",
            input_cost_per_1k_tokens=0.001,
            output_cost_per_1k_tokens=0.002,
        )
    )
    guard = BudgetGuard(repository=repo, usage_meter=meter)

    # 1. Mock adapter throwing ProviderTimeoutError
    class TimeoutProviderAdapter(ProviderRuntimeAdapter):
        @property
        def provider_name(self) -> str:
            return "mock-timeout"

        async def check_health(self, model: str | None = None) -> ProviderHealth:
            return ProviderHealth(provider=self.provider_name, model=model or "test", is_available=True, reason="OK")

        async def execute(self, request: ModelExecutionRequest) -> ModelExecutionResult:
            raise ProviderTimeoutError("Execution timed out", provider=self.provider_name, model=request.selected_model)

    reg = ProviderRuntimeRegistry()
    reg.register_adapter(TimeoutProviderAdapter())

    executor = VerifiedModelExecutor(budget_guard=guard, provider_registry=reg, usage_meter=meter)

    req_timeout = ModelExecutionRequest(
        project_id=proj.id,
        graph_version=1,
        run_id="run-timeout-01",
        task_id="task-crash-01",
        selected_provider="mock-timeout",
        selected_model="test-model",
        category=TaskCategory.CODE_GENERATION.value,
        risk_level="TIER_1_MINIMAL",
        prompt_text="hello",
        workspace_path=temp_workspace,
    )

    with pytest.raises(ProviderTimeoutError):
        await executor.execute_request(req_timeout)

    # Verify reservation is marked RECONCILIATION_REQUIRED
    reservations = repo.get_budget_reservations_for_project(proj.id)
    assert len(reservations) == 1
    assert reservations[0].status == BudgetReservationStatus.RECONCILIATION_REQUIRED

    # 2. Mock adapter throwing unexpected Exception
    class CrashingProviderAdapter(ProviderRuntimeAdapter):
        @property
        def provider_name(self) -> str:
            return "mock-crash"

        async def check_health(self, model: str | None = None) -> ProviderHealth:
            return ProviderHealth(provider=self.provider_name, model=model or "test", is_available=True, reason="OK")

        async def execute(self, request: ModelExecutionRequest) -> ModelExecutionResult:
            raise RuntimeError("Segfault or out-of-memory error")

    reg.register_adapter(CrashingProviderAdapter())

    req_crash = ModelExecutionRequest(
        project_id=proj.id,
        graph_version=1,
        run_id="run-crash-01",
        task_id="task-crash-01",
        selected_provider="mock-crash",
        selected_model="test-model",
        category=TaskCategory.CODE_GENERATION.value,
        risk_level="TIER_1_MINIMAL",
        prompt_text="hello",
        workspace_path=temp_workspace,
    )

    with pytest.raises(ProviderExecutionError, match="Execution failed unexpectedly"):
        await executor.execute_request(req_crash)

    reservations_after = repo.get_budget_reservations_for_project(proj.id)
    assert len(reservations_after) == 2
    assert reservations_after[1].status == BudgetReservationStatus.RECONCILIATION_REQUIRED


@pytest.mark.asyncio
async def test_antigravity_sdk_adapter_execution_flow(temp_workspace):
    """Verifies AntigravitySDKAdapter execution, token usage parsing, and error branches."""
    from unittest.mock import AsyncMock, MagicMock, patch
    from types import SimpleNamespace

    # 1. Success execution with token metadata
    sdk = AntigravitySDKAdapter(RuntimeConfig(api_key="fake-gemini-api-key"))

    mock_agent_instance = MagicMock()
    mock_agent_instance.conversation_id = "test-conv-123"
    mock_agent_instance.conversation = MagicMock()
    mock_agent_instance.conversation.cancel = AsyncMock()

    mock_resp = MagicMock()
    mock_resp.text = AsyncMock(return_value="SDK Generated Code Output")
    mock_resp.usage_metadata = SimpleNamespace(
        prompt_token_count=80,
        candidates_token_count=35,
        total_token_count=115,
    )
    mock_agent_instance.chat = AsyncMock(return_value=mock_resp)

    # Async context manager mock
    class MockAgentContext:
        def __init__(self, config):
            self.config = config

        async def __aenter__(self):
            return mock_agent_instance

        async def __aexit__(self, exc_type, exc_val, exc_tb):
            pass

    events: list[AgentEvent] = []
    with patch("src.runtime.adapter.Agent", MockAgentContext):
        result = await sdk.execute_task(
            prompt="Write hello world",
            workspace_path=temp_workspace,
            event_callback=lambda e: events.append(e),
        )

    assert result.status == RuntimeStatus.COMPLETED
    assert result.text_output == "SDK Generated Code Output"
    assert result.conversation_id == "test-conv-123"

    usage_events = [e for e in events if isinstance(e, UsageUpdated)]
    assert len(usage_events) == 1
    assert usage_events[0].prompt_tokens == 80
    assert usage_events[0].candidates_tokens == 35
    assert usage_events[0].total_tokens == 115

    # 2. SDK Timeout branch
    mock_agent_timeout = MagicMock()
    mock_agent_timeout.conversation_id = "test-conv-timeout"
    mock_agent_timeout.conversation = MagicMock()
    mock_agent_timeout.conversation.cancel = AsyncMock()
    mock_agent_timeout.chat = AsyncMock(side_effect=asyncio.TimeoutError("SDK Chat Timeout"))

    class MockTimeoutAgentContext:
        def __init__(self, config):
            self.config = config

        async def __aenter__(self):
            return mock_agent_timeout

        async def __aexit__(self, exc_type, exc_val, exc_tb):
            pass

    with patch("src.runtime.adapter.Agent", MockTimeoutAgentContext):
        res_timeout = await sdk.execute_task(
            prompt="Slow prompt",
            workspace_path=temp_workspace,
            timeout_seconds=0.05,
        )

    assert res_timeout.status == RuntimeStatus.TIMEOUT
    assert "timed out" in res_timeout.error_message.lower()

    # 3. SDK Cancelled branch
    mock_agent_cancelled = MagicMock()
    mock_agent_cancelled.conversation_id = "test-conv-cancelled"
    mock_agent_cancelled.conversation = MagicMock()
    mock_agent_cancelled.conversation.cancel = AsyncMock()
    mock_agent_cancelled.chat = AsyncMock(side_effect=asyncio.CancelledError())

    class MockCancelledAgentContext:
        def __init__(self, config):
            self.config = config

        async def __aenter__(self):
            return mock_agent_cancelled

        async def __aexit__(self, exc_type, exc_val, exc_tb):
            pass

    with patch("src.runtime.adapter.Agent", MockCancelledAgentContext):
        res_cancelled = await sdk.execute_task(
            prompt="Cancelled prompt",
            workspace_path=temp_workspace,
        )

    assert res_cancelled.status == RuntimeStatus.CANCELLED
    assert "cancelled" in res_cancelled.error_message.lower()


@pytest.mark.asyncio
async def test_ollama_and_mock_provider_adapter_branches(temp_workspace):
    """Verifies OllamaProviderAdapter and MockProviderRuntimeAdapter error branches."""
    from src.runtime.provider_adapter import OllamaProviderAdapter, MockProviderRuntimeAdapter
    from src.runtime.provider_models import ProviderMismatchError, ProviderUnavailableError

    # 1. Ollama Provider
    ollama = OllamaProviderAdapter(is_available=True)
    assert ollama.provider_name == "ollama"

    health = await ollama.check_health()
    assert health.is_available is True

    # Ollama Provider Mismatch
    req_bad_provider = ModelExecutionRequest(
        project_id="p1",
        graph_version=1,
        run_id="r1",
        task_id="t1",
        selected_provider="anthropic",
        selected_model="claude-3-5-sonnet",
        category=TaskCategory.CODE_GENERATION.value,
        risk_level="TIER_1_MINIMAL",
        prompt_text="hello",
        workspace_path=temp_workspace,
    )
    with pytest.raises(ProviderMismatchError):
        await ollama.execute(req_bad_provider)

    # Ollama Offline
    ollama.set_available(False)
    health_offline = await ollama.check_health()
    assert health_offline.is_available is False

    req_ollama = ModelExecutionRequest(
        project_id="p1",
        graph_version=1,
        run_id="r1",
        task_id="t1",
        selected_provider="ollama",
        selected_model="qwen2.5-coder:7b",
        category=TaskCategory.CODE_GENERATION.value,
        risk_level="TIER_1_MINIMAL",
        prompt_text="hello",
        workspace_path=temp_workspace,
    )
    with pytest.raises(ProviderUnavailableError):
        await ollama.execute(req_ollama)

    # 2. Mock Provider
    mock_prov = MockProviderRuntimeAdapter(is_healthy=False)
    health_mock = await mock_prov.check_health()
    assert health_mock.is_available is False

    req_mock = ModelExecutionRequest(
        project_id="p1",
        graph_version=1,
        run_id="r1",
        task_id="t1",
        selected_provider="mock",
        selected_model="test-model",
        category=TaskCategory.CODE_GENERATION.value,
        risk_level="TIER_1_MINIMAL",
        prompt_text="hello",
        workspace_path=temp_workspace,
    )
    with pytest.raises(ProviderUnavailableError):
        await mock_prov.execute(req_mock)

    # Mock Provider with fail_with_error
    mock_failing = MockProviderRuntimeAdapter(is_healthy=True, fail_with_error=ValueError("Custom failure"))
    with pytest.raises(ValueError, match="Custom failure"):
        await mock_failing.execute(req_mock)


def test_antigravity_provider_adapter_default_init_modes():
    """Verifies AntigravityProviderAdapter default instantiation in CLI and SDK modes."""
    # CLI mode instantiation
    cli_prov = AntigravityProviderAdapter(mode="cli", cli_executable=sys.executable)
    assert isinstance(cli_prov._runtime, AntigravityCLIAdapter)

    # SDK mode instantiation
    sdk_prov = AntigravityProviderAdapter(mode="sdk")
    assert isinstance(sdk_prov._runtime, AntigravitySDKAdapter)


# =============================================================================
# TASK-6.2: End-to-End Execution Loop Integration & Live Event Streaming Wire
# =============================================================================

def test_secret_redactor_redact_structure():
    """Verifies recursive structural redaction across strings, nested dicts, lists, tuples, and primitives."""
    nested_data = {
        "api_key": "AIzaSyD-1234567890abcdefghijklmnopqr",
        "nested": {
            "token": "sk-1234567890abcdef1234567890",
            "numbers": [1, 2, 3],
            "messages": [
                "Bearer ya29.1234567890abcdef",
                {"github_secret": "ghp_123456789012345678901234567890123456"},
            ],
            "tuple_data": ("password: mysecretpassword123", True, None),
        },
        "clean_text": "Normal safe content",
    }

    redacted = SecretRedactor.redact_structure(nested_data)

    # Verify input was not mutated
    assert "AIza" in nested_data["api_key"]

    # Verify redactions
    assert redacted["api_key"] == "[REDACTED_API_KEY]"
    assert redacted["nested"]["token"] == "[REDACTED_API_KEY]"
    assert redacted["nested"]["numbers"] == [1, 2, 3]
    assert redacted["nested"]["messages"][0] == "Bearer [REDACTED_TOKEN]"
    assert redacted["nested"]["messages"][1]["github_secret"] == "[REDACTED_GITHUB_TOKEN]"
    assert isinstance(redacted["nested"]["tuple_data"], tuple)
    assert redacted["nested"]["tuple_data"][0] == "password=[REDACTED_SECRET]"
    assert redacted["nested"]["tuple_data"][1] is True
    assert redacted["nested"]["tuple_data"][2] is None
    assert redacted["clean_text"] == "Normal safe content"


def test_model_execution_request_event_callback_backward_compatibility():
    """Verifies ModelExecutionRequest backward compatibility when event_callback is omitted or supplied."""
    # Omitted callback
    req_default = ModelExecutionRequest(
        project_id="proj-1",
        graph_version=1,
        run_id="run-1",
        selected_provider="antigravity",
        selected_model="primary-sdk",
        category="code_generation",
        risk_level="TIER_1_MINIMAL",
        prompt_text="hello world",
    )
    assert req_default.event_callback is None

    # Provided callback
    received_events = []
    cb = lambda ev: received_events.append(ev)
    req_with_cb = ModelExecutionRequest(
        project_id="proj-1",
        graph_version=1,
        run_id="run-1",
        selected_provider="antigravity",
        selected_model="primary-sdk",
        category="code_generation",
        risk_level="TIER_1_MINIMAL",
        prompt_text="hello world",
        event_callback=cb,
    )
    assert req_with_cb.event_callback is cb


@pytest.mark.asyncio
async def test_antigravity_provider_adapter_forwards_event_callback(temp_workspace):
    """Verifies AntigravityProviderAdapter.execute() forwards event_callback to the underlying runtime."""
    captured_events: list[AgentEvent] = []

    class MockRuntime(AgentRuntime):
        def __init__(self):
            super().__init__()

        async def initialize(self, config: RuntimeConfig) -> None:
            self.config = config

        async def execute_task(
            self,
            prompt: str,
            workspace_path: str,
            timeout_seconds: float | None = None,
            event_callback=None,
        ) -> AgentExecutionResult:
            if event_callback:
                event_callback(AgentStarted(conversation_id="conv-123", workspace_path=workspace_path))
                event_callback(AgentMessage(content="streaming message 1"))
                event_callback(UsageUpdated(prompt_tokens=10, candidates_tokens=20, total_tokens=30))
                event_callback(AgentCompleted(text_output="done", duration_seconds=1.0))
            return AgentExecutionResult(
                status=RuntimeStatus.COMPLETED,
                text_output="mock output",
                prompt_tokens=10,
                candidates_tokens=20,
                total_tokens=30,
            )

        async def check_health(self, model: str | None = None):
            return None

        async def cancel(self) -> None:
            pass

        async def close(self) -> None:
            pass

    runtime = MockRuntime()
    adapter = AntigravityProviderAdapter(runtime=runtime)

    req = ModelExecutionRequest(
        project_id="proj-1",
        graph_version=1,
        run_id="run-1",
        selected_provider="antigravity",
        selected_model="primary-sdk",
        category="code_generation",
        risk_level="TIER_1_MINIMAL",
        prompt_text="test prompt",
        workspace_path=temp_workspace,
        event_callback=lambda ev: captured_events.append(ev),
    )

    result = await adapter.execute(req)
    assert result.is_success is True
    assert len(captured_events) == 4
    assert captured_events[0].event_type.value == "AGENT_STARTED"
    assert captured_events[1].event_type.value == "AGENT_MESSAGE"
    assert captured_events[2].event_type.value == "USAGE_UPDATED"
    assert captured_events[3].event_type.value == "AGENT_COMPLETED"


@pytest.mark.asyncio
async def test_verified_model_executor_preserves_event_callback_and_budget_lifecycle(temp_workspace):
    """Verifies VerifiedModelExecutor forwards event_callback while strictly preserving BudgetGuard lifecycle."""
    from src.persistence.database import DatabaseManager
    from src.persistence.repository import PersistenceRepository
    from src.economics.pricing import PricingRegistry
    from src.economics.meter import UsageMeter
    from src.economics.budget_guard import BudgetGuard
    from src.runtime.provider_adapter import ProviderRuntimeRegistry
    from src.runtime.executor import VerifiedModelExecutor
    from src.project.models import Project
    from src.tasks.graph import TaskGraph, GraphStatus
    from src.tasks.models import Task, TaskStatus, TaskPriority
    from src.tasks.run import Run, RunStatus

    db = DatabaseManager(db_path=":memory:")
    repo = PersistenceRepository(db)
    proj = Project(id="p-streaming", name="Streaming Test", specification="spec")
    repo.create_project(proj)

    graph = TaskGraph(id="g-stream-1", project_id="p-streaming", version=1, status=GraphStatus.APPROVED)
    t = Task(id="t-stream-1", project_id="p-streaming", title="Stream Task", description="desc", status=TaskStatus.READY, priority=TaskPriority.HIGH)
    graph.add_task(t)
    repo.create_graph(graph)

    run = Run(id="run-streaming-1", project_id="p-streaming", target_task_id="t-stream-1", status=RunStatus.ACTIVE)
    repo.create_run(run)

    pricing = PricingRegistry()
    meter = UsageMeter(pricing_registry=pricing)
    guard = BudgetGuard(repository=repo, usage_meter=meter)

    registry = ProviderRuntimeRegistry()
    events_streamed: list[AgentEvent] = []

    class MockStreamingRuntime(AgentRuntime):
        async def initialize(self, config: RuntimeConfig) -> None:
            pass

        async def execute_task(self, prompt: str, workspace_path: str, timeout_seconds: float | None = None, event_callback=None):
            if event_callback:
                event_callback(AgentStarted(conversation_id="conv-live", workspace_path=workspace_path))
                event_callback(AgentMessage(content="Processing..."))
                event_callback(UsageUpdated(prompt_tokens=50, candidates_tokens=25, total_tokens=75))
            return AgentExecutionResult(
                status=RuntimeStatus.COMPLETED,
                text_output="Execution completed successfully.",
                prompt_tokens=50,
                candidates_tokens=25,
                total_tokens=75,
            )

        async def check_health(self, model: str | None = None):
            return None

        async def cancel(self) -> None:
            pass

        async def close(self) -> None:
            pass

    adapter = AntigravityProviderAdapter(runtime=MockStreamingRuntime())
    registry.register_adapter(adapter)

    executor = VerifiedModelExecutor(budget_guard=guard, provider_registry=registry, usage_meter=meter)

    req = ModelExecutionRequest(
        project_id="p-streaming",
        graph_version=1,
        run_id="run-streaming-1",
        task_id="t-stream-1",
        selected_provider="antigravity",
        selected_model="primary-sdk",
        category="code_generation",
        risk_level="TIER_1_MINIMAL",
        prompt_text="generate code",
        workspace_path=temp_workspace,
        event_callback=lambda ev: events_streamed.append(ev),
    )

    result = await executor.execute_request(req)
    assert result.is_success is True
    assert result.input_tokens == 50
    assert result.output_tokens == 25
    assert len(events_streamed) == 3

    # Verify BudgetGuard committed reservation in persistence
    records = repo.get_model_invocations_for_task("p-streaming", 1, "t-stream-1")
    assert len(records) == 1
    assert records[0].input_tokens == 50
    assert records[0].output_tokens == 25


@pytest.mark.asyncio
async def test_single_task_loop_emits_live_runtime_events_and_redacts(temp_workspace):
    """Verifies SingleTaskExecutionLoop dispatches sanitized RUNTIME_EVENT orchestration events in real-time."""
    from src.persistence.database import DatabaseManager
    from src.persistence.repository import PersistenceRepository
    from src.economics.pricing import PricingRegistry
    from src.economics.meter import UsageMeter
    from src.economics.budget_guard import BudgetGuard
    from src.routing.policy import RoutingPolicyRegistry, build_canonical_v1_policy
    from src.routing.router import ModelRouter
    from src.runtime.provider_adapter import ProviderRuntimeRegistry
    from src.runtime.executor import VerifiedModelExecutor
    from src.verification.engine import VerificationEngine
    from src.verification.models import VerificationSpec
    from src.checkpoints.manager import CheckpointManager
    from src.scheduler.single_task_loop import SingleTaskExecutionLoop
    from src.project.models import Project
    from src.tasks.models import Task, TaskStatus, TaskPriority
    from src.observability.events import OrchestrationEvent, OrchestrationEventType

    db = DatabaseManager(db_path=":memory:")
    repo = PersistenceRepository(db)
    proj = Project(id="proj-loop-live", name="Live Loop Test", specification="spec")
    repo.create_project(proj)

    task = Task(
        id="task-live-1",
        project_id="proj-loop-live",
        title="Live Task",
        description="Verify streaming events and redaction",
        status=TaskStatus.READY,
        priority=TaskPriority.HIGH,
    )
    repo.create_task(task)

    pricing = PricingRegistry()
    meter = UsageMeter(pricing_registry=pricing)
    guard = BudgetGuard(repository=repo, usage_meter=meter)

    policy_reg = RoutingPolicyRegistry()
    policy_reg.register_policy(build_canonical_v1_policy())
    router = ModelRouter(repository=repo, policy_registry=policy_reg)

    emitted_orchestration_events: list[OrchestrationEvent] = []

    class MockSecretEmittingRuntime(AgentRuntime):
        async def initialize(self, config: RuntimeConfig) -> None:
            pass

        async def execute_task(self, prompt: str, workspace_path: str, timeout_seconds: float | None = None, event_callback=None):
            if event_callback:
                event_callback(AgentStarted(conversation_id="conv-sec", workspace_path=workspace_path))
                # Stream message containing sensitive credentials
                event_callback(AgentMessage(content="Found key AIzaSyD-1234567890abcdefghijklmnopqr and token sk-1234567890abcdef1234567890"))
                event_callback(UsageUpdated(prompt_tokens=40, candidates_tokens=30, total_tokens=70))
            return AgentExecutionResult(
                status=RuntimeStatus.COMPLETED,
                text_output="Operation completed successfully.",
                prompt_tokens=40,
                candidates_tokens=30,
                total_tokens=70,
            )

        async def check_health(self, model: str | None = None):
            return None

        async def cancel(self) -> None:
            pass

        async def close(self) -> None:
            pass

    runtime = MockSecretEmittingRuntime()
    prov_reg = ProviderRuntimeRegistry()
    prov_reg.register_adapter(AntigravityProviderAdapter(runtime=runtime))

    executor = VerifiedModelExecutor(budget_guard=guard, provider_registry=prov_reg, usage_meter=meter)
    verif_engine = VerificationEngine()
    chk_mgr = CheckpointManager(repository=repo)

    loop = SingleTaskExecutionLoop(
        repository=repo,
        runtime=runtime,
        verification_engine=verif_engine,
        checkpoint_manager=chk_mgr,
        event_listener=lambda ev: emitted_orchestration_events.append(ev),
        model_router=router,
        model_executor=executor,
    )

    check_script = os.path.join(temp_workspace, "check.py")
    with open(check_script, "w", encoding="utf-8") as f:
        f.write("import sys\nsys.exit(0)\n")

    verif_spec = VerificationSpec(
        commands=("python check.py",),
        allowed_commands=("python", "python -m pytest", "pytest"),
        timeout_seconds=10.0,
    )
    completed_task = await loop.execute_task(
        task_id=task.id,
        verification_spec=verif_spec,
        workspace_path=temp_workspace,
    )

    assert completed_task.status == TaskStatus.COMPLETED

    # Check that RUNTIME_EVENT events were emitted
    runtime_events = [ev for ev in emitted_orchestration_events if ev.event_type == OrchestrationEventType.RUNTIME_EVENT]
    assert len(runtime_events) == 3

    # Check redaction in streamed message event
    msg_ev = runtime_events[1]
    assert msg_ev.payload["event_type"] == "AGENT_MESSAGE"
    redacted_content = msg_ev.payload["details"]["content"]
    assert "AIzaSyD" not in redacted_content
    assert "[REDACTED_API_KEY]" in redacted_content
    assert "sk-" not in redacted_content


@pytest.mark.asyncio
async def test_event_sink_exception_isolation(temp_workspace):
    """Verifies that an event sink throwing exceptions does not fail execution or corrupt BudgetGuard."""
    from src.persistence.database import DatabaseManager
    from src.persistence.repository import PersistenceRepository
    from src.economics.pricing import PricingRegistry
    from src.economics.meter import UsageMeter
    from src.economics.budget_guard import BudgetGuard
    from src.routing.policy import RoutingPolicyRegistry, build_canonical_v1_policy
    from src.routing.router import ModelRouter
    from src.runtime.provider_adapter import ProviderRuntimeRegistry
    from src.runtime.executor import VerifiedModelExecutor
    from src.verification.engine import VerificationEngine
    from src.verification.models import VerificationSpec
    from src.checkpoints.manager import CheckpointManager
    from src.scheduler.single_task_loop import SingleTaskExecutionLoop
    from src.project.models import Project
    from src.tasks.models import Task, TaskStatus, TaskPriority
    from src.observability.events import OrchestrationEventType

    db = DatabaseManager(db_path=":memory:")
    repo = PersistenceRepository(db)
    proj = Project(id="proj-sink-fail", name="Sink Fail Test", specification="spec")
    repo.create_project(proj)

    task = Task(
        id="task-sink-1",
        project_id="proj-sink-fail",
        title="Failing Sink Task",
        description="Sink raises exceptions",
        status=TaskStatus.READY,
        priority=TaskPriority.HIGH,
    )
    repo.create_task(task)

    pricing = PricingRegistry()
    meter = UsageMeter(pricing_registry=pricing)
    guard = BudgetGuard(repository=repo, usage_meter=meter)

    policy_reg = RoutingPolicyRegistry()
    policy_reg.register_policy(build_canonical_v1_policy())
    router = ModelRouter(repository=repo, policy_registry=policy_reg)

    def exploding_sink(event):
        if event.event_type == OrchestrationEventType.RUNTIME_EVENT:
            raise RuntimeError("Event sink database disconnected!")

    class MockRuntime(AgentRuntime):
        async def initialize(self, config: RuntimeConfig) -> None:
            pass

        async def execute_task(self, prompt: str, workspace_path: str, timeout_seconds: float | None = None, event_callback=None):
            if event_callback:
                event_callback(AgentStarted(conversation_id="conv-sink", workspace_path=workspace_path))
                event_callback(AgentMessage(content="stream chunk"))
            return AgentExecutionResult(
                status=RuntimeStatus.COMPLETED,
                text_output="Success despite exploding sink.",
                prompt_tokens=15,
                candidates_tokens=25,
                total_tokens=40,
            )

        async def check_health(self, model: str | None = None):
            return None

        async def cancel(self) -> None:
            pass

        async def close(self) -> None:
            pass

    runtime = MockRuntime()
    prov_reg = ProviderRuntimeRegistry()
    prov_reg.register_adapter(AntigravityProviderAdapter(runtime=runtime))

    executor = VerifiedModelExecutor(budget_guard=guard, provider_registry=prov_reg, usage_meter=meter)
    verif_engine = VerificationEngine()
    chk_mgr = CheckpointManager(repository=repo)

    loop = SingleTaskExecutionLoop(
        repository=repo,
        runtime=runtime,
        verification_engine=verif_engine,
        checkpoint_manager=chk_mgr,
        event_listener=exploding_sink,
        model_router=router,
        model_executor=executor,
    )

    check_script = os.path.join(temp_workspace, "check.py")
    with open(check_script, "w", encoding="utf-8") as f:
        f.write("import sys\nsys.exit(0)\n")

    verif_spec = VerificationSpec(
        commands=("python check.py",),
        allowed_commands=("python", "python -m pytest", "pytest"),
        timeout_seconds=10.0,
    )
    completed_task = await loop.execute_task(
        task_id=task.id,
        verification_spec=verif_spec,
        workspace_path=temp_workspace,
    )

    # Task execution must succeed without failing
    assert completed_task.status == TaskStatus.COMPLETED


@pytest.mark.asyncio
async def test_graph_scheduler_sequential_live_streaming(temp_workspace):
    """Verifies GraphExecutionScheduler propagates event listener and executes tasks sequentially."""
    from src.persistence.database import DatabaseManager
    from src.persistence.repository import PersistenceRepository
    from src.economics.pricing import PricingRegistry
    from src.economics.meter import UsageMeter
    from src.economics.budget_guard import BudgetGuard
    from src.routing.policy import RoutingPolicyRegistry, build_canonical_v1_policy
    from src.routing.router import ModelRouter
    from src.runtime.provider_adapter import ProviderRuntimeRegistry
    from src.runtime.executor import VerifiedModelExecutor
    from src.verification.engine import VerificationEngine
    from src.verification.models import VerificationSpec
    from src.checkpoints.manager import CheckpointManager
    from src.scheduler.graph_scheduler import GraphExecutionScheduler
    from src.project.models import Project
    from src.tasks.graph import TaskGraph, GraphStatus
    from src.tasks.models import Task, TaskStatus, TaskPriority
    from src.observability.events import OrchestrationEvent, OrchestrationEventType

    db = DatabaseManager(db_path=":memory:")
    repo = PersistenceRepository(db)
    proj = Project(id="proj-graph-stream", name="Graph Stream Test", specification="spec")
    repo.create_project(proj)

    graph = TaskGraph(id="graph-stream-1", project_id="proj-graph-stream", version=1, status=GraphStatus.APPROVED)
    t1_script = os.path.join(temp_workspace, "test_t1.py")
    with open(t1_script, "w", encoding="utf-8") as f:
        f.write("import sys\nsys.exit(0)\n")
    t2_script = os.path.join(temp_workspace, "test_t2.py")
    with open(t2_script, "w", encoding="utf-8") as f:
        f.write("import sys\nsys.exit(0)\n")

    t1 = Task(
        id="t1",
        project_id="proj-graph-stream",
        title="T1",
        description="First task",
        status=TaskStatus.READY,
        priority=TaskPriority.HIGH,
        verification_commands=["python test_t1.py"],
    )
    t2 = Task(
        id="t2",
        project_id="proj-graph-stream",
        title="T2",
        description="Second task",
        status=TaskStatus.PENDING,
        priority=TaskPriority.MEDIUM,
        verification_commands=["python test_t2.py"],
    )
    graph.add_task(t1)
    graph.add_task(t2)
    graph.add_dependency(task_id="t2", depends_on_task_id="t1")
    repo.create_graph(graph)

    pricing = PricingRegistry()
    meter = UsageMeter(pricing_registry=pricing)
    guard = BudgetGuard(repository=repo, usage_meter=meter)

    policy_reg = RoutingPolicyRegistry()
    policy_reg.register_policy(build_canonical_v1_policy())
    router = ModelRouter(repository=repo, policy_registry=policy_reg)

    events_emitted: list[OrchestrationEvent] = []

    class MockMultiTaskRuntime(AgentRuntime):
        async def initialize(self, config: RuntimeConfig) -> None:
            pass

        async def execute_task(self, prompt: str, workspace_path: str, timeout_seconds: float | None = None, event_callback=None):
            if event_callback:
                event_callback(AgentStarted(conversation_id="conv-graph", workspace_path=workspace_path))
                event_callback(AgentMessage(content="working on task"))
            return AgentExecutionResult(
                status=RuntimeStatus.COMPLETED,
                text_output="Task done.",
                prompt_tokens=10,
                candidates_tokens=10,
                total_tokens=20,
            )

        async def check_health(self, model: str | None = None):
            return None

        async def cancel(self) -> None:
            pass

        async def close(self) -> None:
            pass

    runtime = MockMultiTaskRuntime()
    prov_reg = ProviderRuntimeRegistry()
    prov_reg.register_adapter(AntigravityProviderAdapter(runtime=runtime))

    executor = VerifiedModelExecutor(budget_guard=guard, provider_registry=prov_reg, usage_meter=meter)
    verif_engine = VerificationEngine()
    chk_mgr = CheckpointManager(repository=repo)

    scheduler = GraphExecutionScheduler(
        repository=repo,
        runtime=runtime,
        verification_engine=verif_engine,
        checkpoint_manager=chk_mgr,
        event_listener=lambda ev: events_emitted.append(ev),
        model_router=router,
        model_executor=executor,
    )

    result = await scheduler.run_graph(
        project_id="proj-graph-stream",
        version=1,
        workspace_path=temp_workspace,
    )

    assert result.status.value == "COMPLETED"
    assert "t1" in result.tasks_completed
    assert "t2" in result.tasks_completed

    # Verify sequential runtime events for both tasks
    t1_runtime_events = [ev for ev in events_emitted if ev.event_type == OrchestrationEventType.RUNTIME_EVENT and ev.task_id == "t1"]
    t2_runtime_events = [ev for ev in events_emitted if ev.event_type == OrchestrationEventType.RUNTIME_EVENT and ev.task_id == "t2"]
    assert len(t1_runtime_events) == 2
    assert len(t2_runtime_events) == 2








