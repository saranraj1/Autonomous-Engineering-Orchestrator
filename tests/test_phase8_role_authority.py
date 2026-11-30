"""Test Phase 8 Multi-Agent Role Authority, Advisory Reviewer, and Information Flow."""

import os
import pytest
import tempfile
from pathlib import Path

from src.benchmarking.multi_agent.invocation_tracker import ModelInvocationTracker
from src.benchmarking.multi_agent.ledger import InterAgentMessageLedger
from src.benchmarking.multi_agent.models import AgentRole, Condition, MultiAgentTaskSpec, ReviewerVerdict
from src.benchmarking.multi_agent.roles import (
    DiagnosticRepairAgent,
    ImplementerAgent,
    PlannerAgent,
    ReviewerAgent,
)


def _make_spec(task_id: str = "t1") -> MultiAgentTaskSpec:
    return MultiAgentTaskSpec(
        id=task_id,
        task_class="Class A",
        title="Role Authority Task",
        description="Verify role constraints",
        acceptance_criteria=("Acceptance 1",),
        verification_commands=("python -m pytest test.py",),
        expected_files=("solution.py",),
    )


def test_planner_cannot_modify_files():
    with tempfile.TemporaryDirectory() as ws:
        test_file = os.path.join(ws, "solution.py")
        with open(test_file, "w", encoding="utf-8") as f:
            f.write("# original\n")

        tracker = ModelInvocationTracker(task_id="t1", condition=Condition.CONDITION_B)
        ledger = InterAgentMessageLedger(task_id="t1", condition=Condition.CONDITION_B)
        spec = _make_spec()

        def fake_model(prompt: str, **kwargs):
            return "Step 1: Overwrite solution.py with new code."

        planner = PlannerAgent(spec, ws, tracker, ledger, fake_model)
        plan = planner.generate_plan()

        assert plan.structured_plan == "Step 1: Overwrite solution.py with new code."
        # File content must remain strictly untouched
        with open(test_file, "r", encoding="utf-8") as f:
            assert f.read() == "# original\n"


def test_reviewer_is_advisory_cannot_modify_files():
    with tempfile.TemporaryDirectory() as ws:
        test_file = os.path.join(ws, "solution.py")
        with open(test_file, "w", encoding="utf-8") as f:
            f.write("# original\n")

        tracker = ModelInvocationTracker(task_id="t1", condition=Condition.CONDITION_B)
        ledger = InterAgentMessageLedger(task_id="t1", condition=Condition.CONDITION_B)
        spec = _make_spec()

        def fake_model(prompt: str, **kwargs):
            return '{"verdict": "CRITICAL_CONCERN", "findings": ["Code is bad"]}'

        reviewer = ReviewerAgent(spec, ws, tracker, ledger, fake_model)
        review = reviewer.review_code()

        assert review.verdict == ReviewerVerdict.CRITICAL_CONCERN
        # File content must remain strictly untouched
        with open(test_file, "r", encoding="utf-8") as f:
            assert f.read() == "# original\n"


def test_implementer_receives_original_task_and_planner_output():
    with tempfile.TemporaryDirectory() as ws:
        tracker = ModelInvocationTracker(task_id="t1", condition=Condition.CONDITION_B)
        ledger = InterAgentMessageLedger(task_id="t1", condition=Condition.CONDITION_B)
        spec = _make_spec()

        # 1. Planner
        def fake_planner(prompt: str, **kwargs):
            return "Detailed Plan: Use recursion."
        planner = PlannerAgent(spec, ws, tracker, ledger, fake_planner)
        plan = planner.generate_plan()

        # 2. Implementer
        received_prompt = ""
        def fake_impl(prompt: str, **kwargs):
            nonlocal received_prompt
            received_prompt = prompt
            return '{"solution.py": "def rec(): pass\\n"}'

        impl = ImplementerAgent(spec, ws, tracker, ledger, fake_impl)
        impl.execute_implementation(plan=plan)

        # Must contain BOTH the original task description and the plan
        assert "Verify role constraints" in received_prompt
        assert "Detailed Plan: Use recursion." in received_prompt


def test_diagnostic_repair_single_shot_limit():
    with tempfile.TemporaryDirectory() as ws:
        tracker = ModelInvocationTracker(task_id="t1", condition=Condition.CONDITION_B)
        ledger = InterAgentMessageLedger(task_id="t1", condition=Condition.CONDITION_B)
        spec = _make_spec()

        call_count = 0
        def fake_repair(prompt: str, **kwargs):
            nonlocal call_count
            call_count += 1
            return '{"solution.py": "def fixed(): pass\\n"}'

        repair_agent = DiagnosticRepairAgent(spec, ws, tracker, ledger, fake_repair)
        repair_agent.execute_repair("AssertionError: 1 != 2")

        assert call_count == 1
        assert len(tracker.invocations) == 1


def test_model_callable_internal_type_error_never_retried():
    """Verify that an internal TypeError raised by model_callable does not trigger fallback retries."""
    with tempfile.TemporaryDirectory() as ws:
        tracker = ModelInvocationTracker(task_id="t1", condition=Condition.CONDITION_B)
        ledger = InterAgentMessageLedger(task_id="t1", condition=Condition.CONDITION_B)
        spec = _make_spec()

        call_count = 0
        def buggy_model(prompt: str, system_prompt: str | None = None, workspace_path: str = ""):
            nonlocal call_count
            call_count += 1
            raise TypeError("Internal business formatting error: expected str, got int")

        planner = PlannerAgent(spec, ws, tracker, ledger, buggy_model)
        with pytest.raises(TypeError) as excinfo:
            planner.generate_plan()

        assert "Internal business formatting error" in str(excinfo.value)
        assert call_count == 1

