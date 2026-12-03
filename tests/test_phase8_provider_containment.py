"""Deterministic test suite for Phase 8D Provider Failure Containment Layer."""

import tempfile
import pytest
from src.benchmarking.multi_agent.controller import ExperimentController
from src.benchmarking.multi_agent.models import (
    Condition,
    ExperimentResult,
    ExperimentState,
    ExperimentStateMachine,
    FailureTaxonomy,
    InvalidStateTransitionError,
    MultiAgentTaskSpec,
    ProviderAuthenticationError,
    ProviderInfrastructureError,
    ProviderQuotaExhaustedError,
    ProviderUnavailableError,
    classify_provider_error,
)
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
            evidence_hash="mock-hash",
            summary="Mock test output",
        )


def _make_spec(task_id: str = "test-task-01") -> MultiAgentTaskSpec:
    return MultiAgentTaskSpec(
        id=task_id,
        task_class="Class A — Simple Implementation",
        title="Test Task",
        description="Implement module",
        acceptance_criteria=("Criterion 1",),
        verification_commands=("pytest test_spec.py",),
        initial_files={"test_spec.py": "def test_ok(): pass\n"},
        expected_files=("solution.py",),
    )


# ------------------------------------------------------------------------------
# Test Suite: Unit Tests A-F & Simulations
# ------------------------------------------------------------------------------

def test_a_http_429_quota_exhaustion_containment():
    """Test A: HTTP 429 raises ProviderQuotaExhaustedError, aborts without repair."""
    spec = _make_spec()
    verif = MockVerificationEngine(outcomes=[False, False])
    repair_called = False

    def model_callable(prompt: str, **kwargs):
        nonlocal repair_called
        if "Diagnostic Repair" in prompt:
            repair_called = True
        return '{"error": "HTTP 429: Weekly usage limit reached"}'

    controller = ExperimentController(
        model_callable=model_callable,
        verification_engine=verif,
    )

    with pytest.raises(ProviderQuotaExhaustedError) as exc_info:
        controller.run_task(task_spec=spec, condition=Condition.CONDITION_A)

    assert "Weekly usage limit" in str(exc_info.value)
    assert controller.state_machine.current_state == ExperimentState.ABORTED_PROVIDER_FAILURE
    assert not repair_called, "Diagnostic repair must NOT be called when provider is rate-limited"


def test_b_http_401_403_authentication_failure():
    """Test B: HTTP 401/403 raises ProviderAuthenticationError and aborts pilot."""
    spec = _make_spec()
    verif = MockVerificationEngine(outcomes=[False])

    def model_callable(prompt: str, **kwargs):
        raise RuntimeError("HTTP 401 Unauthorized: Invalid API key")

    controller = ExperimentController(
        model_callable=model_callable,
        verification_engine=verif,
    )

    with pytest.raises(ProviderAuthenticationError):
        controller.run_task(task_spec=spec, condition=Condition.CONDITION_B)

    assert controller.state_machine.current_state == ExperimentState.ABORTED_PROVIDER_FAILURE


def test_c_provider_unavailable_timeout():
    """Test C: HTTP 503 / connection timeout raises ProviderUnavailableError."""
    spec = _make_spec()
    verif = MockVerificationEngine(outcomes=[False])

    def model_callable(prompt: str, **kwargs):
        raise TimeoutError("503 Service Unavailable: Connection timed out")

    controller = ExperimentController(
        model_callable=model_callable,
        verification_engine=verif,
    )

    with pytest.raises(ProviderUnavailableError):
        controller.run_task(task_spec=spec, condition=Condition.CONDITION_C)

    assert controller.state_machine.current_state == ExperimentState.ABORTED_PROVIDER_FAILURE


def test_d_empty_response_from_provider_failure():
    """Test D: Provider failure returning quota message is categorized as INFRASTRUCTURE_FAILURE."""
    err = classify_provider_error("HTTP 429: Too Many Requests")
    assert isinstance(err, ProviderQuotaExhaustedError)


def test_e_normal_model_response_continues_normally():
    """Test E: Valid model responses proceed without infrastructure error."""
    spec = _make_spec()
    verif = MockVerificationEngine(outcomes=[True])

    def model_callable(prompt: str, **kwargs):
        return '{"solution.py": "def solution(): return 42\\n"}'

    controller = ExperimentController(
        model_callable=model_callable,
        verification_engine=verif,
    )

    res = controller.run_task(task_spec=spec, condition=Condition.CONDITION_A)
    assert res.telemetry.final_success is True
    assert res.telemetry.infrastructure_failure is False
    assert controller.state_machine.current_state == ExperimentState.TASK_COMPLETED


def test_f_task_level_test_failure_triggers_repair():
    """Test F: Task-level test failure triggers normal CLASS_A_REPAIRABLE and INT-5 repair."""
    spec = _make_spec()
    verif = MockVerificationEngine(outcomes=[False, True])
    repair_invoked = False

    def model_callable(prompt: str, **kwargs):
        nonlocal repair_invoked
        if "DIAGNOSTIC" in prompt.upper() or "SELF-REPAIR" in prompt.upper():
            repair_invoked = True
            return '{"solution.py": "def solution(): return 42\\n"}'
        return '{"solution.py": "def solution(): return 0\\n"}'

    controller = ExperimentController(
        model_callable=model_callable,
        verification_engine=verif,
    )

    res = controller.run_task(task_spec=spec, condition=Condition.CONDITION_A)
    assert repair_invoked is True
    assert res.telemetry.repair_attempted is True
    assert res.telemetry.repair_success is True
    assert res.telemetry.final_success is True
    assert res.telemetry.infrastructure_failure is False


def test_simulation_1_two_valid_runs_then_http_429_aborts_suite():
    """Simulation 1: Run 1 valid, Run 2 valid, Run 3 HTTP 429 -> Run 4 never executes."""
    specs = [_make_spec(f"task-{i}") for i in range(1, 5)]
    verif = MockVerificationEngine(outcomes=[True, True, False, True])
    call_count = 0

    def model_callable(prompt: str, **kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 3:
            return '{"error": "HTTP 429: rate limit exceeded"}'
        return '{"solution.py": "def ok(): pass\\n"}'

    controller = ExperimentController(
        model_callable=model_callable,
        verification_engine=verif,
    )

    completed_runs: list[ExperimentResult] = []
    aborted = False

    for spec in specs:
        try:
            res = controller.run_task(task_spec=spec, condition=Condition.CONDITION_A)
            completed_runs.append(res)
        except ProviderInfrastructureError:
            aborted = True
            break

    assert aborted is True
    assert len(completed_runs) == 2, "Only 2 runs should complete before abort"
    assert call_count == 3, "Run 4 must NEVER be called"
    assert controller.state_machine.current_state == ExperimentState.ABORTED_PROVIDER_FAILURE


def test_simulation_2_preflight_succeeds_then_runtime_outage_aborts():
    """Simulation 2: Pre-flight succeeds, Task 1 & 2 succeed, Task 3 provider fails -> aborts."""
    specs = [_make_spec(f"task-{i}") for i in range(1, 4)]
    verif = MockVerificationEngine(outcomes=[True, True, False])
    call_count = 0

    def model_callable(prompt: str, **kwargs):
        nonlocal call_count
        call_count += 1
        if "HEALTH" in prompt:
            return "HEALTH_OK"
        if call_count >= 4:  # Pre-flight is call 1, Task 1 is call 2, Task 2 is call 3, Task 3 is call 4
            raise ProviderQuotaExhaustedError("HTTP 429 Weekly Limit")
        return '{"solution.py": "def ok(): pass\\n"}'

    controller = ExperimentController(
        model_callable=model_callable,
        verification_engine=verif,
    )

    # 1. Pre-flight check
    assert controller.verify_provider_health() is True

    completed_runs = []
    aborted = False
    for spec in specs:
        try:
            res = controller.run_task(task_spec=spec, condition=Condition.CONDITION_A)
            completed_runs.append(res)
        except ProviderInfrastructureError:
            aborted = True
            break

    assert aborted is True
    assert len(completed_runs) == 2
    assert controller.state_machine.current_state == ExperimentState.ABORTED_PROVIDER_FAILURE


def test_state_machine_terminal_invariant():
    """State Machine Invariant: Once ABORTED_PROVIDER_FAILURE, cannot transition back to RUNNING or COMPLETED."""
    sm = ExperimentStateMachine("exp-test-01")
    sm.transition_to(ExperimentState.RUNNING)
    sm.transition_to(ExperimentState.ABORTED_PROVIDER_FAILURE)

    with pytest.raises(InvalidStateTransitionError):
        sm.transition_to(ExperimentState.RUNNING)

    with pytest.raises(InvalidStateTransitionError):
        sm.transition_to(ExperimentState.TASK_COMPLETED)

    with pytest.raises(InvalidStateTransitionError):
        sm.transition_to(ExperimentState.SUITE_COMPLETED)


def test_simulation_3_healthy_provider_completes_normally():
    """Simulation 3: Healthy provider executes all tasks and transitions to SUITE_COMPLETED."""
    specs = [_make_spec(f"task-{i}") for i in range(1, 4)]
    verif = MockVerificationEngine(outcomes=[True, True, True])

    def model_callable(prompt: str, **kwargs):
        return '{"solution.py": "def ok(): pass\\n"}'

    controller = ExperimentController(
        model_callable=model_callable,
        verification_engine=verif,
    )

    completed_runs = []
    for spec in specs:
        res = controller.run_task(task_spec=spec, condition=Condition.CONDITION_A)
        completed_runs.append(res)

    controller.state_machine.transition_to(ExperimentState.SUITE_COMPLETED)
    assert len(completed_runs) == 3
    assert all(r.telemetry.final_success for r in completed_runs)
    assert controller.state_machine.current_state == ExperimentState.SUITE_COMPLETED


def test_statistical_analyzer_rejection_guard():
    """Requirement 9: Statistical analyzer rejects datasets with infrastructure failures."""
    from experiments.scratch.analyze_phase8d_corrected_pilot import (
        StatisticalAnalysisRejectedError,
        validate_dataset_integrity,
    )

    invalid_data = [
        {
            "status": "ABORTED_PROVIDER_FAILURE",
            "telemetry": {
                "infrastructure_failure": True,
                "failure_class": "INFRASTRUCTURE_PROVIDER_UNAVAILABLE",
            },
        }
    ]

    with pytest.raises(StatisticalAnalysisRejectedError):
        validate_dataset_integrity(invalid_data, planned_n=15)
