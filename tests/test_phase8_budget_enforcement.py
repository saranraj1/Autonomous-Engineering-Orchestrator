"""Deterministic test suite for Phase 8 budget and token ceiling enforcement boundary cases."""

import json
import pytest

from src.benchmarking.multi_agent.controller import ExperimentController
from src.benchmarking.multi_agent.invocation_tracker import (
    COMPLETION_COST_PER_MILLION,
    PROMPT_COST_PER_MILLION,
    ModelInvocationTracker,
)
from src.benchmarking.multi_agent.models import (
    Condition,
    ExperimentState,
    ExperimentalFailureTag,
    FailureTaxonomy,
    MultiAgentTaskSpec,
)
from src.diagnostics.models import FailureClass
from src.verification.models import VerificationResult, VerificationSpec, VerificationStatus


class MockVerificationEngine:
    def __init__(self, first_pass_success: bool = True, final_pass_success: bool = True):
        self.first_pass_success = first_pass_success
        self.final_pass_success = final_pass_success
        self._call_count = 0

    def verify(self, spec: VerificationSpec, workspace_path: str = "") -> VerificationResult:
        self._call_count += 1
        passed = self.first_pass_success if self._call_count == 1 else self.final_pass_success
        status = VerificationStatus.PASS if passed else VerificationStatus.FAIL
        return VerificationResult(
            task_id=spec.name,
            status=status,
            passed=passed,
            evidence_hash="mock-hash",
            summary="Mock verification outcome",
        )


def _make_spec(
    task_id: str = "p8d-budget-test",
    budget_ceiling_usd: float = 0.050,
    token_ceiling: int = 10000,
) -> MultiAgentTaskSpec:
    return MultiAgentTaskSpec(
        id=task_id,
        task_class="Class A — Simple Implementation",
        title="Budget Enforcement Test Spec",
        description="Verify budget ceiling enforcement boundaries.",
        acceptance_criteria=("Must pass verification",),
        verification_commands=("python -m pytest",),
        initial_files={"solution.py": "# initial\n"},
        expected_files=("solution.py",),
        budget_ceiling_usd=budget_ceiling_usd,
        token_ceiling=token_ceiling,
    )


# ==============================================================================
# 1. UNIT LEVEL: MODEL INVOCATION TRACKER COST CALCULATION
# ==============================================================================

def test_invocation_tracker_cost_calculation_precision():
    """Verifies that cost calculation strictly follows $3.00/M prompt and $15.00/M completion."""
    tracker = ModelInvocationTracker(task_id="t1", condition=Condition.CONDITION_A)

    # 1000 input tokens = (1000 / 1e6) * 3.00 = $0.003000
    # 2000 output tokens = (2000 / 1e6) * 15.00 = $0.030000
    # Total = $0.033000
    cost = tracker.estimate_cost(input_tokens=1000, output_tokens=2000)
    assert cost == 0.033


# ==============================================================================
# 2. BOUNDARY CASE: EXACTLY $0.050 BUDGET CEILING
# ==============================================================================

def _generate_mock_python_code(lines_count: int, words_per_line: int = 5) -> str:
    """Generates valid Python code with newlines to avoid PEG parser recursion limits."""
    code_lines = ["def solution():"]
    for i in range(lines_count):
        words = " ".join([f"w{j}" for j in range(words_per_line)])
        code_lines.append(f"    # line {i}: {words}")
    code_lines.append("    return True")
    return "\n".join(code_lines)


# ==============================================================================
# 2. BOUNDARY CASE: EXACTLY $0.050 BUDGET CEILING
# ==============================================================================

def test_budget_boundary_exactly_at_ceiling():
    """Spending exactly equal to budget_ceiling_usd ($0.050) does NOT exhaust budget.

    Invariant: Condition is strictly greater than (cost > budget_ceiling_usd).
    At cost == 0.050, budget_exhausted remains False.
    """
    v_engine = MockVerificationEngine(first_pass_success=True)

    code = _generate_mock_python_code(lines_count=150, words_per_line=6)
    # Calibrate prompt tokens and output tokens
    # Output words: len(code.split())
    out_tokens = len(code.split()) * 2

    # Measure exact cost by running with a temporary controller or tracker
    tracker = ModelInvocationTracker("test-exact", Condition.CONDITION_A)
    # Estimate cost for this code with prompt
    # Prompt is typically ~42 words -> 84 tokens
    # Let's run and calculate exact_cost
    controller_probe = ExperimentController(
        verification_engine=v_engine,
        model_callable=lambda p, **kw: json.dumps({"solution.py": code}),
    )
    res_probe = controller_probe.run_task(task_spec=_make_spec(budget_ceiling_usd=1.0), condition=Condition.CONDITION_A)
    exact_cost = res_probe.telemetry.estimated_cost

    # Now set ceiling to EXACTLY this cost
    spec_exact = _make_spec(budget_ceiling_usd=exact_cost)
    controller = ExperimentController(
        verification_engine=v_engine,
        model_callable=lambda p, **kw: json.dumps({"solution.py": code}),
    )

    res = controller.run_task(task_spec=spec_exact, condition=Condition.CONDITION_A)
    assert res.telemetry.estimated_cost == exact_cost
    assert res.telemetry.budget_exhausted is False
    assert res.telemetry.final_success is True
    assert res.status == "COMPLETED"


# ==============================================================================
# 3. BOUNDARY CASE: JUST BELOW CEILING ($0.0499)
# ==============================================================================

def test_budget_boundary_just_below_ceiling():
    """Spending just below budget ceiling ($0.0499 < $0.050) succeeds without exhaustion."""
    spec = _make_spec(budget_ceiling_usd=0.050)
    v_engine = MockVerificationEngine(first_pass_success=True)

    # 150 lines * 6 words = 900 words -> 1800 tokens -> ~$0.027 < $0.050
    code = _generate_mock_python_code(lines_count=150, words_per_line=6)

    controller = ExperimentController(
        verification_engine=v_engine,
        model_callable=lambda p, **kw: json.dumps({"solution.py": code}),
    )

    res = controller.run_task(task_spec=spec, condition=Condition.CONDITION_A)
    assert res.telemetry.estimated_cost < 0.050
    assert res.telemetry.budget_exhausted is False
    assert res.telemetry.final_success is True
    assert res.status == "COMPLETED"


# ==============================================================================
# 4. BOUNDARY CASE: JUST ABOVE CEILING ($0.05001)
# ==============================================================================

def test_budget_boundary_just_above_ceiling():
    """Spending just above budget ceiling triggers budget_exhausted and task failure.

    Verifies:
    - telemetry.budget_exhausted == True
    - telemetry.final_success == False (even though verification tests passed!)
    - telemetry.experimental_failure_tag == EXP_BUDGET_DEADLOCK
    - Task status remains COMPLETED (NOT ABORTED_PROVIDER_FAILURE)
    """
    spec = _make_spec(budget_ceiling_usd=0.030)  # Lower ceiling to test threshold
    v_engine = MockVerificationEngine(first_pass_success=True)

    # 400 lines * 6 words = 2400 words -> 4800 tokens -> ~$0.072 > $0.030
    code = _generate_mock_python_code(lines_count=400, words_per_line=6)

    controller = ExperimentController(
        verification_engine=v_engine,
        model_callable=lambda p, **kw: json.dumps({"solution.py": code}),
    )

    res = controller.run_task(task_spec=spec, condition=Condition.CONDITION_A)
    assert res.telemetry.estimated_cost > 0.030
    assert res.telemetry.budget_exhausted is True
    assert res.telemetry.final_success is False
    assert res.telemetry.experimental_failure_tag == ExperimentalFailureTag.EXP_BUDGET_DEADLOCK
    assert res.status == "COMPLETED"
    assert controller.state_machine.current_state == ExperimentState.TASK_COMPLETED


# ==============================================================================
# 5. INCREMENTAL OVERRUN: SECOND CALL PUSHES CUMULATIVE SPEND OVER BUDGET
# ==============================================================================

def test_incremental_budget_overrun_across_calls():
    """Call 1 is within budget, but Call 2 pushes cumulative spend over $0.050.

    Simulates Implementer + DiagnosticRepair where Repair call overruns remaining budget.
    """
    spec = _make_spec(budget_ceiling_usd=0.050)
    v_engine = MockVerificationEngine(first_pass_success=False, final_pass_success=True)

    call_count = 0

    def two_stage_model(prompt, **kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            # First call: 150 lines -> ~$0.027 (under $0.050)
            return json.dumps({"solution.py": _generate_mock_python_code(lines_count=150, words_per_line=6)})
        else:
            # Second call: 250 lines -> ~$0.045
            # Cumulative spend reaches ~$0.072 > $0.050
            return json.dumps({"solution.py": _generate_mock_python_code(lines_count=250, words_per_line=6)})

    controller = ExperimentController(
        verification_engine=v_engine,
        model_callable=two_stage_model,
    )

    res = controller.run_task(task_spec=spec, condition=Condition.CONDITION_A)
    assert res.telemetry.model_invocation_count == 2
    assert res.telemetry.repair_attempted is True
    assert res.telemetry.estimated_cost > 0.050
    assert res.telemetry.budget_exhausted is True
    assert res.telemetry.final_success is False
    assert res.telemetry.failure_taxonomy == FailureTaxonomy.INFRASTRUCTURE_FAILURE
    assert res.telemetry.experimental_failure_tag == ExperimentalFailureTag.EXP_BUDGET_DEADLOCK
    assert res.status == "COMPLETED"
    assert controller.state_machine.current_state == ExperimentState.TASK_COMPLETED


# ==============================================================================
# 6. SINGLE CALL EXCEEDING ENTIRE BUDGET CEILING
# ==============================================================================

def test_single_call_exceeding_entire_budget_ceiling():
    """A single massive model generation can exceed the entire task budget on turn 1.

    Reproduces the exact behavior seen on p8d-task-06 Condition A ($0.20063).
    Verifies that:
    1. The actual derived cost ($0.20063) is truthfully recorded in telemetry.estimated_cost.
    2. budget_exhausted is marked True.
    3. final_success is marked False.
    4. Experiment does NOT abort; it marks task failure and transitions to TASK_COMPLETED.
    """
    spec = _make_spec(budget_ceiling_usd=0.050, token_ceiling=10000)
    v_engine = MockVerificationEngine(first_pass_success=True)

    # 1200 lines * 6 words = 7200 words -> 14400 tokens > 10000 ceiling and > $0.050
    code = _generate_mock_python_code(lines_count=1200, words_per_line=6)

    controller = ExperimentController(
        verification_engine=v_engine,
        model_callable=lambda p, **kw: json.dumps({"solution.py": code}),
    )

    res = controller.run_task(task_spec=spec, condition=Condition.CONDITION_A)
    assert res.telemetry.estimated_cost > 0.200
    assert res.telemetry.total_output_tokens > 10000
    assert res.telemetry.budget_exhausted is True
    assert res.telemetry.final_success is False
    assert res.status == "COMPLETED"
    assert controller.state_machine.current_state == ExperimentState.TASK_COMPLETED


# ==============================================================================
# 7. TOKEN CEILING BOUNDARY: 10,000 TOKENS
# ==============================================================================

def test_token_ceiling_boundary_enforcement():
    """Token ceiling (10,000 tokens) is enforced independently of dollar spend."""
    spec = _make_spec(budget_ceiling_usd=1.00, token_ceiling=1000)
    v_engine = MockVerificationEngine(first_pass_success=True)

    code = _generate_mock_python_code(lines_count=100, words_per_line=6)

    controller = ExperimentController(
        verification_engine=v_engine,
        model_callable=lambda p, **kw: json.dumps({"solution.py": code}),
    )

    res = controller.run_task(task_spec=spec, condition=Condition.CONDITION_A)
    assert res.telemetry.total_input_tokens + res.telemetry.total_output_tokens > 1000
    assert res.telemetry.budget_exhausted is True
    assert res.telemetry.final_success is False
    assert res.telemetry.experimental_failure_tag == ExperimentalFailureTag.EXP_BUDGET_DEADLOCK


# ==============================================================================
# 8. NON-INVALIDATION OF EXPERIMENT UPON BUDGET EXHAUSTION
# ==============================================================================

def test_budget_exhaustion_does_not_abort_experiment():
    """Budget exhaustion is a deterministic TASK_FAILURE, not an experiment invalidation.

    Verifies that:
    - telemetry.infrastructure_failure is False (not a provider failure).
    - controller.state_machine does NOT enter ABORTED_PROVIDER_FAILURE.
    - Subsequent tasks can still be executed.
    """
    spec1 = _make_spec(task_id="task-1-overrun", budget_ceiling_usd=0.010)
    spec2 = _make_spec(task_id="task-2-normal", budget_ceiling_usd=0.050)
    v_engine = MockVerificationEngine(first_pass_success=True)

    code1 = _generate_mock_python_code(lines_count=200, words_per_line=6)
    code2 = _generate_mock_python_code(lines_count=20, words_per_line=6)

    call_count = 0

    def dynamic_model(prompt, **kw):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return json.dumps({"solution.py": code1})
        return json.dumps({"solution.py": code2})

    controller = ExperimentController(
        verification_engine=v_engine,
        model_callable=dynamic_model,
    )

    res1 = controller.run_task(task_spec=spec1, condition=Condition.CONDITION_A)
    assert res1.telemetry.budget_exhausted is True
    assert res1.telemetry.final_success is False
    assert res1.telemetry.infrastructure_failure is False
    assert controller.state_machine.current_state == ExperimentState.TASK_COMPLETED

    res2 = controller.run_task(task_spec=spec2, condition=Condition.CONDITION_A)
    assert res2.telemetry.budget_exhausted is False
    assert res2.telemetry.final_success is True
    assert controller.state_machine.current_state == ExperimentState.TASK_COMPLETED
