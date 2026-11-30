"""Verified model executor orchestrating routing, preflight budget reservations, and adapter execution."""

import time
from typing import Any
from src.economics.budget_guard import BudgetGuard
from src.economics.meter import UsageMeter
from src.economics.models import (
    MetricOrigin,
    ModelInvocationRecord,
    TasklessInvocationPurposeError,
    TokenUsage,
)
from src.runtime.noninferential_guard import check_noninferential_guard
from src.runtime.provider_adapter import ProviderRuntimeRegistry
from src.runtime.provider_models import (
    ModelExecutionRequest,
    ModelExecutionResult,
    ProviderAuthenticationError,
    ProviderConfigurationError,
    ProviderExecutionError,
    ProviderMismatchError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)


class VerifiedModelExecutor:
    """Orchestrates end-to-end model execution ensuring BudgetGuard preflight authority,
    provider runtime dispatch outside DB transactions, and crash-safe reconciliation."""

    def __init__(
        self,
        budget_guard: BudgetGuard,
        provider_registry: ProviderRuntimeRegistry,
        usage_meter: UsageMeter | None = None,
    ) -> None:
        self.budget_guard = budget_guard
        self.provider_registry = provider_registry
        self.usage_meter = usage_meter or budget_guard.usage_meter

    async def execute_request(self, request: ModelExecutionRequest) -> ModelExecutionResult:
        """Executes a model execution request with preflight budget reservation and strict lifecycle handling."""
        check_noninferential_guard(
            f"VerifiedModelExecutor.execute_request(provider={request.selected_provider}, model={request.selected_model})"
        )
        # 1. Validation of request boundaries
        if request.task_id is None and not request.category:
            raise TasklessInvocationPurposeError(
                "Taskless system invocations must specify an explicit category/purpose."
            )

        # 2. Preflight reservation through BudgetGuard (Acquires PENDING reservation)
        ticket = self.budget_guard.request_reservation(
            project_id=request.project_id,
            graph_version=request.graph_version,
            run_id=request.run_id,
            provider=request.selected_provider,
            model=request.selected_model,
            prompt_text=request.prompt_text,
            max_output_tokens=request.max_output_tokens,
            task_id=request.task_id,
            category=request.category,
        )

        # 3. Retrieve Provider Adapter
        try:
            adapter = self.provider_registry.get_adapter(request.selected_provider)
        except ProviderUnavailableError as e:
            # Confirmed non-dispatch: release reservation cleanly
            self.budget_guard.release_reservation(ticket.id, reason=f"Provider adapter unavailable: {e}")
            raise

        # 4. External Dispatch (Executes strictly outside any database write transaction)
        try:
            # Request object with assigned reservation_id
            bound_request = ModelExecutionRequest(
                project_id=request.project_id,
                graph_version=request.graph_version,
                run_id=request.run_id,
                selected_provider=request.selected_provider,
                selected_model=request.selected_model,
                category=request.category,
                risk_level=request.risk_level,
                prompt_text=request.prompt_text,
                task_id=request.task_id,
                workspace_path=request.workspace_path,
                timeout_seconds=request.timeout_seconds,
                max_output_tokens=request.max_output_tokens,
                routing_decision_id=request.routing_decision_id,
                routing_policy_version=request.routing_policy_version,
                reservation_id=ticket.id,
                event_callback=request.event_callback,
                metadata=request.metadata,
            )

            result = await adapter.execute(bound_request)

            # 5. Success Path: Record token usage & commit reservation atomically
            usage = TokenUsage(
                input_tokens=result.input_tokens,
                output_tokens=result.output_tokens,
                origin=result.token_usage_origin,
            )

            inv_record = self.usage_meter.create_invocation_record(
                project_id=request.project_id,
                graph_version=request.graph_version,
                run_id=request.run_id,
                provider=request.selected_provider,
                model=request.selected_model,
                category=request.category,
                usage=usage,
                latency_ms=result.latency_ms,
                task_id=request.task_id,
                routing_policy_version=request.routing_policy_version,
                reservation_id=ticket.id,
                metadata=request.metadata,
            )

            self.budget_guard.commit_reservation(ticket.id, inv_record)
            return result

        except (ProviderMismatchError, ProviderConfigurationError, ProviderAuthenticationError) as e:
            # Confirmed non-dispatch prior to API execution: release reservation
            self.budget_guard.release_reservation(ticket.id, reason=f"Pre-dispatch configuration failure: {e}")
            raise

        except (ProviderTimeoutError, ProviderExecutionError) as e:
            # Ambiguous post-dispatch failure: retain reservation in RECONCILIATION_REQUIRED
            self.budget_guard.mark_reconciliation_required(
                ticket.id, reason=f"Ambiguous post-dispatch failure: {e}"
            )
            raise

        except Exception as e:
            # Catch-all ambiguous crash: retain reservation in RECONCILIATION_REQUIRED
            self.budget_guard.mark_reconciliation_required(
                ticket.id, reason=f"Unrecognized runtime crash during invocation: {e}"
            )
            raise ProviderExecutionError(
                f"Execution failed unexpectedly: {e}",
                provider=request.selected_provider,
                model=request.selected_model,
            )
