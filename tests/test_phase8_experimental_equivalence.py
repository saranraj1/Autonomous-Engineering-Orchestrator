"""Deterministic test suite for Phase 8D Pre-Live Experimental Equivalence."""

import json
import os
import tempfile
import pytest

from src.benchmarking.multi_agent.controller import ExperimentController
from src.benchmarking.multi_agent.invocation_tracker import ModelInvocationTracker
from src.benchmarking.multi_agent.ledger import InterAgentMessageLedger
from src.benchmarking.multi_agent.models import (
    AgentRole,
    Condition,
    ExperimentResult,
    ExperimentState,
    FailureTaxonomy,
    MultiAgentTaskSpec,
    ReviewerVerdict,
)
from src.benchmarking.multi_agent.orchestrators import (
    MinimalMultiAgentOrchestrator,
    SingleAgentControlOrchestrator,
    SpecializedMultiAgentOrchestrator,
)
from src.benchmarking.multi_agent.roles import (
    DiagnosticRepairAgent,
    ImplementerAgent,
    PlannerAgent,
    ReviewerAgent,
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


def _make_spec(task_id: str = "equiv-task-01") -> MultiAgentTaskSpec:
    return MultiAgentTaskSpec(
        id=task_id,
        task_class="Class A — Simple Implementation",
        title="Equivalence Verification Task",
        description="Implement module according to spec",
        acceptance_criteria=("Acceptance criterion 1",),
        verification_commands=("pytest test_spec.py",),
        initial_files={"test_spec.py": "def test_val(): assert True\n"},
        expected_files=("solution.py",),
    )


# ------------------------------------------------------------------------------
# Test 1: Workspace Isolation Across Matched Conditions
# ------------------------------------------------------------------------------

def test_workspace_isolation_across_conditions():
    """Verify each condition receives a completely isolated workspace."""
    spec = _make_spec()
    verif = MockVerificationEngine(outcomes=[True, True, True])

    created_workspaces: list[str] = []

    def model_callable(prompt: str, **kwargs):
        ws = kwargs.get("workspace_path", "")
        if ws:
            created_workspaces.append(ws)
            # Write a marker file
            marker_file = os.path.join(ws, f"marker_{len(created_workspaces)}.txt")
            with open(marker_file, "w", encoding="utf-8") as f:
                f.write(f"workspace_{len(created_workspaces)}")
        return '{"solution.py": "def solution(): return 1\\n"}'

    controller = ExperimentController(
        model_callable=model_callable,
        verification_engine=verif,
    )

    res_a = controller.run_task(task_spec=spec, condition=Condition.CONDITION_A)
    res_b = controller.run_task(task_spec=spec, condition=Condition.CONDITION_B)
    res_c = controller.run_task(task_spec=spec, condition=Condition.CONDITION_C)

    assert len(created_workspaces) == 6  # 1 (A) + 3 (B) + 2 (C)
    # Verify all 3 condition workspaces are distinct
    unique_workspaces = set(created_workspaces)
    assert len(unique_workspaces) == 3
    assert res_a.telemetry.final_success is True
    assert res_b.telemetry.final_success is True
    assert res_c.telemetry.final_success is True


# ------------------------------------------------------------------------------
# Test 2: Reviewer Read-Only Invariant & Source Non-Mutation
# ------------------------------------------------------------------------------

def test_reviewer_cannot_mutate_source_files():
    """Verify Reviewer cannot mutate source files or override verification."""
    with tempfile.TemporaryDirectory() as ws:
        spec = _make_spec()
        tracker = ModelInvocationTracker(task_id="t1", condition=Condition.CONDITION_B)
        ledger = InterAgentMessageLedger(task_id="t1", condition=Condition.CONDITION_B)

        # Initial file
        sol_file = os.path.join(ws, "solution.py")
        with open(sol_file, "w", encoding="utf-8") as f:
            f.write("def original(): pass\n")

        def reviewer_model_callable(prompt: str, **kwargs):
            return '{"verdict": "CRITICAL_CONCERN", "findings": ["Malformed code"], "severity": "HIGH"}'

        reviewer = ReviewerAgent(
            task_spec=spec,
            workspace_path=ws,
            invocation_tracker=tracker,
            message_ledger=ledger,
            model_callable=reviewer_model_callable,
        )

        res = reviewer.review_code()

        # Verify source file remains untouched
        with open(sol_file, "r", encoding="utf-8") as f:
            content = f.read()
        assert content == "def original(): pass\n"
        assert res.verdict == ReviewerVerdict.CRITICAL_CONCERN
        assert not hasattr(reviewer, "_write_file_safe") or not hasattr(reviewer, "execute_implementation")


# ------------------------------------------------------------------------------
# Test 3: Planner Read-Only Invariant & Source Non-Mutation
# ------------------------------------------------------------------------------

def test_planner_cannot_mutate_source_files():
    """Verify Planner cannot mutate workspace files."""
    with tempfile.TemporaryDirectory() as ws:
        spec = _make_spec()
        tracker = ModelInvocationTracker(task_id="t1", condition=Condition.CONDITION_B)
        ledger = InterAgentMessageLedger(task_id="t1", condition=Condition.CONDITION_B)

        def planner_model_callable(prompt: str, **kwargs):
            return "1. Step 1: Implement solution\n2. Step 2: Test"

        planner = PlannerAgent(
            task_spec=spec,
            workspace_path=ws,
            invocation_tracker=tracker,
            message_ledger=ledger,
            model_callable=planner_model_callable,
        )

        plan_res = planner.generate_plan()
        assert "Step 1" in plan_res.structured_plan

        # Verify no files were created by planner
        files = os.listdir(ws)
        assert len(files) == 0


# ------------------------------------------------------------------------------
# Test 4: Condition A Isolation from Multi-Agent Ledger & Artifacts
# ------------------------------------------------------------------------------

def test_condition_a_receives_zero_ledger_or_planner_input():
    """Verify Condition A receives zero planner or reviewer messages."""
    spec = _make_spec()
    verif = MockVerificationEngine(outcomes=[True])

    prompts_received = []

    def model_callable(prompt: str, **kwargs):
        prompts_received.append(prompt)
        return '{"solution.py": "def solution(): return 1\\n"}'

    controller = ExperimentController(
        model_callable=model_callable,
        verification_engine=verif,
    )

    res = controller.run_task(task_spec=spec, condition=Condition.CONDITION_A)
    assert res.telemetry.communication_count == 0
    assert len(res.telemetry.ledger_entries) == 0
    assert res.telemetry.planner_present is False
    assert res.telemetry.reviewer_verdict is None

    # Check prompts contain no planner or reviewer artifacts
    for p in prompts_received:
        assert "Structured Architectural Plan" not in p
        assert "Reviewer Verdict" not in p


# ------------------------------------------------------------------------------
# Test 5: Strict Invocation Topology Verification
# ------------------------------------------------------------------------------

def test_invocation_topology_across_conditions():
    """Verify exact invocation topology: A=1, B=3, C=2 (on first-pass success)."""
    spec = _make_spec()
    verif = MockVerificationEngine(outcomes=[True, True, True])

    def model_callable(prompt: str, **kwargs):
        if "Architectural Plan" in prompt:
            return "Plan: implement solution.py"
        elif "Reviewer" in prompt or "Critique" in prompt:
            return '{"verdict": "PASS_RECOMMENDATION", "findings": [], "severity": "NONE"}'
        return '{"solution.py": "def solution(): return 1\\n"}'

    controller = ExperimentController(
        model_callable=model_callable,
        verification_engine=verif,
    )

    # Condition A: 1 invocation (Implementer)
    res_a = controller.run_task(task_spec=spec, condition=Condition.CONDITION_A)
    assert res_a.telemetry.model_invocation_count == 1
    assert [inv.role for inv in res_a.telemetry.invocations] == [AgentRole.IMPLEMENTER]

    # Condition B: 3 invocations (Planner -> Implementer -> Reviewer)
    res_b = controller.run_task(task_spec=spec, condition=Condition.CONDITION_B)
    assert res_b.telemetry.model_invocation_count == 3
    assert [inv.role for inv in res_b.telemetry.invocations] == [
        AgentRole.PLANNER,
        AgentRole.IMPLEMENTER,
        AgentRole.REVIEWER,
    ]

    # Condition C: 2 invocations (Implementer -> Reviewer)
    res_c = controller.run_task(task_spec=spec, condition=Condition.CONDITION_C)
    assert res_c.telemetry.model_invocation_count == 2
    assert [inv.role for inv in res_c.telemetry.invocations] == [
        AgentRole.IMPLEMENTER,
        AgentRole.REVIEWER,
    ]


# ------------------------------------------------------------------------------
# Test 6: Unified Budget Accounting Across Multiple Roles
# ------------------------------------------------------------------------------

def test_unified_budget_accounting_across_roles():
    """Verify Planner and Reviewer consume budget against the unified task ceiling."""
    spec = MultiAgentTaskSpec(
        id="budget-task",
        task_class="Class A",
        title="Budget Task",
        description="Test budget ceiling",
        acceptance_criteria=("AC 1",),
        verification_commands=("pytest test.py",),
        budget_ceiling_usd=0.005,  # Low ceiling to test unified enforcement
        token_ceiling=1000,
    )
    verif = MockVerificationEngine(outcomes=[True])

    # Model callable generating high token usage
    def heavy_model_callable(prompt: str, **kwargs):
        return " ".join(["token"] * 600)  # 600 words * 2 = 1200 tokens > 1000 limit

    controller = ExperimentController(
        model_callable=heavy_model_callable,
        verification_engine=verif,
    )

    res = controller.run_task(task_spec=spec, condition=Condition.CONDITION_B)
    assert res.telemetry.budget_exhausted is True
    assert res.telemetry.final_success is False
    assert res.telemetry.failure_taxonomy == FailureTaxonomy.INFRASTRUCTURE_FAILURE


# ------------------------------------------------------------------------------
# Test 7: Verification Authority Invariant
# ------------------------------------------------------------------------------

def test_verification_authority_overrides_advisory_review():
    """Verify that even if Reviewer emits CRITICAL_CONCERN, independent pass is authoritative."""
    spec = _make_spec()
    verif = MockVerificationEngine(outcomes=[True])  # Subprocess verification PASSES

    def model_callable(prompt: str, **kwargs):
        if "Reviewer" in prompt or "Critique" in prompt:
            return '{"verdict": "CRITICAL_CONCERN", "findings": ["Severe objection"], "severity": "HIGH"}'
        return '{"solution.py": "def solution(): return 1\\n"}'

    controller = ExperimentController(
        model_callable=model_callable,
        verification_engine=verif,
    )

    res = controller.run_task(task_spec=spec, condition=Condition.CONDITION_B)
    # Final success is authoritative PASS because subprocess tests passed
    assert res.telemetry.final_success is True
    assert res.telemetry.reviewer_verdict == ReviewerVerdict.CRITICAL_CONCERN.value
