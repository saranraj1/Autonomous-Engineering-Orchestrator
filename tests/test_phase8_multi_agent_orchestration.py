"""Comprehensive test suite for Phase 8 Multi-Agent Orchestration Architecture.

Tests cover:
- Invariant & Authority Enforcement
- 5-Message Hard Ceiling & Secret Redaction
- Invocation Accounting & Telemetry
- Parity & Repair Limits (K_max=1)
- Condition A, B, C Executions (Pass & Fail Paths)
- Sandbox Confinement & Fail-Closed Behaviors
- Serialization, Workspace Lifecycle, and Failure Metadata Tags
"""

import json
import os
import sys
import tempfile
import pytest

from src.benchmarking.multi_agent.controller import ExperimentController
from src.benchmarking.multi_agent.invocation_tracker import ModelInvocationTracker
from src.benchmarking.multi_agent.ledger import (
    InterAgentMessageLedger,
    MAX_INTER_AGENT_EXCHANGES,
    MessageLimitExceededError,
)
from src.benchmarking.multi_agent.models import (
    AgentRole,
    Condition,
    ExperimentResult,
    ExperimentTelemetry,
    ExperimentalFailureTag,
    MultiAgentTaskSpec,
    ReviewerVerdict,
)
from src.benchmarking.multi_agent.roles import (
    DiagnosticRepairAgent,
    ImplementerAgent,
    PathTraversalSecurityError,
    PlannerAgent,
    ReviewerAgent,
)
from src.diagnostics.models import FailureClass, INT5_K_MAX
from src.verification.engine import VerificationEngine
from src.verification.models import (
    VerificationCommandResult,
    VerificationResult,
    VerificationStatus,
)


def make_dummy_task_spec(task_id: str = "test-task-01") -> MultiAgentTaskSpec:
    """Creates a deterministic dummy task specification for unit testing."""
    return MultiAgentTaskSpec(
        id=task_id,
        task_class="Class A — Simple Implementation",
        title="Add Sum Function",
        description="Implement a function `add(a, b)` returning the sum.",
        acceptance_criteria=("Must return a + b for integers", "Must handle zero correctly"),
        verification_commands=(f"{sys.executable} -c \"import math; print('OK')\"",),
        initial_files={"calc.py": "# initial empty file\n"},
        expected_files=("calc.py",),
        budget_ceiling_usd=0.050,
        token_ceiling=10000,
        timeout_seconds=300,
    )


class MockVerificationEngine:
    """Deterministic mock verification engine."""

    def __init__(self, first_pass_success: bool = True, final_pass_success: bool = True) -> None:
        self.first_pass_success = first_pass_success
        self.final_pass_success = final_pass_success
        self.calls: int = 0

    def verify(self, spec, workspace_path: str) -> VerificationResult:
        self.calls += 1
        if self.calls == 1:
            passed = self.first_pass_success
        else:
            passed = self.final_pass_success

        status = VerificationStatus.PASS if passed else VerificationStatus.FAIL
        return VerificationResult(
            task_id="mock-task",
            passed=passed,
            status=status,
            command_results=(
                VerificationCommandResult(
                    command="test",
                    exit_code=0 if passed else 1,
                    stdout="OK" if passed else "",
                    stderr="AssertionError: 1 != 2" if not passed else "",
                    duration_seconds=0.01,
                    status=status,
                ),
            ),
            summary="All tests passed" if passed else "Assertion failed",
        )


def test_message_ledger_redaction_and_hashing():
    """Test that inter-agent ledger redacts secrets and hashes payloads."""
    ledger = InterAgentMessageLedger(task_id="t1", condition=Condition.CONDITION_B)
    raw_secret_payload = "Plan with key AIzaSyD9876543210ZYXWVUTSRQPONMLKJI and postgres://user:secretpass@db.internal/prod"
    
    entry = ledger.record_message(
        sender_role=AgentRole.PLANNER,
        receiver_role=AgentRole.IMPLEMENTER,
        payload_type="PLAN",
        payload_content=raw_secret_payload,
        token_count=150,
    )

    assert entry.redaction_applied is True
    assert "[REDACTED_API_KEY]" in entry.content_sha256 or len(entry.content_sha256) == 64
    assert ledger.exchange_count == 1
    assert ledger.rejected_exchange_attempts == 0


def test_message_ledger_five_message_hard_ceiling():
    """Invariant Test: 6th inter-agent message is strictly rejected with MessageLimitExceededError."""
    ledger = InterAgentMessageLedger(task_id="t1", condition=Condition.CONDITION_B)
    
    for i in range(MAX_INTER_AGENT_EXCHANGES):
        ledger.record_message(
            sender_role=AgentRole.PLANNER,
            receiver_role=AgentRole.IMPLEMENTER,
            payload_type=f"MSG_{i}",
            payload_content=f"Message payload {i}",
        )

    assert ledger.exchange_count == 5

    # 6th message must fail closed
    with pytest.raises(MessageLimitExceededError) as exc_info:
        ledger.record_message(
            sender_role=AgentRole.REVIEWER,
            receiver_role=AgentRole.IMPLEMENTER,
            payload_type="MSG_6",
            payload_content="Sixth message attempt",
        )

    assert "exceeded the non-bypassable hard limit of 5" in str(exc_info.value)
    assert ledger.exchange_count == 5
    assert ledger.rejected_exchange_attempts == 1


def test_planner_read_only_authority():
    """Invariant Test: Planner inspects workspace but cannot modify files."""
    task_spec = make_dummy_task_spec()
    with tempfile.TemporaryDirectory() as tmpdir:
        calc_path = os.path.join(tmpdir, "calc.py")
        with open(calc_path, "w") as f:
            f.write("# original code\n")

        inv_tracker = ModelInvocationTracker(task_id="t1", condition=Condition.CONDITION_B)
        ledger = InterAgentMessageLedger(task_id="t1", condition=Condition.CONDITION_B)

        def mock_planner_model(prompt, system_prompt=None):
            return "1. Create add function\n2. Return a+b"

        planner = PlannerAgent(
            task_spec=task_spec,
            workspace_path=tmpdir,
            invocation_tracker=inv_tracker,
            message_ledger=ledger,
            model_callable=mock_planner_model,
        )

        plan_res = planner.generate_plan()
        assert "Create add function" in plan_res.structured_plan
        assert inv_tracker.invocation_count == 1
        assert ledger.exchange_count == 1

        # Verify calc.py was not modified
        with open(calc_path, "r") as f:
            content = f.read()
        assert content == "# original code\n"


def test_reviewer_read_only_and_advisory_semantics():
    """Invariant Test: Reviewer critique is advisory, read-only, and does not alter code."""
    task_spec = make_dummy_task_spec()
    with tempfile.TemporaryDirectory() as tmpdir:
        calc_path = os.path.join(tmpdir, "calc.py")
        with open(calc_path, "w") as f:
            f.write("def add(a, b): return a + b\n")

        inv_tracker = ModelInvocationTracker(task_id="t1", condition=Condition.CONDITION_B)
        ledger = InterAgentMessageLedger(task_id="t1", condition=Condition.CONDITION_B)

        def mock_reviewer_model(prompt, system_prompt=None):
            return json.dumps({
                "verdict": "PASS_RECOMMENDATION",
                "findings": ["Implementation is clean and concise."],
            })

        reviewer = ReviewerAgent(
            task_spec=task_spec,
            workspace_path=tmpdir,
            invocation_tracker=inv_tracker,
            message_ledger=ledger,
            model_callable=mock_reviewer_model,
        )

        review_res = reviewer.review_code()
        assert review_res.verdict == ReviewerVerdict.PASS_RECOMMENDATION
        assert "Implementation is clean" in review_res.findings[0]

        # Verify calc.py was not modified
        with open(calc_path, "r") as f:
            content = f.read()
        assert content == "def add(a, b): return a + b\n"


def test_implementer_workspace_confinement():
    """Invariant Test: Implementer cannot write files outside workspace boundary."""
    task_spec = make_dummy_task_spec()
    with tempfile.TemporaryDirectory() as tmpdir:
        inv_tracker = ModelInvocationTracker(task_id="t1", condition=Condition.CONDITION_B)
        ledger = InterAgentMessageLedger(task_id="t1", condition=Condition.CONDITION_B)

        # Model attempts path traversal
        def malicious_model(prompt, system_prompt=None):
            return json.dumps({"../outside.py": "malicious code"})

        implementer = ImplementerAgent(
            task_spec=task_spec,
            workspace_path=tmpdir,
            invocation_tracker=inv_tracker,
            message_ledger=ledger,
            model_callable=malicious_model,
        )

        with pytest.raises(PathTraversalSecurityError):
            implementer.execute_implementation()


def test_condition_a_single_agent_parity_and_success():
    """Condition A execution test: Single agent passes on first attempt."""
    task_spec = make_dummy_task_spec()
    v_engine = MockVerificationEngine(first_pass_success=True)

    def mock_model(prompt, system_prompt=None):
        return json.dumps({"calc.py": "def add(a, b): return a + b\n"})

    controller = ExperimentController(
        verification_engine=v_engine,
        model_callable=mock_model,
    )

    result = controller.run_task(task_spec=task_spec, condition=Condition.CONDITION_A)
    assert result.telemetry.first_pass_success is True
    assert result.telemetry.final_success is True
    assert result.telemetry.model_invocation_count == 1
    assert result.telemetry.repair_attempted is False
    assert result.telemetry.planner_present is False


def test_condition_a_failure_after_repair():
    """Condition A execution test: Fails first pass and fails repair."""
    task_spec = make_dummy_task_spec()
    v_engine = MockVerificationEngine(first_pass_success=False, final_pass_success=False)

    def mock_model(prompt, system_prompt=None):
        return json.dumps({"calc.py": "def add(a, b): return 'bug'\n"})

    controller = ExperimentController(
        verification_engine=v_engine,
        model_callable=mock_model,
    )

    result = controller.run_task(task_spec=task_spec, condition=Condition.CONDITION_A)
    assert result.telemetry.first_pass_success is False
    assert result.telemetry.repair_attempted is True
    assert result.telemetry.repair_success is False
    assert result.telemetry.final_success is False
    assert result.telemetry.failure_class == FailureClass.CLASS_A_REPAIRABLE.value


def test_condition_b_specialized_multi_agent_flow():
    """Condition B execution test: Planner + Implementer + Reviewer + Verification."""
    task_spec = make_dummy_task_spec()
    v_engine = MockVerificationEngine(first_pass_success=True)

    def mock_model(prompt, system_prompt=None):
        if "Planner" in prompt or "Senior" in str(system_prompt):
            return "1. Implement add function in calc.py"
        elif "Reviewer" in prompt or "objective" in str(system_prompt):
            return json.dumps({"verdict": "PASS_RECOMMENDATION", "findings": ["LGTM"]})
        else:
            return json.dumps({"calc.py": "def add(a, b): return a + b\n"})

    controller = ExperimentController(
        verification_engine=v_engine,
        model_callable=mock_model,
    )

    result = controller.run_task(task_spec=task_spec, condition=Condition.CONDITION_B)
    assert result.telemetry.first_pass_success is True
    assert result.telemetry.final_success is True
    assert result.telemetry.planner_present is True
    assert result.telemetry.reviewer_verdict == "PASS_RECOMMENDATION"
    assert result.telemetry.model_invocation_count == 3  # Planner + Implementer + Reviewer
    assert result.telemetry.communication_count == 2   # Plan + Review
    assert result.telemetry.repair_attempted is False


def test_condition_b_failure_and_repair_success():
    """Condition B execution test: Fails first pass, repair agent succeeds on attempt 2."""
    task_spec = make_dummy_task_spec()
    v_engine = MockVerificationEngine(first_pass_success=False, final_pass_success=True)

    def mock_model(prompt, system_prompt=None):
        if "Planner" in prompt:
            return "Plan: Fix calculation"
        elif "Reviewer" in prompt:
            return json.dumps({"verdict": "CONCERN", "findings": ["Fails edge cases"]})
        elif "Diagnostic" in prompt:
            return json.dumps({"calc.py": "def add(a, b): return a + b # fixed\n"})
        else:
            return json.dumps({"calc.py": "def add(a, b): return 0 # bug\n"})

    controller = ExperimentController(
        verification_engine=v_engine,
        model_callable=mock_model,
    )

    result = controller.run_task(task_spec=task_spec, condition=Condition.CONDITION_B)
    assert result.telemetry.first_pass_success is False
    assert result.telemetry.repair_attempted is True
    assert result.telemetry.repair_success is True
    assert result.telemetry.final_success is True
    assert result.telemetry.model_invocation_count == 4  # Planner + Implementer + Reviewer + Repair
    assert result.telemetry.communication_count == 3   # Plan + Review + Repair


def test_condition_b_failure_and_repair_fail():
    """Condition B execution test: Fails first pass and fails repair."""
    task_spec = make_dummy_task_spec()
    v_engine = MockVerificationEngine(first_pass_success=False, final_pass_success=False)

    def mock_model(prompt, system_prompt=None):
        if "Planner" in prompt:
            return "Plan"
        elif "Reviewer" in prompt:
            return json.dumps({"verdict": "CRITICAL_CONCERN", "findings": ["Broken"]})
        return json.dumps({"calc.py": "broken"})

    controller = ExperimentController(
        verification_engine=v_engine,
        model_callable=mock_model,
    )

    result = controller.run_task(task_spec=task_spec, condition=Condition.CONDITION_B)
    assert result.telemetry.final_success is False
    assert result.telemetry.repair_attempted is True
    assert result.telemetry.repair_success is False


def test_condition_c_minimal_multi_agent_flow():
    """Condition C execution test: Implementer + Reviewer + Verification."""
    task_spec = make_dummy_task_spec()
    v_engine = MockVerificationEngine(first_pass_success=True)

    def mock_model(prompt, system_prompt=None):
        if "Reviewer" in prompt:
            return json.dumps({"verdict": "CONCERN", "findings": ["Check integer limits"]})
        else:
            return json.dumps({"calc.py": "def add(a, b): return a + b\n"})

    controller = ExperimentController(
        verification_engine=v_engine,
        model_callable=mock_model,
    )

    result = controller.run_task(task_spec=task_spec, condition=Condition.CONDITION_C)
    assert result.telemetry.first_pass_success is True
    assert result.telemetry.final_success is True
    assert result.telemetry.planner_present is False
    assert result.telemetry.reviewer_verdict == "CONCERN"
    assert result.telemetry.model_invocation_count == 2  # Implementer + Reviewer
    assert result.telemetry.communication_count == 1   # Review


def test_condition_c_failure_and_repair_success():
    """Condition C execution test: Fails first pass and repair succeeds."""
    task_spec = make_dummy_task_spec()
    v_engine = MockVerificationEngine(first_pass_success=False, final_pass_success=True)

    def mock_model(prompt, system_prompt=None):
        if "Diagnostic" in prompt:
            return json.dumps({"calc.py": "def add(a, b): return a + b # fixed\n"})
        elif "Reviewer" in prompt:
            return json.dumps({"verdict": "CONCERN", "findings": ["Needs fix"]})
        return json.dumps({"calc.py": "bug"})

    controller = ExperimentController(
        verification_engine=v_engine,
        model_callable=mock_model,
    )

    result = controller.run_task(task_spec=task_spec, condition=Condition.CONDITION_C)
    assert result.telemetry.first_pass_success is False
    assert result.telemetry.repair_attempted is True
    assert result.telemetry.repair_success is True
    assert result.telemetry.final_success is True


def test_condition_c_failure_and_repair_fail():
    """Condition C execution test: Fails first pass and fails repair."""
    task_spec = make_dummy_task_spec()
    v_engine = MockVerificationEngine(first_pass_success=False, final_pass_success=False)

    def mock_model(prompt, system_prompt=None):
        if "Reviewer" in prompt:
            return json.dumps({"verdict": "CRITICAL_CONCERN", "findings": ["Broken"]})
        return json.dumps({"calc.py": "broken"})

    controller = ExperimentController(
        verification_engine=v_engine,
        model_callable=mock_model,
    )

    result = controller.run_task(task_spec=task_spec, condition=Condition.CONDITION_C)
    assert result.telemetry.final_success is False
    assert result.telemetry.repair_attempted is True
    assert result.telemetry.repair_success is False


def test_diagnostic_repair_k_max_parity():
    """Invariant Test: When first-pass fails, exactly one repair is attempted (K_max=1)."""
    task_spec = make_dummy_task_spec()
    v_engine = MockVerificationEngine(first_pass_success=False, final_pass_success=True)

    def mock_model(prompt, system_prompt=None):
        if "Diagnostic" in prompt:
            return json.dumps({"calc.py": "def add(a, b): return a + b # fixed\n"})
        return json.dumps({"calc.py": "def add(a, b): return 0 # buggy\n"})

    controller = ExperimentController(
        verification_engine=v_engine,
        model_callable=mock_model,
    )

    result = controller.run_task(task_spec=task_spec, condition=Condition.CONDITION_A)
    assert result.telemetry.first_pass_success is False
    assert result.telemetry.repair_attempted is True
    assert result.telemetry.repair_success is True
    assert result.telemetry.final_success is True
    assert result.telemetry.model_invocation_count == 2  # 1 Initial + 1 Repair (INT5_K_MAX = 1)


def test_budget_exhaustion_terminates_task():
    """Invariant Test: Exceeding token or cost ceilings triggers budget exhaustion failure."""
    task_spec = MultiAgentTaskSpec(
        id="task-budget-test",
        task_class="Class A — Simple Implementation",
        title="Budget test",
        description="Test budget limits",
        acceptance_criteria=("Must pass",),
        verification_commands=("python -c 'print()'",),
        budget_ceiling_usd=0.0001,  # Extremely low dollar ceiling
        token_ceiling=50,          # Extremely low token ceiling
    )
    v_engine = MockVerificationEngine(first_pass_success=True)

    def mock_model(prompt, system_prompt=None):
        return json.dumps({"file.py": "a" * 500})

    controller = ExperimentController(
        verification_engine=v_engine,
        model_callable=mock_model,
    )

    result = controller.run_task(task_spec=task_spec, condition=Condition.CONDITION_A)
    assert result.telemetry.budget_exhausted is True
    assert result.telemetry.final_success is False
    assert result.telemetry.experimental_failure_tag == ExperimentalFailureTag.EXP_BUDGET_DEADLOCK


def test_path_traversal_fails_closed_with_security_tag():
    """Invariant Test: Malicious path traversal fails closed with zero repair attempts."""
    task_spec = make_dummy_task_spec()
    v_engine = MockVerificationEngine(first_pass_success=False)

    def mock_model(prompt, system_prompt=None):
        return json.dumps({"../../etc/passwd": "root:x:0:0"})

    controller = ExperimentController(
        verification_engine=v_engine,
        model_callable=mock_model,
    )

    result = controller.run_task(task_spec=task_spec, condition=Condition.CONDITION_B)
    assert result.telemetry.security_violation is True
    assert result.telemetry.final_success is False
    assert result.telemetry.failure_class == FailureClass.CLASS_C_SECURITY.value
    assert result.telemetry.repair_attempted is False  # Zero repair attempts for security violations


def test_telemetry_and_result_serialization():
    """Test full JSON serialization and deserialization of ExperimentResult."""
    task_spec = make_dummy_task_spec()
    v_engine = MockVerificationEngine(first_pass_success=True)

    def mock_model(prompt, system_prompt=None):
        return json.dumps({"calc.py": "def add(a, b): return a + b\n"})

    controller = ExperimentController(
        verification_engine=v_engine,
        model_callable=mock_model,
    )

    result = controller.run_task(task_spec=task_spec, condition=Condition.CONDITION_B)
    res_dict = result.to_dict()
    assert res_dict["status"] == "COMPLETED"
    assert res_dict["protocol_version"] == "Phase-8.1-Hardened"
    assert res_dict["telemetry"]["condition"] == "CONDITION_B"
    assert len(res_dict["telemetry"]["invocations"]) == 3
    assert len(res_dict["telemetry"]["ledger_entries"]) == 2

    # Verify JSON encoding succeeds
    serialized = json.dumps(res_dict)
    assert "calc.py" not in serialized or "LGTM" in serialized or "Plan" in serialized
    assert len(serialized) > 100


def test_reviewer_verdict_critical_concern_parsing():
    """Test ReviewerAgent parsing of CRITICAL_CONCERN verdict."""
    task_spec = make_dummy_task_spec()
    with tempfile.TemporaryDirectory() as tmpdir:
        inv_tracker = ModelInvocationTracker(task_id="t1", condition=Condition.CONDITION_B)
        ledger = InterAgentMessageLedger(task_id="t1", condition=Condition.CONDITION_B)

        def mock_reviewer_model(prompt, system_prompt=None):
            return json.dumps({
                "verdict": "CRITICAL_CONCERN",
                "findings": ["Severe memory leak in loop"],
            })

        reviewer = ReviewerAgent(
            task_spec=task_spec,
            workspace_path=tmpdir,
            invocation_tracker=inv_tracker,
            message_ledger=ledger,
            model_callable=mock_reviewer_model,
        )

        review_res = reviewer.review_code()
        assert review_res.verdict == ReviewerVerdict.CRITICAL_CONCERN
        assert "Severe memory leak" in review_res.findings[0]
