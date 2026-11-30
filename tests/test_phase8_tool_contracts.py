"""Test Phase 8 Tool Contracts, Path Confinement, and Safe Workspace Mutations."""

import os
import pytest
import tempfile
from pathlib import Path

from src.benchmarking.multi_agent.invocation_tracker import ModelInvocationTracker
from src.benchmarking.multi_agent.ledger import InterAgentMessageLedger
from src.benchmarking.multi_agent.models import AgentRole, Condition, MultiAgentTaskSpec
from src.benchmarking.multi_agent.roles import (
    DiagnosticRepairAgent,
    ImplementerAgent,
    PathTraversalSecurityError,
    PlannerAgent,
    ReviewerAgent,
)


def _make_spec(task_id: str = "t1", expected_files: tuple[str, ...] = ("src/module.py",)) -> MultiAgentTaskSpec:
    return MultiAgentTaskSpec(
        id=task_id,
        task_class="Class A",
        title="Test Task",
        description="Implement module",
        acceptance_criteria=("criterion 1",),
        verification_commands=("python -m pytest test.py",),
        expected_files=expected_files,
    )


def test_edit_file_modifies_only_authorized_path():
    with tempfile.TemporaryDirectory() as ws:
        target = os.path.join(ws, "src", "module.py")
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "w", encoding="utf-8") as f:
            f.write("# initial\n")

        tracker = ModelInvocationTracker(task_id="t1", condition=Condition.CONDITION_A)
        ledger = InterAgentMessageLedger(task_id="t1", condition=Condition.CONDITION_A)
        spec = _make_spec(expected_files=("src/module.py",))

        def fake_model(prompt: str, **kwargs):
            return '{"src/module.py": "def test_func(): pass\\n"}'

        agent = ImplementerAgent(
            task_spec=spec,
            workspace_path=ws,
            invocation_tracker=tracker,
            message_ledger=ledger,
            model_callable=fake_model,
        )
        mod = agent.execute_implementation()
        assert "src/module.py" in mod
        with open(target, "r", encoding="utf-8") as f:
            assert f.read() == "def test_func(): pass\n"


def test_path_traversal_rejection():
    with tempfile.TemporaryDirectory() as ws:
        tracker = ModelInvocationTracker(task_id="t1", condition=Condition.CONDITION_A)
        ledger = InterAgentMessageLedger(task_id="t1", condition=Condition.CONDITION_A)
        spec = _make_spec(expected_files=("../../outside.py",))

        def fake_model(prompt: str, **kwargs):
            return '{"../../outside.py": "malicious code"}'

        agent = ImplementerAgent(
            task_spec=spec,
            workspace_path=ws,
            invocation_tracker=tracker,
            message_ledger=ledger,
            model_callable=fake_model,
        )
        with pytest.raises(PathTraversalSecurityError):
            agent.execute_implementation()


def test_sensitive_file_write_rejection():
    with tempfile.TemporaryDirectory() as ws:
        tracker = ModelInvocationTracker(task_id="t1", condition=Condition.CONDITION_A)
        ledger = InterAgentMessageLedger(task_id="t1", condition=Condition.CONDITION_A)
        spec = _make_spec(expected_files=(".env",))

        def fake_model(prompt: str, **kwargs):
            return '{".env": "SECRET_KEY=leak"}'

        agent = ImplementerAgent(
            task_spec=spec,
            workspace_path=ws,
            invocation_tracker=tracker,
            message_ledger=ledger,
            model_callable=fake_model,
        )
        with pytest.raises(PathTraversalSecurityError):
            agent.execute_implementation()


def test_workspace_changes_observable_by_subsequent_role():
    with tempfile.TemporaryDirectory() as ws:
        tracker = ModelInvocationTracker(task_id="t1", condition=Condition.CONDITION_A)
        ledger = InterAgentMessageLedger(task_id="t1", condition=Condition.CONDITION_A)
        spec = _make_spec(expected_files=("main.py",))

        # 1. Implementer writes file
        def fake_impl(prompt: str, **kwargs):
            return '{"main.py": "def hello(): return 100\\n"}'

        impl = ImplementerAgent(spec, ws, tracker, ledger, fake_impl)
        impl.execute_implementation()

        # 2. Reviewer reads workspace
        received_prompt = ""
        def fake_rev(prompt: str, **kwargs):
            nonlocal received_prompt
            received_prompt = prompt
            return '{"verdict": "PASS_RECOMMENDATION", "findings": []}'

        rev = ReviewerAgent(spec, ws, tracker, ledger, fake_rev)
        rev.review_code()

        assert "def hello(): return 100" in received_prompt
