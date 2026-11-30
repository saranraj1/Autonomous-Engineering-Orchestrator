r"""Orchestrators for Phase 8 experimental conditions (Condition A, B, and C).

Invariants:
- 1:1 Generation & Recovery parity across all conditions.
- Strict $K_{\max}=1$ post-verification diagnostic repair for CLASS_A_REPAIRABLE failures.
- Non-bypassable 5-message ceiling on inter-agent communication.
- Subordinate to control plane: independent VerificationEngine remains authoritative.
"""

from __future__ import annotations
import asyncio
import concurrent.futures
import time
from typing import Any

from src.benchmarking.multi_agent.invocation_tracker import ModelInvocationTracker
from src.benchmarking.multi_agent.ledger import InterAgentMessageLedger
from src.benchmarking.multi_agent.models import (
    AgentRole,
    Condition,
    ExperimentTelemetry,
    MultiAgentTaskSpec,
    ReviewerVerdict,
)
from src.benchmarking.multi_agent.roles import (
    DiagnosticRepairAgent,
    ImplementerAgent,
    ModelCallable,
    PlannerAgent,
    ReviewerAgent,
)
from src.diagnostics.models import FailureClass, INT5_K_MAX
from src.verification.engine import VerificationEngine
from src.verification.models import VerificationResult, VerificationSpec, VerificationStatus


def _run_verification(
    verification_engine: Any,
    task_id: str,
    v_spec: VerificationSpec,
    workspace_path: str,
) -> VerificationResult:
    """Invokes either synchronous verify() mock or authoritative asynchronous execute_verification()."""
    if hasattr(verification_engine, "verify"):
        return verification_engine.verify(v_spec, workspace_path=workspace_path)
    elif hasattr(verification_engine, "execute_verification"):
        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                    return pool.submit(
                        lambda: asyncio.run(
                            verification_engine.execute_verification(
                                task_id=task_id, spec=v_spec, workspace_boundary=workspace_path
                            )
                        )
                    ).result()
            else:
                return loop.run_until_complete(
                    verification_engine.execute_verification(
                        task_id=task_id, spec=v_spec, workspace_boundary=workspace_path
                    )
                )
        except Exception:
            return asyncio.run(
                verification_engine.execute_verification(
                    task_id=task_id, spec=v_spec, workspace_boundary=workspace_path
                )
            )
    raise TypeError(f"Unsupported verification engine: {type(verification_engine)}")


def extract_verification_diagnostics(v_res: VerificationResult) -> str:
    """Extracts detailed verification diagnostics (stdout, stderr, pytest assertions) from command results.

    Falls back to v_res.summary if no detailed command diagnostics are available.
    """
    diagnostics_chunks: list[str] = []
    for cmd_res in getattr(v_res, "command_results", ()) or ():
        parts: list[str] = []
        if cmd_res.stdout and cmd_res.stdout.strip():
            parts.append(cmd_res.stdout.strip())
        if cmd_res.stderr and cmd_res.stderr.strip():
            parts.append(cmd_res.stderr.strip())
        if getattr(cmd_res, "error_message", None) and cmd_res.error_message.strip():
            parts.append(cmd_res.error_message.strip())

        if parts:
            cmd_info = f"--- Command: {cmd_res.command} (exit code: {cmd_res.exit_code}) ---" if cmd_res.command else ""
            if cmd_info:
                diagnostics_chunks.append(f"{cmd_info}\n" + "\n".join(parts))
            else:
                diagnostics_chunks.append("\n".join(parts))

    if diagnostics_chunks:
        return "\n\n".join(diagnostics_chunks)

    return v_res.summary or "Verification failed with no diagnostic output."


class SingleAgentControlOrchestrator:
    """Condition A: Monolithic single-agent execution with bounded INT-5 repair (K_max=1)."""

    def __init__(
        self,
        invocation_tracker: ModelInvocationTracker,
        message_ledger: InterAgentMessageLedger,
        model_callable: ModelCallable,
        provider: str = "mock-provider",
        model: str = "mock-model-v1",
    ) -> None:
        self.invocation_tracker = invocation_tracker
        self.message_ledger = message_ledger
        self.model_callable = model_callable
        self.provider = provider
        self.model = model

    def execute(
        self,
        task_spec: MultiAgentTaskSpec,
        workspace_path: str,
        verification_engine: VerificationEngine,
        telemetry: ExperimentTelemetry,
    ) -> bool:
        """Executes the single-agent pipeline."""
        implementer = ImplementerAgent(
            task_spec=task_spec,
            workspace_path=workspace_path,
            invocation_tracker=self.invocation_tracker,
            message_ledger=self.message_ledger,
            model_callable=self.model_callable,
            provider=self.provider,
            model=self.model,
        )

        # 1. Exactly ONE initial generation pass
        implementer.execute_implementation()

        # 2. Independent Subprocess Verification
        v_spec = VerificationSpec(
            name=f"verify_{task_spec.id}_p1",
            commands=tuple(task_spec.verification_commands),
            timeout_seconds=30.0,
            working_directory=workspace_path,
        )
        t_v0 = time.perf_counter()
        v_res = _run_verification(verification_engine, task_spec.id, v_spec, workspace_path)
        v_dur_ms = (time.perf_counter() - t_v0) * 1000.0
        telemetry.verification_duration_ms += v_dur_ms

        telemetry.first_pass_success = v_res.passed or (v_res.status == VerificationStatus.PASS)

        if telemetry.first_pass_success:
            telemetry.final_success = True
            return True

        # 3. Post-Verification Diagnostic Recovery (INT-5 K_max = 1)
        telemetry.repair_attempted = True
        traceback_output = extract_verification_diagnostics(v_res)
        repair_agent = DiagnosticRepairAgent(
            task_spec=task_spec,
            workspace_path=workspace_path,
            invocation_tracker=self.invocation_tracker,
            message_ledger=self.message_ledger,
            model_callable=self.model_callable,
            provider=self.provider,
            model=self.model,
        )
        repair_agent.execute_repair(failure_traceback=traceback_output)

        # Final Verification
        t_v1 = time.perf_counter()
        v_res_final = _run_verification(verification_engine, task_spec.id, v_spec, workspace_path)
        telemetry.verification_duration_ms += (time.perf_counter() - t_v1) * 1000.0

        if v_res_final.passed or (v_res_final.status == VerificationStatus.PASS):
            telemetry.repair_success = True
            telemetry.final_success = True
            return True

        telemetry.final_success = False
        telemetry.failure_class = FailureClass.CLASS_A_REPAIRABLE.value
        return False


class SpecializedMultiAgentOrchestrator:
    """Condition B: Planner + Implementer + Reviewer Critique + Diagnostic Repair (K_max=1)."""

    def __init__(
        self,
        invocation_tracker: ModelInvocationTracker,
        message_ledger: InterAgentMessageLedger,
        model_callable: ModelCallable,
        provider: str = "mock-provider",
        model: str = "mock-model-v1",
    ) -> None:
        self.invocation_tracker = invocation_tracker
        self.message_ledger = message_ledger
        self.model_callable = model_callable
        self.provider = provider
        self.model = model

    def execute(
        self,
        task_spec: MultiAgentTaskSpec,
        workspace_path: str,
        verification_engine: VerificationEngine,
        telemetry: ExperimentTelemetry,
    ) -> bool:
        """Executes the specialized multi-agent pipeline."""
        telemetry.planner_present = True

        # 1. Planner generates structured plan (Read-Only)
        planner = PlannerAgent(
            task_spec=task_spec,
            workspace_path=workspace_path,
            invocation_tracker=self.invocation_tracker,
            message_ledger=self.message_ledger,
            model_callable=self.model_callable,
            provider=self.provider,
            model=self.model,
        )
        plan = planner.generate_plan()

        # 2. Implementer executes exactly ONE initial implementation pass using plan
        implementer = ImplementerAgent(
            task_spec=task_spec,
            workspace_path=workspace_path,
            invocation_tracker=self.invocation_tracker,
            message_ledger=self.message_ledger,
            model_callable=self.model_callable,
            provider=self.provider,
            model=self.model,
        )
        implementer.execute_implementation(plan=plan)

        # 3. Reviewer generates advisory critique (Read-Only; does NOT trigger extra generation)
        reviewer = ReviewerAgent(
            task_spec=task_spec,
            workspace_path=workspace_path,
            invocation_tracker=self.invocation_tracker,
            message_ledger=self.message_ledger,
            model_callable=self.model_callable,
            provider=self.provider,
            model=self.model,
        )
        review = reviewer.review_code(plan=plan)
        telemetry.reviewer_verdict = review.verdict.value

        # 4. Independent Subprocess Verification
        v_spec = VerificationSpec(
            name=f"verify_{task_spec.id}_p1",
            commands=tuple(task_spec.verification_commands),
            timeout_seconds=30.0,
            working_directory=workspace_path,
        )
        t_v0 = time.perf_counter()
        v_res = _run_verification(verification_engine, task_spec.id, v_spec, workspace_path)
        v_dur_ms = (time.perf_counter() - t_v0) * 1000.0
        telemetry.verification_duration_ms += v_dur_ms

        telemetry.first_pass_success = v_res.passed or (v_res.status == VerificationStatus.PASS)

        if telemetry.first_pass_success:
            telemetry.final_success = True
            return True

        # 5. Post-Verification Diagnostic Recovery (INT-5 K_max = 1)
        telemetry.repair_attempted = True
        traceback_output = extract_verification_diagnostics(v_res)
        repair_agent = DiagnosticRepairAgent(
            task_spec=task_spec,
            workspace_path=workspace_path,
            invocation_tracker=self.invocation_tracker,
            message_ledger=self.message_ledger,
            model_callable=self.model_callable,
            provider=self.provider,
            model=self.model,
        )
        repair_agent.execute_repair(failure_traceback=traceback_output)

        # Final Verification
        t_v1 = time.perf_counter()
        v_res_final = _run_verification(verification_engine, task_spec.id, v_spec, workspace_path)
        telemetry.verification_duration_ms += (time.perf_counter() - t_v1) * 1000.0

        if v_res_final.passed or (v_res_final.status == VerificationStatus.PASS):
            telemetry.repair_success = True
            telemetry.final_success = True
            return True

        telemetry.final_success = False
        telemetry.failure_class = FailureClass.CLASS_A_REPAIRABLE.value
        return False


class MinimalMultiAgentOrchestrator:
    """Condition C: Implementer + Reviewer Critique + Diagnostic Repair (K_max=1)."""

    def __init__(
        self,
        invocation_tracker: ModelInvocationTracker,
        message_ledger: InterAgentMessageLedger,
        model_callable: ModelCallable,
        provider: str = "mock-provider",
        model: str = "mock-model-v1",
    ) -> None:
        self.invocation_tracker = invocation_tracker
        self.message_ledger = message_ledger
        self.model_callable = model_callable
        self.provider = provider
        self.model = model

    def execute(
        self,
        task_spec: MultiAgentTaskSpec,
        workspace_path: str,
        verification_engine: VerificationEngine,
        telemetry: ExperimentTelemetry,
    ) -> bool:
        """Executes the minimal multi-agent pipeline."""
        # 1. Implementer executes exactly ONE initial implementation pass
        implementer = ImplementerAgent(
            task_spec=task_spec,
            workspace_path=workspace_path,
            invocation_tracker=self.invocation_tracker,
            message_ledger=self.message_ledger,
            model_callable=self.model_callable,
            provider=self.provider,
            model=self.model,
        )
        implementer.execute_implementation()

        # 2. Reviewer generates advisory critique (Read-Only; does NOT trigger extra generation)
        reviewer = ReviewerAgent(
            task_spec=task_spec,
            workspace_path=workspace_path,
            invocation_tracker=self.invocation_tracker,
            message_ledger=self.message_ledger,
            model_callable=self.model_callable,
            provider=self.provider,
            model=self.model,
        )
        review = reviewer.review_code()
        telemetry.reviewer_verdict = review.verdict.value

        # 3. Independent Subprocess Verification
        v_spec = VerificationSpec(
            name=f"verify_{task_spec.id}_p1",
            commands=tuple(task_spec.verification_commands),
            timeout_seconds=30.0,
            working_directory=workspace_path,
        )
        t_v0 = time.perf_counter()
        v_res = _run_verification(verification_engine, task_spec.id, v_spec, workspace_path)
        v_dur_ms = (time.perf_counter() - t_v0) * 1000.0
        telemetry.verification_duration_ms += v_dur_ms

        telemetry.first_pass_success = v_res.passed or (v_res.status == VerificationStatus.PASS)

        if telemetry.first_pass_success:
            telemetry.final_success = True
            return True

        # 4. Post-Verification Diagnostic Recovery (INT-5 K_max = 1)
        telemetry.repair_attempted = True
        traceback_output = extract_verification_diagnostics(v_res)
        repair_agent = DiagnosticRepairAgent(
            task_spec=task_spec,
            workspace_path=workspace_path,
            invocation_tracker=self.invocation_tracker,
            message_ledger=self.message_ledger,
            model_callable=self.model_callable,
            provider=self.provider,
            model=self.model,
        )
        repair_agent.execute_repair(failure_traceback=traceback_output)

        # Final Verification
        t_v1 = time.perf_counter()
        v_res_final = _run_verification(verification_engine, task_spec.id, v_spec, workspace_path)
        telemetry.verification_duration_ms += (time.perf_counter() - t_v1) * 1000.0

        if v_res_final.passed or (v_res_final.status == VerificationStatus.PASS):
            telemetry.repair_success = True
            telemetry.final_success = True
            return True

        telemetry.final_success = False
        telemetry.failure_class = FailureClass.CLASS_A_REPAIRABLE.value
        return False
