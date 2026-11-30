"""ExperimentController: Root orchestrator for Phase 8 matched-pair evaluations."""

from __future__ import annotations
import os
import shutil
import tempfile
import time
import uuid
from typing import Callable

from src.benchmarking.multi_agent.invocation_tracker import ModelInvocationTracker
from src.benchmarking.multi_agent.ledger import InterAgentMessageLedger, MessageLimitExceededError
from src.benchmarking.multi_agent.models import (
    Condition,
    ExperimentResult,
    ExperimentState,
    ExperimentStateMachine,
    ExperimentTelemetry,
    ExperimentalFailureTag,
    FailureTaxonomy,
    MultiAgentTaskSpec,
    ProviderInfrastructureError,
    classify_provider_error,
    utc_now_iso,
)
from src.benchmarking.multi_agent.orchestrators import (
    MinimalMultiAgentOrchestrator,
    SingleAgentControlOrchestrator,
    SpecializedMultiAgentOrchestrator,
)
from src.benchmarking.multi_agent.roles import ModelCallable, PathTraversalSecurityError
from src.diagnostics.models import FailureClass
from src.verification.engine import VerificationEngine

PROTOCOL_VERSION = "Phase-8.1-Hardened"
CURRENT_GIT_COMMIT_SHA = "aaac7e283097b8a540b4fff3f32db1cc51b754bd"


class ExperimentController:
    """Authoritative experiment controller managing workspace lifecycle, budget gating, and telemetry collection."""

    def __init__(
        self,
        verification_engine: VerificationEngine | None = None,
        model_callable: ModelCallable | None = None,
        provider: str = "mock-provider",
        model: str = "mock-model-v1",
        protocol_version: str = PROTOCOL_VERSION,
        git_commit_sha: str = CURRENT_GIT_COMMIT_SHA,
        experiment_id: str | None = None,
    ) -> None:
        self.verification_engine = verification_engine or VerificationEngine()
        self.model_callable = model_callable or (lambda p, s=None: "{}")
        self.provider = provider
        self.model = model
        self.protocol_version = protocol_version
        self.git_commit_sha = git_commit_sha
        self.experiment_id = experiment_id or f"exp-{uuid.uuid4().hex[:8]}"
        self.state_machine = ExperimentStateMachine(self.experiment_id)

    def verify_provider_health(self, probe_prompt: str = "Return 'HEALTH_OK'") -> bool:
        """Executes a pre-flight probe to verify provider availability and authentication."""
        self.state_machine.transition_to(ExperimentState.PREFLIGHT_CHECK)
        try:
            res = self.model_callable(probe_prompt)
            prov_err = classify_provider_error(res)
            if prov_err:
                self.state_machine.transition_to(ExperimentState.ABORTED_PROVIDER_FAILURE)
                raise prov_err
            return True
        except Exception as exc:
            if self.state_machine.current_state != ExperimentState.ABORTED_PROVIDER_FAILURE:
                self.state_machine.transition_to(ExperimentState.ABORTED_PROVIDER_FAILURE)
            prov_err = classify_provider_error(exc)
            if prov_err:
                raise prov_err from exc
            raise ProviderInfrastructureError(f"INFRASTRUCTURE_PROVIDER_UNAVAILABLE: Pre-flight probe failed: {exc}") from exc

    def run_task(
        self,
        task_spec: MultiAgentTaskSpec,
        condition: Condition,
        experiment_id: str | None = None,
    ) -> ExperimentResult:
        """Executes a single matched task under the designated experimental condition.
        
        Guarantees:
        1. Clean, isolated workspace directory.
        2. Strict budget ceiling enforcement.
        3. 100% telemetry and ledger accounting.
        4. Complete workspace destruction in finally block.
        5. Fail-fast abort on upstream provider infrastructure failure.
        """
        exp_id = experiment_id or self.experiment_id
        task_id = f"{task_spec.id}-{condition.value.lower()}"

        # Enforce state machine invariant: Cannot run tasks if aborted
        if self.state_machine.current_state == ExperimentState.ABORTED_PROVIDER_FAILURE:
            raise ProviderInfrastructureError(
                f"Cannot execute task '{task_id}': Experiment '{exp_id}' has entered ABORTED_PROVIDER_FAILURE state."
            )

        if self.state_machine.current_state in (ExperimentState.INITIALIZED, ExperimentState.PREFLIGHT_CHECK, ExperimentState.TASK_COMPLETED):
            self.state_machine.transition_to(ExperimentState.RUNNING, reason=f"Starting task {task_id}")
        
        # 1. Create isolated temporary workspace
        workspace_path = tempfile.mkdtemp(prefix=f"aeo_p8_{condition.value}_")

        telemetry = ExperimentTelemetry(
            experiment_id=exp_id,
            task_id=task_id,
            task_spec_id=task_spec.id,
            condition=condition,
            task_class=task_spec.task_class,
        )

        invocation_tracker = ModelInvocationTracker(task_id=task_id, condition=condition)
        message_ledger = InterAgentMessageLedger(task_id=task_id, condition=condition)

        t_start = time.perf_counter()
        run_status = "COMPLETED"
        provider_exception: ProviderInfrastructureError | None = None

        try:
            # 2. Populate initial fixture files
            for rel_path, content in task_spec.initial_files.items():
                full_path = os.path.join(workspace_path, rel_path)
                os.makedirs(os.path.dirname(full_path), exist_ok=True)
                with open(full_path, "w", encoding="utf-8") as f:
                    f.write(content)

            # 3. Instantiate condition orchestrator
            if condition == Condition.CONDITION_A:
                orchestrator = SingleAgentControlOrchestrator(
                    invocation_tracker=invocation_tracker,
                    message_ledger=message_ledger,
                    model_callable=self.model_callable,
                    provider=self.provider,
                    model=self.model,
                )
            elif condition == Condition.CONDITION_B:
                orchestrator = SpecializedMultiAgentOrchestrator(
                    invocation_tracker=invocation_tracker,
                    message_ledger=message_ledger,
                    model_callable=self.model_callable,
                    provider=self.provider,
                    model=self.model,
                )
            elif condition == Condition.CONDITION_C:
                orchestrator = MinimalMultiAgentOrchestrator(
                    invocation_tracker=invocation_tracker,
                    message_ledger=message_ledger,
                    model_callable=self.model_callable,
                    provider=self.provider,
                    model=self.model,
                )
            else:
                raise ValueError(f"Unknown experimental condition: {condition}")

            # 4. Execute condition pipeline
            orchestrator.execute(
                task_spec=task_spec,
                workspace_path=workspace_path,
                verification_engine=self.verification_engine,
                telemetry=telemetry,
            )

            # 5. Check budget thresholds
            if invocation_tracker.total_cost > task_spec.budget_ceiling_usd:
                telemetry.budget_exhausted = True
                telemetry.final_success = False
                telemetry.failure_class = FailureClass.CLASS_D_INFRASTRUCTURE.value
                telemetry.failure_taxonomy = FailureTaxonomy.INFRASTRUCTURE_FAILURE
                telemetry.experimental_failure_tag = ExperimentalFailureTag.EXP_BUDGET_DEADLOCK

            if invocation_tracker.total_input_tokens + invocation_tracker.total_output_tokens > task_spec.token_ceiling:
                telemetry.budget_exhausted = True
                telemetry.final_success = False
                telemetry.failure_class = FailureClass.CLASS_D_INFRASTRUCTURE.value
                telemetry.failure_taxonomy = FailureTaxonomy.INFRASTRUCTURE_FAILURE
                telemetry.experimental_failure_tag = ExperimentalFailureTag.EXP_BUDGET_DEADLOCK

            if not telemetry.final_success and not telemetry.failure_taxonomy:
                telemetry.failure_taxonomy = FailureTaxonomy.TASK_FAILURE

            if self.state_machine.current_state == ExperimentState.RUNNING:
                self.state_machine.transition_to(ExperimentState.TASK_COMPLETED, reason=f"Finished task {task_id}")

        except ProviderInfrastructureError as exc:
            provider_exception = exc
            run_status = "ABORTED_PROVIDER_FAILURE"
            telemetry.infrastructure_failure = True
            telemetry.failure_taxonomy = FailureTaxonomy.INFRASTRUCTURE_FAILURE
            telemetry.failure_class = "INFRASTRUCTURE_PROVIDER_UNAVAILABLE"
            telemetry.final_success = False
            telemetry.first_pass_success = False
            telemetry.repair_attempted = False
            telemetry.repair_success = False
            telemetry.abort_reason = str(exc)
            if self.state_machine.current_state != ExperimentState.ABORTED_PROVIDER_FAILURE:
                self.state_machine.transition_to(ExperimentState.ABORTED_PROVIDER_FAILURE, reason=str(exc))
        except PathTraversalSecurityError:
            telemetry.security_violation = True
            telemetry.final_success = False
            telemetry.failure_class = FailureClass.CLASS_C_SECURITY.value
            telemetry.failure_taxonomy = FailureTaxonomy.TASK_FAILURE
            if self.state_machine.current_state == ExperimentState.RUNNING:
                self.state_machine.transition_to(ExperimentState.TASK_COMPLETED, reason=f"Security violation on {task_id}")
        except MessageLimitExceededError:
            telemetry.final_success = False
            telemetry.failure_class = FailureClass.CLASS_D_INFRASTRUCTURE.value
            telemetry.failure_taxonomy = FailureTaxonomy.INFRASTRUCTURE_FAILURE
            telemetry.experimental_failure_tag = ExperimentalFailureTag.EXP_COORDINATION_ERROR
            if self.state_machine.current_state == ExperimentState.RUNNING:
                self.state_machine.transition_to(ExperimentState.TASK_COMPLETED, reason=f"Message limit on {task_id}")
        except Exception as exc:
            prov_err = classify_provider_error(exc)
            if prov_err:
                provider_exception = prov_err
                run_status = "ABORTED_PROVIDER_FAILURE"
                telemetry.infrastructure_failure = True
                telemetry.failure_taxonomy = FailureTaxonomy.INFRASTRUCTURE_FAILURE
                telemetry.failure_class = "INFRASTRUCTURE_PROVIDER_UNAVAILABLE"
                telemetry.final_success = False
                telemetry.first_pass_success = False
                telemetry.repair_attempted = False
                telemetry.repair_success = False
                telemetry.abort_reason = str(prov_err)
                if self.state_machine.current_state != ExperimentState.ABORTED_PROVIDER_FAILURE:
                    self.state_machine.transition_to(ExperimentState.ABORTED_PROVIDER_FAILURE, reason=str(prov_err))
            else:
                telemetry.final_success = False
                telemetry.failure_class = FailureClass.CLASS_D_INFRASTRUCTURE.value
                telemetry.failure_taxonomy = FailureTaxonomy.TASK_FAILURE
                if self.state_machine.current_state == ExperimentState.RUNNING:
                    self.state_machine.transition_to(ExperimentState.TASK_COMPLETED, reason=f"Exception on {task_id}")
        finally:
            # 6. Finalize telemetry
            telemetry.wall_clock_ms = (time.perf_counter() - t_start) * 1000.0
            telemetry.model_invocation_count = invocation_tracker.invocation_count
            telemetry.total_input_tokens = invocation_tracker.total_input_tokens
            telemetry.total_output_tokens = invocation_tracker.total_output_tokens
            telemetry.estimated_cost = invocation_tracker.total_cost
            telemetry.communication_count = message_ledger.exchange_count
            telemetry.invocations = invocation_tracker.invocations
            telemetry.ledger_entries = message_ledger.get_entries()

            # 7. Guaranteed workspace cleanup
            shutil.rmtree(workspace_path, ignore_errors=True)

        res = ExperimentResult(
            experiment_id=exp_id,
            protocol_version=self.protocol_version,
            git_commit_sha=self.git_commit_sha,
            telemetry=telemetry,
            status=run_status,
        )

        if provider_exception is not None:
            raise provider_exception

        return res
