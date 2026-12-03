"""Deterministic tests for the mechanically enforced Phase 8E non-inference guard."""

import os
import unittest.mock as mock
import pytest

from src.runtime.noninferential_guard import (
    NonInferentialModeViolation,
    check_noninferential_guard,
    is_noninferential_mode,
)
from src.runtime.adapter import AntigravitySDKAdapter, AntigravityCLIAdapter
from src.runtime.models import RuntimeConfig
from src.runtime.provider_adapter import AntigravityProviderAdapter
from src.runtime.provider_models import ModelExecutionRequest
from src.runtime.executor import VerifiedModelExecutor
from src.economics.budget_guard import BudgetGuard
from src.economics.meter import UsageMeter
from src.runtime.provider_adapter import ProviderRuntimeRegistry


@pytest.fixture(autouse=True)
def clean_env():
    old = os.environ.get("PHASE8E_NONINFERENTIAL")
    yield
    if old is None:
        os.environ.pop("PHASE8E_NONINFERENTIAL", None)
    else:
        os.environ["PHASE8E_NONINFERENTIAL"] = old


def test_guard_detection_truth_table():
    for active_val in ["1", "true", "TRUE", "yes", "ON"]:
        os.environ["PHASE8E_NONINFERENTIAL"] = active_val
        assert is_noninferential_mode() is True

    for inactive_val in ["0", "false", "", "no", "OFF"]:
        os.environ["PHASE8E_NONINFERENTIAL"] = inactive_val
        assert is_noninferential_mode() is False

    os.environ.pop("PHASE8E_NONINFERENTIAL", None)
    assert is_noninferential_mode() is False


def test_guard_raises_deterministic_exception_when_active():
    os.environ["PHASE8E_NONINFERENTIAL"] = "1"
    with pytest.raises(NonInferentialModeViolation) as exc_info:
        check_noninferential_guard("test_context")
    assert "NON-INFERENTIAL MODE VIOLATION" in str(exc_info.value)
    assert "test_context" in str(exc_info.value)


def test_guard_is_noop_when_inactive():
    os.environ["PHASE8E_NONINFERENTIAL"] = "0"
    # Should not raise
    check_noninferential_guard("test_context")


@pytest.mark.asyncio
async def test_sdk_adapter_execute_task_blocked_by_guard(tmp_path):
    os.environ["PHASE8E_NONINFERENTIAL"] = "1"
    config = RuntimeConfig(endpoint_type="local", model="test-model")
    adapter = AntigravitySDKAdapter(config)

    with pytest.raises(NonInferentialModeViolation) as exc_info:
        await adapter.execute_task("hello prompt", str(tmp_path))

    assert "AntigravitySDKAdapter.execute_task" in str(exc_info.value)


@pytest.mark.asyncio
async def test_cli_adapter_execute_task_blocked_by_guard(tmp_path):
    os.environ["PHASE8E_NONINFERENTIAL"] = "1"
    config = RuntimeConfig(endpoint_type="cli", model="test-model")
    adapter = AntigravityCLIAdapter(config)

    with pytest.raises(NonInferentialModeViolation) as exc_info:
        await adapter.execute_task("hello prompt", str(tmp_path))

    assert "AntigravityCLIAdapter.execute_task" in str(exc_info.value)


@pytest.mark.asyncio
async def test_provider_adapter_execute_blocked_by_guard(tmp_path):
    os.environ["PHASE8E_NONINFERENTIAL"] = "1"
    adapter = AntigravityProviderAdapter(mode="sdk")
    req = ModelExecutionRequest(
        project_id="proj-1",
        graph_version=1,
        run_id="run-1",
        risk_level="LOW",
        selected_provider="antigravity",
        selected_model="primary-sdk",
        category="code_generation",
        prompt_text="test prompt",
        workspace_path=str(tmp_path),
    )

    with pytest.raises(NonInferentialModeViolation) as exc_info:
        await adapter.execute(req)

    assert "AntigravityProviderAdapter.execute" in str(exc_info.value)


@pytest.mark.asyncio
async def test_verified_model_executor_blocked_before_reservation_or_dispatch(tmp_path):
    os.environ["PHASE8E_NONINFERENTIAL"] = "1"
    meter = UsageMeter()
    guard = mock.MagicMock(spec=BudgetGuard)
    registry = mock.MagicMock(spec=ProviderRuntimeRegistry)
    executor = VerifiedModelExecutor(budget_guard=guard, provider_registry=registry, usage_meter=meter)

    req = ModelExecutionRequest(
        project_id="proj-1",
        graph_version=1,
        run_id="run-1",
        risk_level="LOW",
        selected_provider="antigravity",
        selected_model="primary-sdk",
        category="code_generation",
        prompt_text="test prompt",
        workspace_path=str(tmp_path),
    )

    with pytest.raises(NonInferentialModeViolation) as exc_info:
        await executor.execute_request(req)

    assert "VerifiedModelExecutor.execute_request" in str(exc_info.value)
    # Zero reservation requests should have occurred
    assert guard.request_reservation.call_count == 0
    # Zero provider registry calls should have occurred
    assert registry.get_adapter.call_count == 0


@pytest.mark.asyncio
async def test_qualification_engine_completes_with_guard_active():
    os.environ["PHASE8E_NONINFERENTIAL"] = "1"
    from experiments.scratch.phase8e_authoring.build_candidates import build_candidate_01
    from experiments.scratch.phase8e_authoring.qualification.engine import QualificationEngine

    pkg = build_candidate_01()
    engine = QualificationEngine()
    record = await engine.qualify_candidate(pkg)
    assert record.experimental_eligible is True
    assert len(record.gates) == 11
    assert all(g["status"] == "PASS" for g in record.gates.values())

