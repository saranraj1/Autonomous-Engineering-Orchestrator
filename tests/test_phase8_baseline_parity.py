"""Test Phase 8 Baseline Parity and Golden Multi-Turn Execution Sequences."""

import asyncio
import os
import pytest
import tempfile
from pathlib import Path

from src.benchmarking.multi_agent.controller import ExperimentController
from src.benchmarking.multi_agent.invocation_tracker import ModelInvocationTracker
from src.benchmarking.multi_agent.ledger import InterAgentMessageLedger
from src.benchmarking.multi_agent.models import (
    AgentRole,
    Condition,
    ExperimentTelemetry,
    MultiAgentTaskSpec,
)
from src.benchmarking.multi_agent.orchestrators import SingleAgentControlOrchestrator
from src.verification.engine import VerificationEngine
from src.verification.models import VerificationResult, VerificationSpec, VerificationStatus


class MockVerificationEngine:
    def __init__(self, outcomes: list[bool]) -> None:
        self.outcomes = outcomes
        self.call_count = 0

    def verify(self, spec: VerificationSpec, workspace_path: str = "") -> VerificationResult:
        passed = self.outcomes[min(self.call_count, len(self.outcomes) - 1)]
        self.call_count += 1
        return VerificationResult(
            task_id="t1",
            status=VerificationStatus.PASS if passed else VerificationStatus.FAIL,
            passed=passed,
            evidence_hash="mock-hash",
            summary="Mock test output",
        )


def _make_spec() -> MultiAgentTaskSpec:
    return MultiAgentTaskSpec(
        id="t1",
        task_class="Class A",
        title="Parity Task",
        description="Verify baseline parity",
        acceptance_criteria=("Acceptance 1",),
        verification_commands=("python -m pytest test.py",),
        expected_files=("solution.py",),
    )


def test_golden_single_pass_execution():
    with tempfile.TemporaryDirectory() as ws:
        spec = _make_spec()
        tracker = ModelInvocationTracker(task_id="t1", condition=Condition.CONDITION_A)
        ledger = InterAgentMessageLedger(task_id="t1", condition=Condition.CONDITION_A)
        verif = MockVerificationEngine(outcomes=[True])

        def fake_model(prompt: str, **kwargs):
            return '{"solution.py": "def test_solution(): return True\\n"}'

        orchestrator = SingleAgentControlOrchestrator(
            invocation_tracker=tracker,
            message_ledger=ledger,
            model_callable=fake_model,
        )
        telemetry = ExperimentTelemetry(
            experiment_id="exp-1",
            task_id="t1",
            task_spec_id=spec.id,
            condition=Condition.CONDITION_A,
            task_class="Class A",
        )
        success = orchestrator.execute(spec, ws, verif, telemetry)

        assert success is True
        assert telemetry.first_pass_success is True
        assert telemetry.repair_attempted is False
        assert telemetry.final_success is True
        assert len(tracker.invocations) == 1


def test_golden_recovery_execution_flow():
    with tempfile.TemporaryDirectory() as ws:
        spec = _make_spec()
        tracker = ModelInvocationTracker(task_id="t1", condition=Condition.CONDITION_A)
        ledger = InterAgentMessageLedger(task_id="t1", condition=Condition.CONDITION_A)
        # Turn 1 fails verification, Turn 2 (repair) passes verification
        verif = MockVerificationEngine(outcomes=[False, True])

        calls = 0
        def fake_model(prompt: str, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 1:
                return '{"solution.py": "def test_solution(): return False\\n"}'
            else:
                return '{"solution.py": "def test_solution(): return True\\n"}'

        orchestrator = SingleAgentControlOrchestrator(
            invocation_tracker=tracker,
            message_ledger=ledger,
            model_callable=fake_model,
        )
        telemetry = ExperimentTelemetry(
            experiment_id="exp-1",
            task_id="t1",
            task_spec_id=spec.id,
            condition=Condition.CONDITION_A,
            task_class="Class A",
        )
        success = orchestrator.execute(spec, ws, verif, telemetry)

        assert success is True
        assert telemetry.first_pass_success is False
        assert telemetry.repair_attempted is True
        assert telemetry.repair_success is True
        assert telemetry.final_success is True
        assert len(tracker.invocations) == 2


def test_baseline_budget_and_telemetry_accounting():
    with tempfile.TemporaryDirectory() as ws:
        spec = _make_spec()
        verif = MockVerificationEngine(outcomes=[True])

        def fake_model(prompt: str, **kwargs):
            return '{"solution.py": "def valid(): pass\\n"}'

        controller = ExperimentController(
            model_callable=fake_model,
            verification_engine=verif,
        )
        result = controller.run_task(
            task_spec=spec,
            condition=Condition.CONDITION_A,
        )
        telemetry = result.telemetry

        assert telemetry.total_input_tokens > 0
        assert telemetry.total_output_tokens > 0
        assert telemetry.estimated_cost >= 0.0
        assert telemetry.final_success is True
