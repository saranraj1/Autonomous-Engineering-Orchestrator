"""Comprehensive test suite for Phase 4 TASK-4.3 Provider Runtime Adapters & Verified Model Execution."""

import asyncio
import pytest
from unittest.mock import AsyncMock, patch
from src.diagnostics.redaction import SecretRedactor
from src.economics.budget_guard import BudgetGuard
from src.economics.meter import UsageMeter
from src.economics.models import (
    BudgetReservationStatus,
    MetricOrigin,
    TasklessInvocationPurposeError,
)
from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository
from src.project.models import Project
from src.tasks.models import Task
from src.tasks.graph import TaskGraph
from src.budgets.models import ExecutionBudget
from src.runtime.interface import AgentRuntime
from src.runtime.models import (
    AgentExecutionResult,
    RuntimeStatus,
    RuntimeTimeoutError,
    AuthenticationError,
)
from src.runtime.provider_models import (
    ModelExecutionRequest,
    ModelExecutionResult,
    ProviderAuthenticationError,
    ProviderExecutionError,
    ProviderMismatchError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from src.runtime.provider_adapter import (
    AntigravityProviderAdapter,
    OllamaProviderAdapter,
    OpenAICompatibleProviderAdapter,
    MockProviderRuntimeAdapter,
    ProviderRuntimeRegistry,
)
from src.runtime.executor import VerifiedModelExecutor


@pytest.fixture
def temp_db(tmp_path):
    db_path = str(tmp_path / "test_provider_runtime.db")
    db = DatabaseManager(db_path=db_path)
    yield db
    db.close()


@pytest.fixture
def repo(temp_db):
    return PersistenceRepository(temp_db)


@pytest.fixture
def project_setup(repo):
    p = Project(name="Provider Runtime Project", root_path="/tmp/runtime", specification="Test provider adapters")
    repo.create_project(p)

    g = TaskGraph(project_id=p.id, version=1)
    repo.create_graph(g)

    t1 = Task(id="TASK-PRIMARY", project_id=p.id, graph_version=1, title="Primary task", acceptance_criteria=("Done",), verification_commands=("pytest",))
    t2 = Task(id="TASK-AUX", project_id=p.id, graph_version=1, title="Auxiliary log compression", acceptance_criteria=("Compressed",), verification_commands=("pytest",))
    repo.create_task(t1)
    repo.create_task(t2)

    b = ExecutionBudget(project_id=p.id, max_model_spend_usd=50.0, max_tokens_total=5000000)
    repo.create_budget(b)

    return p, g, [t1, t2]


# -----------------------------------------------------------------------------
# 1. Antigravity Primary Adapter Tests
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_antigravity_adapter_executes_through_runtime():
    mock_runtime = AsyncMock(spec=AgentRuntime)
    mock_runtime.execute_task = AsyncMock(
        return_value=AgentExecutionResult(
            status=RuntimeStatus.COMPLETED,
            text_output="Antigravity result output",
            prompt_tokens=150,
            candidates_tokens=75,
            total_tokens=225,
            conversation_id="conv-123",
        )
    )

    adapter = AntigravityProviderAdapter(runtime=mock_runtime)
    request = ModelExecutionRequest(
        project_id="PROJ-1",
        graph_version=1,
        run_id="RUN-1",
        selected_provider="antigravity",
        selected_model="primary-sdk",
        category="CODE_GENERATION",
        risk_level="HIGH_RISK",
        prompt_text="Write quicksort",
        task_id="TASK-1",
    )

    result = await adapter.execute(request)
    assert result.provider == "antigravity"
    assert result.model == "primary-sdk"
    assert result.text_output == "Antigravity result output"
    assert result.input_tokens == 150
    assert result.output_tokens == 75
    assert result.token_usage_origin == MetricOrigin.PROVIDER_REPORTED
    assert result.is_success is True


@pytest.mark.asyncio
async def test_antigravity_adapter_timeout_is_structured():
    mock_runtime = AsyncMock(spec=AgentRuntime)
    mock_runtime.execute_task = AsyncMock(side_effect=RuntimeTimeoutError("Timeout exceeded"))

    adapter = AntigravityProviderAdapter(runtime=mock_runtime)
    request = ModelExecutionRequest(
        project_id="PROJ-1",
        graph_version=1,
        run_id="RUN-1",
        selected_provider="antigravity",
        selected_model="primary-sdk",
        category="CODE_GENERATION",
        risk_level="HIGH_RISK",
        prompt_text="Write quicksort",
        task_id="TASK-1",
    )

    with pytest.raises(ProviderTimeoutError):
        await adapter.execute(request)


@pytest.mark.asyncio
async def test_antigravity_adapter_authentication_error_is_structured():
    mock_runtime = AsyncMock(spec=AgentRuntime)
    mock_runtime.execute_task = AsyncMock(side_effect=AuthenticationError("Invalid API key"))

    adapter = AntigravityProviderAdapter(runtime=mock_runtime)
    request = ModelExecutionRequest(
        project_id="PROJ-1",
        graph_version=1,
        run_id="RUN-1",
        selected_provider="antigravity",
        selected_model="primary-sdk",
        category="CODE_GENERATION",
        risk_level="HIGH_RISK",
        prompt_text="Write quicksort",
    )

    with pytest.raises(ProviderAuthenticationError):
        await adapter.execute(request)


@pytest.mark.asyncio
async def test_antigravity_adapter_rejects_mismatched_provider():
    mock_runtime = AsyncMock(spec=AgentRuntime)
    adapter = AntigravityProviderAdapter(runtime=mock_runtime)
    request = ModelExecutionRequest(
        project_id="PROJ-1",
        graph_version=1,
        run_id="RUN-1",
        selected_provider="ollama",  # Mismatch
        selected_model="qwen2.5-coder:7b",
        category="CODE_GENERATION",
        risk_level="HIGH_RISK",
        prompt_text="Write code",
    )

    with pytest.raises(ProviderMismatchError):
        await adapter.execute(request)


# -----------------------------------------------------------------------------
# 2. Local Ollama & OpenAI-Compatible Adapter Tests
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_ollama_availability_detection():
    adapter = OllamaProviderAdapter(is_available=False)
    health = await adapter.check_health()
    assert health.is_available is False

    request = ModelExecutionRequest(
        project_id="PROJ-1",
        graph_version=1,
        run_id="RUN-1",
        selected_provider="ollama",
        selected_model="qwen2.5-coder:7b",
        category="LOG_COMPRESSION",
        risk_level="LOW_RISK",
        prompt_text="Compress logs",
    )

    with pytest.raises(ProviderUnavailableError):
        await adapter.execute(request)

    # When available
    adapter.set_available(True)
    health2 = await adapter.check_health()
    assert health2.is_available is True
    res = await adapter.execute(request)
    assert res.is_success is True
    assert res.provider == "ollama"


@pytest.mark.asyncio
async def test_secret_redaction_prevents_credential_leakage():
    mock_runtime = AsyncMock(spec=AgentRuntime)
    mock_runtime.execute_task = AsyncMock(
        return_value=AgentExecutionResult(
            status=RuntimeStatus.COMPLETED,
            text_output="Sensitive key: AIzaSyD987654321012345678901234567890 and sk-ant-api03-abcdef12345678901234",
            total_tokens=100,
        )
    )

    adapter = AntigravityProviderAdapter(runtime=mock_runtime)
    request = ModelExecutionRequest(
        project_id="PROJ-1",
        graph_version=1,
        run_id="RUN-1",
        selected_provider="antigravity",
        selected_model="primary-sdk",
        category="CODE_GENERATION",
        risk_level="HIGH_RISK",
        prompt_text="Inspect secrets",
    )

    res = await adapter.execute(request)
    assert "AIzaSyD987654321012345678901234567890" not in res.text_output
    assert "[REDACTED_API_KEY]" in res.text_output


# -----------------------------------------------------------------------------
# 3. VerifiedModelExecutor End-to-End Orchestration Tests
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_executor_successful_dispatch_commits_reservation(repo, project_setup):
    p, g, tasks = project_setup
    guard = BudgetGuard(repo)
    registry = ProviderRuntimeRegistry()

    mock_adapter = MockProviderRuntimeAdapter(
        provider_name="antigravity",
        is_healthy=True,
        mock_output="def quicksort(): pass",
        simulated_input_tokens=120,
        simulated_output_tokens=40,
    )
    registry.register_adapter(mock_adapter)

    executor = VerifiedModelExecutor(budget_guard=guard, provider_registry=registry)

    request = ModelExecutionRequest(
        project_id=p.id,
        graph_version=1,
        run_id="RUN-EXEC-1",
        selected_provider="antigravity",
        selected_model="primary-sdk",
        category="CODE_GENERATION",
        risk_level="HIGH_RISK",
        prompt_text="Write quicksort function",
        task_id=tasks[0].id,
    )

    res = await executor.execute_request(request)
    assert res.is_success is True
    assert res.text_output == "def quicksort(): pass"

    # Verify invocation persisted and reservation COMMITTED
    invocations = repo.get_model_invocations_for_project(p.id)
    assert len(invocations) == 1
    assert invocations[0].provider == "antigravity"
    assert invocations[0].task_id == tasks[0].id

    reservation = repo.get_budget_reservation(invocations[0].reservation_id)
    assert reservation is not None
    assert reservation.status == BudgetReservationStatus.COMMITTED
    assert reservation.invocation_id == invocations[0].id


@pytest.mark.asyncio
async def test_executor_confirmed_non_dispatch_releases_reservation(repo, project_setup):
    p, g, tasks = project_setup
    guard = BudgetGuard(repo)
    registry = ProviderRuntimeRegistry()

    # Provider not registered in registry -> ProviderUnavailableError
    executor = VerifiedModelExecutor(budget_guard=guard, provider_registry=registry)

    request = ModelExecutionRequest(
        project_id=p.id,
        graph_version=1,
        run_id="RUN-FAIL-1",
        selected_provider="antigravity",
        selected_model="primary-sdk",
        category="CODE_GENERATION",
        risk_level="HIGH_RISK",
        prompt_text="Write code",
        task_id=tasks[0].id,
    )

    with pytest.raises(ProviderUnavailableError):
        await executor.execute_request(request)

    # Budget pending reserved spend must be 0 (reservation RELEASED)
    assert repo.get_project_pending_reserved_spend(p.id) == 0.0


@pytest.mark.asyncio
async def test_executor_ambiguous_crash_retains_reconciliation_required(repo, project_setup):
    p, g, tasks = project_setup
    guard = BudgetGuard(repo)
    registry = ProviderRuntimeRegistry()

    mock_adapter = MockProviderRuntimeAdapter(
        provider_name="antigravity",
        fail_with_error=ProviderTimeoutError("Socket closed without response"),
    )
    registry.register_adapter(mock_adapter)

    executor = VerifiedModelExecutor(budget_guard=guard, provider_registry=registry)

    request = ModelExecutionRequest(
        project_id=p.id,
        graph_version=1,
        run_id="RUN-TIMEOUT-1",
        selected_provider="antigravity",
        selected_model="primary-sdk",
        category="CODE_GENERATION",
        risk_level="HIGH_RISK",
        prompt_text="Long running task",
        task_id=tasks[0].id,
    )

    with pytest.raises(ProviderTimeoutError):
        await executor.execute_request(request)

    # Ambiguous outcome must retain reserved spend in RECONCILIATION_REQUIRED
    pending_spend = repo.get_project_pending_reserved_spend(p.id)
    assert pending_spend > 0.0


@pytest.mark.asyncio
async def test_executor_taskless_system_invocation_requires_explicit_purpose(repo, project_setup):
    p, g, tasks = project_setup
    guard = BudgetGuard(repo)
    registry = ProviderRuntimeRegistry()
    executor = VerifiedModelExecutor(budget_guard=guard, provider_registry=registry)

    # Empty category on taskless request must fail closed
    request = ModelExecutionRequest(
        project_id=p.id,
        graph_version=1,
        run_id="RUN-SYS",
        selected_provider="antigravity",
        selected_model="primary-sdk",
        category="",
        risk_level="HIGH_RISK",
        prompt_text="System planning",
        task_id=None,
    )

    with pytest.raises(TasklessInvocationPurposeError):
        await executor.execute_request(request)


@pytest.mark.asyncio
async def test_openai_compatible_adapter_execution():
    adapter = OpenAICompatibleProviderAdapter(provider_name="anthropic", is_healthy=True)
    health = await adapter.check_health()
    assert health.is_available is True

    request = ModelExecutionRequest(
        project_id="P1",
        graph_version=1,
        run_id="R1",
        selected_provider="anthropic",
        selected_model="claude-3-5-sonnet",
        category="DIAGNOSTIC_ANALYSIS",
        risk_level="MEDIUM_RISK",
        prompt_text="Analyze failure logs with key sk-ant-secret1234567890",
    )

    res = await adapter.execute(request)
    assert res.is_success is True
    assert res.provider == "anthropic"
    assert "sk-ant-secret1234567890" not in res.text_output

    # When unhealthy
    unhealthy_adapter = OpenAICompatibleProviderAdapter(provider_name="anthropic", is_healthy=False)
    with pytest.raises(ProviderUnavailableError):
        await unhealthy_adapter.execute(request)

    # Provider mismatch
    with pytest.raises(ProviderMismatchError):
        await adapter.execute(
            ModelExecutionRequest(
                project_id="P1",
                graph_version=1,
                run_id="R1",
                selected_provider="google",
                selected_model="gemini-1.5-flash",
                category="LOG_COMPRESSION",
                risk_level="LOW_RISK",
                prompt_text="Test",
            )
        )


@pytest.mark.asyncio
async def test_provider_registry_methods():
    registry = ProviderRuntimeRegistry()
    assert registry.has_adapter("antigravity") is False

    mock_adapter = MockProviderRuntimeAdapter(provider_name="antigravity")
    registry.register_adapter(mock_adapter)
    assert registry.has_adapter("antigravity") is True
    assert registry.get_adapter("antigravity") == mock_adapter

    with pytest.raises(ProviderUnavailableError):
        registry.get_adapter("non_existent_provider")


@pytest.mark.asyncio
async def test_antigravity_adapter_generic_exception():
    mock_runtime = AsyncMock(spec=AgentRuntime)
    mock_runtime.execute_task = AsyncMock(side_effect=RuntimeError("Subprocess socket killed"))

    adapter = AntigravityProviderAdapter(runtime=mock_runtime)
    request = ModelExecutionRequest(
        project_id="PROJ-1",
        graph_version=1,
        run_id="RUN-1",
        selected_provider="antigravity",
        selected_model="primary-sdk",
        category="CODE_GENERATION",
        risk_level="HIGH_RISK",
        prompt_text="Write code",
    )

    with pytest.raises(ProviderExecutionError):
        await adapter.execute(request)


@pytest.mark.asyncio
async def test_executor_pre_dispatch_mismatch_releases_reservation(repo, project_setup):
    p, g, tasks = project_setup
    guard = BudgetGuard(repo)
    registry = ProviderRuntimeRegistry()

    # Register an adapter with a mismatched name
    mock_adapter = MockProviderRuntimeAdapter(provider_name="mock_different")
    registry._adapters["antigravity"] = mock_adapter  # Register under antigravity key but provider_name is mock_different

    executor = VerifiedModelExecutor(budget_guard=guard, provider_registry=registry)

    request = ModelExecutionRequest(
        project_id=p.id,
        graph_version=1,
        run_id="RUN-MISMATCH",
        selected_provider="antigravity",
        selected_model="primary-sdk",
        category="CODE_GENERATION",
        risk_level="HIGH_RISK",
        prompt_text="Code prompt",
        task_id=tasks[0].id,
    )

    with pytest.raises(ProviderMismatchError):
        await executor.execute_request(request)

    # Reservation released cleanly on pre-dispatch error
    assert repo.get_project_pending_reserved_spend(p.id) == 0.0


def test_model_execution_result_to_dict():
    res = ModelExecutionResult(
        provider="antigravity",
        model="primary-sdk",
        category="CODE_GENERATION",
        text_output="hello",
        input_tokens=10,
        output_tokens=5,
    )
    d = res.to_dict()
    assert d["provider"] == "antigravity"
    assert d["input_tokens"] == 10
    assert d["output_tokens"] == 5

