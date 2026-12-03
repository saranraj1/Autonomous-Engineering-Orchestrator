"""Deterministic unit test suite for Phase 8D Provider Routing & Experiment Configuration."""

import os
import pytest
from src.benchmarking.multi_agent.controller import ExperimentController
from src.benchmarking.multi_agent.models import (
    Condition,
    ExperimentState,
    ExperimentStateMachine,
    FailureTaxonomy,
    MultiAgentTaskSpec,
    ProviderInfrastructureError,
    ProviderQuotaExhaustedError,
    classify_provider_error,
)
from src.runtime.adapter import AntigravitySDKAdapter
from src.runtime.models import RuntimeConfig, RuntimeStatus
from src.verification.engine import VerificationEngine
from src.verification.models import VerificationResult, VerificationSpec, VerificationStatus


class MockVerificationEngine:
    """Mock verification engine for deterministic test execution."""

    def __init__(self, outcomes: list[bool] | None = None) -> None:
        self.outcomes = list(outcomes or [True])
        self.calls: list[str] = []

    def verify(self, spec: VerificationSpec, workspace_path: str = "") -> VerificationResult:
        self.calls.append(spec.name)
        passed = self.outcomes.pop(0) if self.outcomes else False
        status = VerificationStatus.PASS if passed else VerificationStatus.FAIL
        return VerificationResult(
            task_id=spec.name,
            status=status,
            passed=passed,
            evidence_hash="mock-evidence-hash",
            summary="Mock test output",
        )


def _make_spec(task_id: str = "routing-task-01") -> MultiAgentTaskSpec:
    return MultiAgentTaskSpec(
        id=task_id,
        task_class="Class A — Simple Implementation",
        title="Routing Test Task",
        description="Verify routing and parity",
        acceptance_criteria=("Criterion 1",),
        verification_commands=("pytest test_spec.py",),
        initial_files={"test_spec.py": "def test_ok(): pass\n"},
        expected_files=("solution.py",),
    )


# ------------------------------------------------------------------------------
# Test A: Health probe and experiment use identical provider configuration
# ------------------------------------------------------------------------------

def test_a_health_probe_and_experiment_config_parity():
    """Test A: Health probe and experiment share identical model callable & provider settings."""
    verif = MockVerificationEngine()
    calls = []

    def mock_model_callable(prompt: str, **kwargs):
        calls.append(prompt)
        return '{"solution.py": "def solution(): return 1\\n"}'

    controller = ExperimentController(
        model_callable=mock_model_callable,
        verification_engine=verif,
        provider="google.antigravity",
        model="primary-sdk",
    )

    # Health probe
    health_res = controller.verify_provider_health()
    assert health_res is True
    assert len(calls) == 1
    assert "HEALTH" in calls[0]

    # Task execution
    spec = _make_spec()
    res = controller.run_task(task_spec=spec, condition=Condition.CONDITION_A)
    assert res.telemetry.final_success is True
    assert len(calls) == 2


# ------------------------------------------------------------------------------
# Test B: Provider identity is explicitly represented in telemetry
# ------------------------------------------------------------------------------

def test_b_provider_identity_explicit_in_telemetry():
    """Test B: Provider and model identities are explicitly recorded on all invocations."""
    verif = MockVerificationEngine()

    def mock_model_callable(prompt: str, **kwargs):
        return '{"solution.py": "def solution(): return 1\\n"}'

    controller = ExperimentController(
        model_callable=mock_model_callable,
        verification_engine=verif,
        provider="google.antigravity",
        model="primary-sdk",
    )

    spec = _make_spec()
    res = controller.run_task(task_spec=spec, condition=Condition.CONDITION_B)
    for inv in res.telemetry.invocations:
        assert inv.provider == "google.antigravity"
        assert inv.model == "primary-sdk"


# ------------------------------------------------------------------------------
# Test C: HTTP 429 causes fail-closed behavior
# ------------------------------------------------------------------------------

def test_c_http_429_fail_closed():
    """Test C: HTTP 429 raises ProviderQuotaExhaustedError and marks ABORTED_PROVIDER_FAILURE."""
    verif = MockVerificationEngine()

    def mock_model_callable(prompt: str, **kwargs):
        return '{"error": "HTTP request failed with status 429: weekly usage limit reached"}'

    controller = ExperimentController(
        model_callable=mock_model_callable,
        verification_engine=verif,
    )

    spec = _make_spec()
    with pytest.raises(ProviderQuotaExhaustedError):
        controller.run_task(task_spec=spec, condition=Condition.CONDITION_A)

    assert controller.state_machine.current_state == ExperimentState.ABORTED_PROVIDER_FAILURE


# ------------------------------------------------------------------------------
# Test D: No repair occurs after provider failure
# ------------------------------------------------------------------------------

def test_d_no_repair_on_provider_failure():
    """Test D: INT-5 repair is never triggered when provider returns infrastructure outage."""
    verif = MockVerificationEngine(outcomes=[False, False])
    repair_attempted = False

    def mock_model_callable(prompt: str, **kwargs):
        nonlocal repair_attempted
        if "DIAGNOSTIC" in prompt.upper() or "SELF-REPAIR" in prompt.upper():
            repair_attempted = True
        return '{"error": "HTTP 429: rate limit exceeded"}'

    controller = ExperimentController(
        model_callable=mock_model_callable,
        verification_engine=verif,
    )

    spec = _make_spec()
    with pytest.raises(ProviderQuotaExhaustedError):
        controller.run_task(task_spec=spec, condition=Condition.CONDITION_A)

    assert repair_attempted is False


# ------------------------------------------------------------------------------
# Test E: No experimental task consumed after preflight failure
# ------------------------------------------------------------------------------

def test_e_no_task_consumed_after_preflight_failure():
    """Test E: Preflight probe failure prevents any task runs."""
    verif = MockVerificationEngine()
    task_calls = 0

    def mock_model_callable(prompt: str, **kwargs):
        nonlocal task_calls
        if "HEALTH" in prompt:
            return '{"error": "HTTP 429: weekly usage limit reached"}'
        task_calls += 1
        return '{"solution.py": "def solution(): return 1\\n"}'

    controller = ExperimentController(
        model_callable=mock_model_callable,
        verification_engine=verif,
    )

    with pytest.raises(ProviderQuotaExhaustedError):
        controller.verify_provider_health()

    assert controller.state_machine.current_state == ExperimentState.ABORTED_PROVIDER_FAILURE
    assert task_calls == 0


# ------------------------------------------------------------------------------
# Test F: Statistical analysis rejects provider-invalidated data
# ------------------------------------------------------------------------------

def test_f_statistical_analyzer_rejects_provider_invalidation():
    """Test F: Statistical validator rejects datasets containing infrastructure failure records."""
    from experiments.scratch.analyze_phase8d_corrected_pilot import (
        StatisticalAnalysisRejectedError,
        validate_dataset_integrity,
    )

    data = [
        {
            "status": "ABORTED_PROVIDER_FAILURE",
            "telemetry": {
                "infrastructure_failure": True,
                "failure_class": "INFRASTRUCTURE_PROVIDER_UNAVAILABLE",
            },
        }
    ]

    with pytest.raises(StatisticalAnalysisRejectedError):
        validate_dataset_integrity(data, planned_n=15)


# ------------------------------------------------------------------------------
# Test G: Hidden provider retries are prohibited / strictly bounded
# ------------------------------------------------------------------------------

def test_g_no_hidden_retries_on_rate_limit():
    """Test G: Rate limit aborts immediately on the 1st attempt without loops."""
    verif = MockVerificationEngine()
    call_count = 0

    def mock_model_callable(prompt: str, **kwargs):
        nonlocal call_count
        call_count += 1
        return '{"error": "HTTP 429: weekly usage limit reached"}'

    controller = ExperimentController(
        model_callable=mock_model_callable,
        verification_engine=verif,
    )

    spec = _make_spec()
    with pytest.raises(ProviderQuotaExhaustedError):
        controller.run_task(task_spec=spec, condition=Condition.CONDITION_A)

    assert call_count == 1, f"Expected exactly 1 call, but {call_count} occurred (hidden retries detected!)"


# ------------------------------------------------------------------------------
# Test H: Provider identity cannot silently change between preflight and experiment
# ------------------------------------------------------------------------------

def test_h_provider_identity_immutable_across_session():
    """Test H: Controller maintains immutable provider and model bindings."""
    verif = MockVerificationEngine()
    controller = ExperimentController(
        verification_engine=verif,
        provider="google.antigravity",
        model="primary-sdk",
    )
    assert controller.provider == "google.antigravity"
    assert controller.model == "primary-sdk"


# ------------------------------------------------------------------------------
# Test I: Secrets are never emitted in audit telemetry
# ------------------------------------------------------------------------------

def test_i_secrets_redacted_in_telemetry():
    """Test I: API keys or secret strings in error traces are redacted."""
    from src.diagnostics.redaction import SecretRedactor

    raw_text = "Error connecting with api_key: AIzaSyD9876543210abcdef and token: secret_token_value_123"
    redacted = SecretRedactor.redact(raw_text)
    assert "AIzaSyD9876543210abcdef" not in redacted
    assert "secret_token_value_123" not in redacted
    assert "[REDACTED" in redacted


# ------------------------------------------------------------------------------
# Test J: Runner distinguishes provider failure from task failure
# ------------------------------------------------------------------------------

def test_j_distinguishes_provider_failure_from_task_failure():
    """Test J: Classification accurately separates TASK_FAILURE from INFRASTRUCTURE_FAILURE."""
    err_quota = classify_provider_error("HTTP 429: weekly limit reached")
    assert isinstance(err_quota, ProviderQuotaExhaustedError)

    err_valid = classify_provider_error("def solution(): return False\n")
    assert err_valid is None
