"""Single Task Closed Execution Loop integrating domain transitions, runtime adapter, independent verification, and 3-tier checkpoints."""

import asyncio
import inspect
import json
import time
from typing import Callable, Any
import uuid
from src.agents.choreography import ChoreographyStatus
from src.agents.runtime_handlers import build_live_role_handlers, select_execution_strategy
from src.intelligence.repo_memory import RepoMemoryStore
from src.policies.docker_sandbox import ContainerSandboxRunner, resolve_execution_sandbox_mode
from src.persistence.repository import PersistenceRepository
from src.tasks.models import Task, TaskStatus, validate_task_transition
from src.tasks.run import Run, RunStatus
from src.runtime.interface import AgentRuntime
from src.verification.engine import VerificationEngine
from src.verification.models import VerificationSpec, VerificationStatus
from src.checkpoints.manager import CheckpointManager
from src.checkpoints.models import WorkspaceOwnership, RecoveryStatus
from src.observability.events import OrchestrationEvent, OrchestrationEventType, utc_now_iso
from src.diagnostics.analyzer import DiagnosticAnalyzer
from src.diagnostics.redaction import SecretRedactor
from src.routing.router import ModelRouter
from src.runtime.executor import VerifiedModelExecutor
from src.runtime.provider_models import ModelExecutionRequest
from src.runtime.models import AgentExecutionResult, RuntimeStatus
from src.runtime.events import AgentEvent
from src.constitution.models import ConstitutionSpec
from src.constitution.loader import ConstitutionLoader
from src.constitution.compiler import ContextInvariantCompiler
from src.constitution.validator import ConstitutionComplianceAuditor
from src.scheduler.prompt import build_task_execution_prompt
from src.diagnostics.models import FailureClass, RemediationStatus, INT5_K_MAX
from src.worktree.manager import WorktreeManager
from src.worktree.models import WorktreeLifecycleState, IntegrationPolicy, CleanupPolicy


class DuplicateExecutionError(RuntimeError):
    """Raised when an attempt is made to execute a task that already has an active running run."""


class BudgetExhaustedError(RuntimeError):
    """Raised when execution budget limit is exceeded."""


class SingleTaskExecutionLoop:
    """Orchestrates the deterministic closed execution loop for a single engineering task."""

    def __init__(
        self,
        repository: PersistenceRepository,
        runtime: AgentRuntime,
        verification_engine: VerificationEngine,
        checkpoint_manager: CheckpointManager,
        event_listener: Callable[[OrchestrationEvent], None] | None = None,
        diagnostic_analyzer: DiagnosticAnalyzer | None = None,
        model_router: ModelRouter | None = None,
        model_executor: VerifiedModelExecutor | None = None,
        constitution_loader: ConstitutionLoader | None = None,
        constitution_spec: ConstitutionSpec | None = None,
        enable_int5_recovery: bool = False,
        max_repair_attempts: int = INT5_K_MAX,
        worktree_manager: WorktreeManager | None = None,
        integration_policy: IntegrationPolicy = IntegrationPolicy.MANUAL_REVIEW,
        cleanup_policy: CleanupPolicy = CleanupPolicy.PRUNE_COMPLETED,
        worker_bridge: Any | None = None,
    ):
        self.repository = repository
        self.runtime = runtime
        self.verification_engine = verification_engine
        self.checkpoint_manager = checkpoint_manager
        self.event_listener = event_listener
        self.diagnostic_analyzer = diagnostic_analyzer or DiagnosticAnalyzer()
        self.model_router = model_router
        self.model_executor = model_executor
        self.constitution_loader = constitution_loader
        self.constitution_spec = constitution_spec
        self.enable_int5_recovery = enable_int5_recovery
        if max_repair_attempts < 0:
            raise ValueError(f"max_repair_attempts must be non-negative, got {max_repair_attempts}")
        self.max_repair_attempts = min(max_repair_attempts, 3)
        self.worktree_manager = worktree_manager
        self.integration_policy = integration_policy
        self.cleanup_policy = cleanup_policy
        self.worker_bridge = worker_bridge

    def _emit(
        self,
        event_type: OrchestrationEventType,
        task_id: str,
        run_id: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        """Emits an immutable structured orchestration event."""
        if self.event_listener:
            event = OrchestrationEvent(
                event_type=event_type,
                task_id=task_id,
                run_id=run_id,
                timestamp=utc_now_iso(),
                payload=payload or {},
            )
            self.event_listener(event)

    async def _execute_routed_model_request(
        self,
        *,
        task: Task,
        run_id: str,
        prompt_text: str,
        workspace_path: str,
        effective_timeout: float,
        event_callback: Callable[[AgentEvent], None],
        routed_decision: Any | None = None,
    ) -> tuple[AgentExecutionResult, Any]:
        """Dispatches a routed model request through VerifiedModelExecutor, bridging HTTP adapters with workspace tool actions."""
        decision = routed_decision or self.model_router.route_task(task, run_id=run_id)
        exec_request = ModelExecutionRequest(
            project_id=task.project_id,
            graph_version=task.graph_version,
            run_id=run_id,
            selected_provider=decision.selected_provider,
            selected_model=decision.selected_model,
            category=decision.category,
            risk_level=decision.risk_level,
            prompt_text=prompt_text,
            task_id=task.id,
            workspace_path=workspace_path,
            routing_decision_id=decision.id,
            routing_policy_version=decision.policy_version,
            event_callback=event_callback,
        )
        inv_start = time.perf_counter()
        from src.runtime.provider_adapter import (
            AgyCLIProviderAdapter,
            AntigravityProviderAdapter,
            GeminiCLIProviderAdapter,
            MockProviderRuntimeAdapter,
            ProviderRuntimeAdapter,
        )

        selected_adapter = None
        try:
            selected_adapter = self.model_executor.provider_registry.get_adapter(decision.selected_provider)
        except Exception:
            selected_adapter = None
        use_llm_action_bridge = (
            decision.selected_provider not in ("antigravity", "primary-sdk", "agy-cli", "gemini-cli", "mock")
            and isinstance(selected_adapter, ProviderRuntimeAdapter)
            and not isinstance(
                selected_adapter,
                (MockProviderRuntimeAdapter, AntigravityProviderAdapter, AgyCLIProviderAdapter, GeminiCLIProviderAdapter),
            )
        )
        try:
            if use_llm_action_bridge:
                from src.runtime.local_action_runtime import LocalWorkspaceActionRuntime
                from src.runtime.provider_adapter import ProviderRuntimeAdapter
                from src.runtime.resilient_runtime import LLMDrivenActionRuntime

                executor_ref = self.model_executor
                base_req = exec_request

                class _BudgetedExecutorProxy(ProviderRuntimeAdapter):
                    @property
                    def provider_name(self) -> str:
                        return base_req.selected_provider

                    async def check_health(self, model: str | None = None):
                        return await selected_adapter.check_health(model)

                    async def execute(self, turn_req: ModelExecutionRequest):
                        scoped_req = ModelExecutionRequest(
                            project_id=base_req.project_id,
                            graph_version=base_req.graph_version,
                            run_id=base_req.run_id,
                            selected_provider=base_req.selected_provider,
                            selected_model=base_req.selected_model,
                            category=base_req.category,
                            risk_level=base_req.risk_level,
                            prompt_text=turn_req.prompt_text,
                            task_id=base_req.task_id,
                            workspace_path=turn_req.workspace_path or base_req.workspace_path,
                            timeout_seconds=turn_req.timeout_seconds or base_req.timeout_seconds,
                            routing_decision_id=base_req.routing_decision_id,
                            routing_policy_version=base_req.routing_policy_version,
                            event_callback=event_callback,
                        )
                        return await executor_ref.execute_request(scoped_req)

                bridged_runtime = LLMDrivenActionRuntime(
                    provider_adapter=_BudgetedExecutorProxy(),
                    model_name=decision.selected_model,
                    workspace_action_runtime=LocalWorkspaceActionRuntime(),
                )
                runtime_result = await asyncio.wait_for(
                    bridged_runtime.execute_task(
                        prompt=prompt_text,
                        workspace_path=workspace_path,
                        timeout_seconds=effective_timeout,
                        event_callback=event_callback,
                    ),
                    timeout=effective_timeout,
                )
                latency_ms = (time.perf_counter() - inv_start) * 1000.0
                ok = runtime_result.status == RuntimeStatus.COMPLETED
                err_str = runtime_result.error_message or ""
            else:
                exec_result = await asyncio.wait_for(
                    self.model_executor.execute_request(exec_request),
                    timeout=effective_timeout,
                )
                latency_ms = (time.perf_counter() - inv_start) * 1000.0
                ok = exec_result.is_success
                err_str = exec_result.error_message or ""
                runtime_result = AgentExecutionResult(
                    status=RuntimeStatus.COMPLETED if exec_result.is_success else RuntimeStatus.FAILED,
                    text_output=exec_result.text_output,
                    prompt_tokens=exec_result.input_tokens,
                    candidates_tokens=exec_result.output_tokens,
                    total_tokens=exec_result.input_tokens + exec_result.output_tokens,
                    error_message=exec_result.error_message,
                )

            if hasattr(self.model_router, "record_execution_outcome"):
                self.model_router.record_execution_outcome(
                    provider=decision.selected_provider,
                    model=decision.selected_model,
                    latency_ms=latency_ms,
                    success=ok,
                    is_rate_limit="429" in str(err_str) or "rate" in str(err_str).lower(),
                    error_message=err_str,
                )
            self._emit(
                OrchestrationEventType.MODEL_INVOCATION_COMPLETED,
                task_id=task.id,
                run_id=run_id,
                payload={
                    "provider": decision.selected_provider,
                    "model": decision.selected_model,
                    "latency_ms": round(latency_ms, 2),
                    "success": ok,
                },
            )
            return runtime_result, decision
        except asyncio.TimeoutError:
            if hasattr(self.model_router, "record_execution_outcome"):
                self.model_router.record_execution_outcome(
                    provider=decision.selected_provider,
                    model=decision.selected_model,
                    latency_ms=effective_timeout * 1000.0,
                    success=False,
                    error_message="TimeoutError",
                )
            raise
        except Exception as err:
            if not isinstance(err, asyncio.CancelledError) and hasattr(self.model_router, "record_execution_outcome"):
                msg = str(err)
                self.model_router.record_execution_outcome(
                    provider=decision.selected_provider,
                    model=decision.selected_model,
                    latency_ms=(time.perf_counter() - inv_start) * 1000.0,
                    success=False,
                    is_rate_limit="429" in msg or "rate limit" in msg.lower(),
                    error_message=msg,
                )
            raise

    async def _safe_execute_runtime(
        self,
        prompt: str,
        workspace_path: str,
        timeout_seconds: float | None = None,
        event_callback: Any = None,
    ) -> AgentExecutionResult:
        """Invokes runtime.execute_task safely by inspecting parameter support prior to invocation.
        
        Prevents double-execution defects where internal TypeErrors during runtime execution
        would otherwise be mistaken for signature mismatches and retried.
        """
        try:
            sig = inspect.signature(self.runtime.execute_task)
            has_var_kwargs = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
            supports_timeout = "timeout_seconds" in sig.parameters or has_var_kwargs
        except (ValueError, TypeError):
            supports_timeout = True

        if supports_timeout:
            return await self.runtime.execute_task(
                prompt=prompt,
                workspace_path=workspace_path,
                timeout_seconds=timeout_seconds,
                event_callback=event_callback,
            )
        else:
            return await self.runtime.execute_task(
                prompt=prompt,
                workspace_path=workspace_path,
                event_callback=event_callback,
            )

    async def execute_task(
        self,
        task_id: str,
        verification_spec: VerificationSpec,
        workspace_path: str,
        workspace_ownership: WorkspaceOwnership = WorkspaceOwnership.ORCHESTRATOR_OWNED_WORKTREE,
        resume_if_checkpointed: bool = True,
        instruction_prompt: str | None = None,
        use_worktree: bool | None = None,
        base_ref: str = "HEAD",
        integration_policy: IntegrationPolicy | None = None,
        cleanup_policy: CleanupPolicy | None = None,
        timeout_seconds: float | None = None,
        workspace_lock: Any | None = None,
        override_provider: str | None = None,
        override_model: str | None = None,
        override_reason: str | None = None,
    ) -> Task:
        """Executes the full single-task closed loop."""
        # 1. Fetch Task from SQLite
        task = self.repository.get_task(task_id)
        if not task:
            raise ValueError(f"Task with ID '{task_id}' not found in persistence.")

        # Determine workspace isolation and Git worktree allocation
        wt_mgr = self.worktree_manager
        if use_worktree is True and wt_mgr is None:
            wt_mgr = WorktreeManager(repository=self.repository)

        # Acquire workspace lock if not already provided by outer orchestrator
        lock = workspace_lock
        own_lock = False
        if lock is None:
            if wt_mgr is not None:
                lock = wt_mgr.workspace_lock(workspace_path)
            else:
                from src.worktree.lock import ProcessWorkspaceLock
                lock = ProcessWorkspaceLock(workspace_path)
            lock.acquire(project_id=task.project_id)
            own_lock = True

        worker_rec = None
        if self.worker_bridge:
            try:
                worker_rec = self.worker_bridge.acquire_worker(task_id)
                if worker_rec:
                    self._emit(
                        OrchestrationEventType.WORKER_ALLOCATED,
                        task_id=task_id,
                        payload={"worker_id": worker_rec.worker_id, "username": worker_rec.username, "sid": worker_rec.sid},
                    )
                    self.worker_bridge.mark_worker_running(worker_rec.worker_id)
                    self._emit(
                        OrchestrationEventType.WORKER_RUNNING,
                        task_id=task_id,
                        payload={"worker_id": worker_rec.worker_id},
                    )
            except Exception:
                pass

        try:
            return await self._execute_task_internal(
                task=task,
                verification_spec=verification_spec,
                workspace_path=workspace_path,
                workspace_ownership=workspace_ownership,
                resume_if_checkpointed=resume_if_checkpointed,
                instruction_prompt=instruction_prompt,
                use_worktree=use_worktree,
                base_ref=base_ref,
                integration_policy=integration_policy,
                cleanup_policy=cleanup_policy,
                timeout_seconds=timeout_seconds,
                worker_rec=worker_rec,
                override_provider=override_provider,
                override_model=override_model,
                override_reason=override_reason,
            )
        finally:
            if self.worker_bridge and worker_rec:
                try:
                    res_state = self.worker_bridge.release_worker(
                        task_id=task_id,
                        worker_id=worker_rec.worker_id,
                    )
                    from src.policies.profile_reset import WorkerIdentityState
                    if res_state == WorkerIdentityState.AVAILABLE:
                        self._emit(
                            OrchestrationEventType.WORKER_RELEASED,
                            task_id=task_id,
                            payload={"worker_id": worker_rec.worker_id, "state": "AVAILABLE"},
                        )
                    elif res_state == WorkerIdentityState.QUARANTINED:
                        self._emit(
                            OrchestrationEventType.WORKER_QUARANTINED,
                            task_id=task_id,
                            payload={"worker_id": worker_rec.worker_id, "state": "QUARANTINED"},
                        )
                except Exception as ex:
                    self._emit(
                        OrchestrationEventType.WORKER_QUARANTINED,
                        task_id=task_id,
                        payload={"worker_id": worker_rec.worker_id, "error": str(ex)},
                    )
            if own_lock and lock:
                lock.release()

    async def _execute_task_internal(
        self,
        task: Task,
        verification_spec: VerificationSpec,
        workspace_path: str,
        workspace_ownership: WorkspaceOwnership = WorkspaceOwnership.ORCHESTRATOR_OWNED_WORKTREE,
        resume_if_checkpointed: bool = True,
        instruction_prompt: str | None = None,
        use_worktree: bool | None = None,
        base_ref: str = "HEAD",
        integration_policy: IntegrationPolicy | None = None,
        cleanup_policy: CleanupPolicy | None = None,
        timeout_seconds: float | None = None,
        worker_rec: Any | None = None,
        override_provider: str | None = None,
        override_model: str | None = None,
        override_reason: str | None = None,
    ) -> Task:
        wt_mgr = self.worktree_manager
        if use_worktree is True and wt_mgr is None:
            wt_mgr = WorktreeManager(repository=self.repository)

        should_use_worktree = False
        if wt_mgr is not None and wt_mgr.is_git_repository(workspace_path):
            if use_worktree is not False:
                should_use_worktree = True

        effective_workspace = workspace_path
        effective_ownership = workspace_ownership
        user_snapshot = None
        wt_meta = None

        if should_use_worktree and wt_mgr is not None:
            user_snapshot = wt_mgr.snapshot_user_repo(workspace_path)
            wt_meta = wt_mgr.allocate_worktree(
                repo_path=workspace_path,
                project_id=task.project_id,
                task_id=task.id,
                base_ref=base_ref,
                worker_user=worker_rec.username if worker_rec else "aeo-worker",
            )
            effective_workspace = wt_meta.worktree_path
            effective_ownership = WorkspaceOwnership.ORCHESTRATOR_OWNED_WORKTREE

        self._emit(
            OrchestrationEventType.TASK_SELECTED,
            task_id=task.id,
            payload={
                "status": task.status.value,
                "workspace_isolated": should_use_worktree,
                "effective_workspace": effective_workspace,
            },
        )

        # 2. Check ExecutionBudget
        if task.project_id:
            budget = self.repository.get_budget_by_project(task.project_id)
            if budget:
                if budget.attempts_consumed >= budget.max_attempts:
                    self._emit(
                        OrchestrationEventType.TASK_PAUSED,
                        task_id=task.id,
                        payload={"reason": "Budget attempts exhausted", "max_attempts": budget.max_attempts},
                    )
                    if task.status == TaskStatus.PENDING:
                        task = self.repository.transition_task_status(task.id, TaskStatus.READY)
                    if task.status == TaskStatus.READY:
                        task = self.repository.transition_task_status(task.id, TaskStatus.RUNNING)
                    if task.status == TaskStatus.RUNNING:
                        task = self.repository.transition_task_status(task.id, TaskStatus.PAUSED)
                    raise BudgetExhaustedError(f"Task '{task.id}' exceeded max attempts budget ({budget.max_attempts}).")

        # 3. Concurrency / Duplicate Execution Check
        active_runs = self.repository.get_runs_for_task(task.id)
        has_running_run = any(r.status == RunStatus.ACTIVE for r in active_runs)
        if has_running_run and not resume_if_checkpointed:
            raise DuplicateExecutionError(f"Task '{task.id}' already has an active run executing.")

        # 4. State Recovery Check (Tier A/B/C)
        if task.status in (TaskStatus.CHECKPOINTED, TaskStatus.PAUSED) and resume_if_checkpointed:
            latest_chk = self.checkpoint_manager.load_latest_checkpoint(task.id)
            if latest_chk:
                self._emit(OrchestrationEventType.RECOVERY_STARTED, task_id=task.id, payload={"checkpoint_id": latest_chk.id})
                rec_res = self.checkpoint_manager.reconcile_git_workspace(latest_chk, current_workspace_path=effective_workspace)
                self._emit(
                    OrchestrationEventType.RECOVERY_COMPLETED,
                    task_id=task.id,
                    payload={"status": rec_res.status.value, "safe_to_resume": rec_res.safe_to_resume},
                )
                if not rec_res.safe_to_resume:
                    self._emit(
                        OrchestrationEventType.TASK_PAUSED,
                        task_id=task.id,
                        payload={"reason": rec_res.diagnostic},
                    )
                    return task

            # Transition CHECKPOINTED/PAUSED -> READY
            task = self.repository.transition_task_status(task.id, TaskStatus.READY)

        elif task.status in (TaskStatus.PENDING, TaskStatus.FAILED):
            # Transition PENDING/FAILED -> READY
            task = self.repository.transition_task_status(task.id, TaskStatus.READY)

        # 5. Baseline Checkpoint Capture before Agent Runtime Execution
        baseline_chk = self.checkpoint_manager.create_checkpoint(
            task_id=task.id,
            workspace_path=effective_workspace,
            ownership=effective_ownership,
            task_state=task.status.value,
            attempt_count=task.attempt_count + 1,
            resume_notes="Baseline snapshot before agent execution",
        )
        self._emit(OrchestrationEventType.CHECKPOINT_CREATED, task_id=task.id, payload={"checkpoint_id": baseline_chk.id})

        # 6. Transition READY -> RUNNING & Persist Run in SQLite (Crash-safe persistence)
        run_id = str(uuid.uuid4())
        run = Run(
            id=run_id,
            project_id=task.project_id,
            target_task_id=task.id,
            status=RunStatus.ACTIVE,
            started_at=utc_now_iso(),
            worktree_path=effective_workspace if should_use_worktree else None,
            baseline_commit_sha=baseline_chk.git_commit_sha or None,
        )
        self.repository.create_run(run)
        task = self.repository.transition_task_status(task.id, TaskStatus.RUNNING)
        self._emit(OrchestrationEventType.TASK_STARTED, task_id=task.id, run_id=run_id, payload={"attempt": task.attempt_count})

        # 7. Execute Agent Runtime within Canonical Workspace Sandbox
        self._emit(OrchestrationEventType.RUNTIME_STARTED, task_id=task.id, run_id=run_id)

        # Resolve effective constitution specification
        eff_spec = self.constitution_spec
        if eff_spec is None:
            loader = self.constitution_loader or ConstitutionLoader(root_dir=effective_workspace)
            eff_spec = loader.load_effective_spec(workspace_path=effective_workspace, allow_fallback=True)

        if instruction_prompt:
            # Audit instruction prompt for attempted subversion
            ConstitutionComplianceAuditor.audit_prompt_text(instruction_prompt, fail_closed=True)
            if "[SYSTEM CONSTITUTION & NON-NEGOTIABLE INVARIANTS]" not in instruction_prompt:
                compiler = ContextInvariantCompiler(spec=eff_spec)
                compiled_const = compiler.compile_context()
                prompt_to_use = f"{compiled_const}\n\n{instruction_prompt}" if compiled_const else instruction_prompt
            else:
                prompt_to_use = instruction_prompt
        else:
            if not (task.metadata or {}).get("repo_memory_context"):
                try:
                    mem_ctx = RepoMemoryStore(workspace_path).render_prompt_context()
                    if mem_ctx:
                        task.metadata = dict(task.metadata or {})
                        task.metadata["repo_memory_context"] = mem_ctx
                except Exception:
                    pass
            prompt_to_use = build_task_execution_prompt(
                task=task,
                workspace_path=effective_workspace,
                constitution_spec=eff_spec,
            )

        def _on_runtime_event(agent_event: AgentEvent) -> None:
            try:
                sanitized_details = SecretRedactor.redact_structure(agent_event.details)
                extra_io: dict[str, Any] = {}
                if isinstance(sanitized_details, dict) and "io_direction" in sanitized_details:
                    extra_io = {
                        "io_direction": sanitized_details.get("io_direction"),
                        "channel": sanitized_details.get("channel"),
                        "text": sanitized_details.get("text"),
                    }
                self._emit(
                    OrchestrationEventType.RUNTIME_EVENT,
                    task_id=task.id,
                    run_id=run_id,
                    payload={
                        "event_type": agent_event.event_type.value,
                        "details": sanitized_details,
                        "timestamp": agent_event.timestamp,
                        **extra_io,
                    },
                )
            except Exception:
                pass

        effective_timeout = timeout_seconds or (task.metadata or {}).get("timeout_seconds") or 300.0
        proj_obj = self.repository.get_project(task.project_id) if self.repository else None
        proj_meta = dict(getattr(proj_obj, "metadata", None) or {}) if proj_obj else {}
        configured_strategy = str((task.metadata or {}).get("execution_strategy") or proj_meta.get("execution_strategy") or "single")
        configured_sandbox = str((task.metadata or {}).get("execution_sandbox") or proj_meta.get("execution_sandbox") or "worktree_local")

        try:
            resolved_sandbox, sandbox_detail = resolve_execution_sandbox_mode(configured_sandbox)
        except Exception as err:
            self.repository.update_run_status(run.id, RunStatus.FAILED)
            task = self.repository.transition_task_status(task.id, TaskStatus.FAILED)
            task = self.repository.get_task(task.id) or task
            task.metadata = task.metadata or {}
            task.metadata["runtime_error"] = SecretRedactor.redact(str(err))
            self.repository.update_task(task)
            self._emit(OrchestrationEventType.TASK_FAILED, task_id=task.id, run_id=run_id, payload={"reason": str(err)})
            return task

        container_runner: ContainerSandboxRunner | None = None
        if resolved_sandbox == "docker_container":
            container_runner = ContainerSandboxRunner(
                image=str(proj_meta.get("docker_image") or "python:3.11-slim"),
                network_mode=str(proj_meta.get("docker_network") or "none"),
            )

        # Resolve effective strategy via DynamicModelRouter complexity assessment when available
        routed_decision = None
        if self.model_router is not None:
            try:
                route_sig = inspect.signature(self.model_router.route_task)
                route_kwargs: dict[str, Any] = {"run_id": run_id}
                if (
                    override_provider
                    and override_model
                    and "override_provider" in route_sig.parameters
                    and "override_model" in route_sig.parameters
                ):
                    route_kwargs["override_provider"] = override_provider
                    route_kwargs["override_model"] = override_model
                    if "override_reason" in route_sig.parameters:
                        route_kwargs["override_reason"] = override_reason or "Budget-aware downgrade rescue"
                elif (override_provider or override_model) and "prefer_fallback" in route_sig.parameters:
                    route_kwargs["prefer_fallback"] = True
                try:
                    routed_decision = self.model_router.route_task(task, **route_kwargs)
                except Exception:
                    routed_decision = self.model_router.route_task(task, run_id=run_id)
                self._emit(
                    OrchestrationEventType.MODEL_ROUTED,
                    task_id=task.id,
                    run_id=run_id,
                    payload={
                        "provider": routed_decision.selected_provider,
                        "model": routed_decision.selected_model,
                        "category": routed_decision.category,
                        "risk_level": routed_decision.risk_level,
                        "complexity_tier": getattr(routed_decision, "complexity_tier", "STANDARD"),
                        "budget_downgraded": bool(override_provider and override_model),
                    },
                )
            except Exception:
                routed_decision = None

        eff_strategy = select_execution_strategy(
            configured_strategy,
            complexity_tier=getattr(routed_decision, "complexity_tier", None),
            risk_level=getattr(routed_decision, "risk_level", None),
        )

        if eff_strategy == "squad":
            inv_start = time.perf_counter()
            squad_choreographer = build_live_role_handlers(
                runtime=self.runtime,
                verification_engine=self.verification_engine,
                workspace_path=effective_workspace,
                verification_spec=verification_spec,
                base_prompt=prompt_to_use,
                event_emitter=lambda et, tid, p: self._emit(et, task_id=tid, run_id=run_id, payload=p),
                task_id=task.id,
                run_id=run_id,
                container_runner=container_runner,
            )
            squad_res = squad_choreographer.execute_team_lifecycle(
                task=task,
                project_id=task.project_id,
                run_id=run_id,
                initial_context={
                    "expected_files": list(
                        getattr(task, "expected_files", None)
                        or (task.metadata or {}).get("expected_files")
                        or ()
                    ),
                    "timeout_seconds": effective_timeout,
                },
            )
            if routed_decision is not None and hasattr(self.model_router, "record_execution_outcome"):
                self.model_router.record_execution_outcome(
                    provider=routed_decision.selected_provider,
                    model=routed_decision.selected_model,
                    latency_ms=(time.perf_counter() - inv_start) * 1000.0,
                    success=(squad_res.status == ChoreographyStatus.SUCCESS),
                    error_message=squad_res.error_message or "",
                )
            runtime_result = AgentExecutionResult(
                status=RuntimeStatus.COMPLETED if squad_res.status == ChoreographyStatus.SUCCESS else RuntimeStatus.FAILED,
                text_output=json.dumps(squad_res.to_dict()),
                total_tokens=int((squad_res.budget_summary or {}).get("tokens_used", 0)),
                error_message=squad_res.error_message,
            )
        elif self.model_router and self.model_executor:
            # Phase 4 Authoritative Execution Chain via shared helper
            try:
                runtime_result, decision = await self._execute_routed_model_request(
                    task=task,
                    run_id=run_id,
                    prompt_text=prompt_to_use,
                    workspace_path=effective_workspace,
                    effective_timeout=effective_timeout,
                    event_callback=_on_runtime_event,
                    routed_decision=routed_decision,
                )
            except asyncio.TimeoutError:
                try:
                    await self.runtime.cancel()
                except Exception:
                    pass
                runtime_result = AgentExecutionResult(
                    status=RuntimeStatus.FAILED,
                    text_output="",
                    error_message=f"Agent execution timed out after {effective_timeout}s",
                )
            except asyncio.CancelledError:
                try:
                    await self.runtime.cancel()
                except Exception:
                    pass
                self.repository.update_run_status(run.id, RunStatus.FAILED)
                if should_use_worktree and wt_mgr is not None:
                    eff_cleanup = cleanup_policy or self.cleanup_policy
                    wt_mgr.cleanup_worktree(task.id, repo_path=workspace_path, policy=eff_cleanup)
                raise
        else:
            try:
                inv_start = time.perf_counter()
                runtime_result = await asyncio.wait_for(
                    self._safe_execute_runtime(
                        prompt=prompt_to_use,
                        workspace_path=effective_workspace,
                        timeout_seconds=effective_timeout,
                        event_callback=_on_runtime_event,
                    ),
                    timeout=effective_timeout,
                )
                if routed_decision is not None and hasattr(self.model_router, "record_execution_outcome"):
                    self.model_router.record_execution_outcome(
                        provider=routed_decision.selected_provider,
                        model=routed_decision.selected_model,
                        latency_ms=(time.perf_counter() - inv_start) * 1000.0,
                        success=(runtime_result.status == RuntimeStatus.COMPLETED),
                        error_message=runtime_result.error_message or "",
                    )
            except asyncio.TimeoutError:
                if routed_decision is not None and hasattr(self.model_router, "record_execution_outcome"):
                    self.model_router.record_execution_outcome(
                        provider=routed_decision.selected_provider,
                        model=routed_decision.selected_model,
                        latency_ms=effective_timeout * 1000.0,
                        success=False,
                        error_message="TimeoutError",
                    )
                try:
                    await self.runtime.cancel()
                except Exception:
                    pass
                runtime_result = AgentExecutionResult(
                    status=RuntimeStatus.FAILED,
                    text_output="",
                    error_message=f"Agent execution timed out after {effective_timeout}s",
                )
            except asyncio.CancelledError:
                try:
                    await self.runtime.cancel()
                except Exception:
                    pass
                self.repository.update_run_status(run.id, RunStatus.FAILED)
                if should_use_worktree and wt_mgr is not None:
                    eff_cleanup = cleanup_policy or self.cleanup_policy
                    wt_mgr.cleanup_worktree(task.id, repo_path=workspace_path, policy=eff_cleanup)
                raise

        # 7b. Fail closed if the agent runtime itself failed, timed out, or hit a policy violation
        if runtime_result.status != RuntimeStatus.COMPLETED:
            runtime_err = SecretRedactor.redact(
                runtime_result.error_message or f"Runtime ended with status {runtime_result.status.value}"
            )
            self.repository.update_run_status(run.id, RunStatus.FAILED)
            task = self.repository.transition_task_status(task.id, TaskStatus.FAILED)
            task = self.repository.get_task(task.id) or task
            task.metadata = task.metadata or {}
            task.metadata["runtime_error"] = runtime_err
            task.metadata["first_pass_success"] = False
            task.metadata["final_success"] = False
            self.repository.update_task(task)
            self._emit(
                OrchestrationEventType.TASK_FAILED,
                task_id=task.id,
                run_id=run_id,
                payload={"reason": runtime_err, "runtime_status": runtime_result.status.value},
            )
            if should_use_worktree and wt_mgr is not None:
                eff_cleanup = cleanup_policy or self.cleanup_policy
                wt_mgr.cleanup_worktree(task.id, repo_path=workspace_path, policy=eff_cleanup)
            return task

        # 8. Transition RUNNING -> VERIFYING (Crash-safe persistence before independent verification)
        task = self.repository.transition_task_status(task.id, TaskStatus.VERIFYING)
        self._emit(OrchestrationEventType.VERIFICATION_STARTED, task_id=task.id, run_id=run_id)

        def _emit_verif_stream(stream_name: str, text_line: str) -> None:
            if not text_line:
                return
            is_input = stream_name == "input"
            self._emit(
                OrchestrationEventType.LIVE_IO,
                task_id=task.id,
                run_id=run_id,
                payload={
                    "event_type": "VERIFICATION_IO",
                    "io_direction": "input" if is_input else "output",
                    "channel": "verify_cmd" if is_input else stream_name,
                    "text": SecretRedactor.redact(text_line),
                },
            )

        # 9. Independent Subprocess Verification (Never relying on agent claims)
        verif_sig = inspect.signature(self.verification_engine.execute_verification)
        verif_kwargs: dict[str, Any] = {
            "task_id": task.id,
            "spec": verification_spec,
            "workspace_boundary": effective_workspace,
            "run_id": run_id,
        }
        if "container_runner" in verif_sig.parameters and container_runner is not None:
            verif_kwargs["container_runner"] = container_runner
        if "stream_callback" in verif_sig.parameters:
            verif_kwargs["stream_callback"] = _emit_verif_stream
        verif_result = await self.verification_engine.execute_verification(**verif_kwargs)
        self.repository.create_verification_result(verif_result)
        self._emit(
            OrchestrationEventType.VERIFICATION_COMPLETED,
            task_id=task.id,
            run_id=run_id,
            payload={
                "passed": verif_result.passed,
                "status": verif_result.status.value,
                "evidence_hash": verif_result.evidence_hash,
            },
        )

        # 10. Post-Verification Checkpoint Capture (Before committing final task state)
        post_verif_chk = self.checkpoint_manager.create_checkpoint(
            task_id=task.id,
            run_id=run_id,
            workspace_path=effective_workspace,
            ownership=effective_ownership,
            task_state="VERIFYING",
            run_status=RunStatus.COMPLETED.value if verif_result.passed else RunStatus.FAILED.value,
            attempt_count=task.attempt_count,
            verification_result_id=verif_result.id,
            evidence_hash=verif_result.evidence_hash,
            resume_notes=f"Post-verification snapshot: status={verif_result.status.value}",
        )
        self._emit(OrchestrationEventType.CHECKPOINT_SAVED, task_id=task.id, run_id=run_id, payload={"checkpoint_id": post_verif_chk.id})

        # 11. Final Authoritative State Transition & INT-5 Diagnostic Recovery (K_MAX = 1)
        if verif_result.passed and verif_result.status == VerificationStatus.PASS:
            self.repository.update_run_status(run.id, RunStatus.COMPLETED)
            if should_use_worktree and wt_mgr is not None:
                wt_mgr.commit_worktree_changes(
                    task.id,
                    commit_message=f"aeo(task): {task.title or task.id}",
                )
                task = self.repository.transition_task_status(task.id, TaskStatus.COMPLETED_IN_WORKTREE)
                task = self.repository.transition_task_status(task.id, TaskStatus.VERIFIED)

                eff_policy = integration_policy or self.integration_policy
                target_br = (user_snapshot.initial_branch if user_snapshot else "") or "master"
                integ_res = wt_mgr.integrate_task(
                    task_id=task.id,
                    repo_path=workspace_path,
                    target_branch=target_br,
                    policy=eff_policy,
                )

                task = self.repository.transition_task_status(task.id, TaskStatus.READY_FOR_INTEGRATION)
                if integ_res.success and integ_res.integration_status == "INTEGRATED":
                    task = self.repository.transition_task_status(task.id, TaskStatus.INTEGRATED)
                elif integ_res.integration_status == "INTEGRATION_CONFLICT":
                    task = self.repository.transition_task_status(task.id, TaskStatus.INTEGRATION_CONFLICT)

                if not integ_res.success and integ_res.diagnostic:
                    task = self.repository.get_task(task.id) or task
                    task.metadata = task.metadata or {}
                    task.metadata["integration_diagnostic"] = integ_res.diagnostic
                    self.repository.update_task(task)

                eff_cleanup = cleanup_policy or self.cleanup_policy
                wt_mgr.cleanup_worktree(task.id, repo_path=workspace_path, policy=eff_cleanup)
            else:
                task = self.repository.transition_task_status(task.id, TaskStatus.COMPLETED)

            self.repository.mark_task_failures_repaired(task.project_id, task.id, task.graph_version)
            task = self.repository.get_task(task.id) or task
            task.metadata = task.metadata or {}
            task.metadata["first_pass_success"] = True
            task.metadata["is_recovered"] = False
            task.metadata["repair_attempt_count"] = 0
            task.metadata["final_success"] = True
            self.repository.update_task(task)
            try:
                if proj_meta.get("repo_memory_enabled", True) and verification_spec.commands:
                    RepoMemoryStore(workspace_path).record_verified_pattern(
                        task_id=task.id,
                        title=task.title or task.id,
                        verification_cmd=str(verification_spec.commands[0]),
                    )
            except Exception:
                pass
            self._emit(OrchestrationEventType.TASK_COMPLETED, task_id=task.id, run_id=run_id)
            return task

        # Initial Verification FAILED
        self.repository.update_run_status(run.id, RunStatus.FAILED)
        task = self.repository.transition_task_status(task.id, TaskStatus.FAILED)

        # Analyze and persist structured failure record
        failure_record = self.diagnostic_analyzer.analyze_verification_failure(
            task=task,
            project_id=task.project_id,
            graph_version=task.graph_version,
            verification_result=verif_result,
            run_id=run_id,
            attempt_number=task.attempt_count,
        )
        self.repository.create_failure_record(failure_record)

        # Evaluate INT-5 Bounded Diagnostic Recovery eligibility
        prior_task_failures = self.repository.get_failures_for_task(
            task.project_id, task.id, task.graph_version
        )
        prior_repairs_count = sum(
            1
            for f in prior_task_failures
            if f.remediation_status in (
                RemediationStatus.PENDING_RETRY,
                RemediationStatus.REPAIRED,
                RemediationStatus.UNRESOLVED,
            )
        )

        is_int5_eligible = (
            self.enable_int5_recovery
            and failure_record.failure_class == FailureClass.CLASS_A_REPAIRABLE
            and prior_repairs_count < self.max_repair_attempts
            and task.attempt_count < task.max_attempts
        )

        if is_int5_eligible:
            # Check BudgetGuard limit before repair dispatch
            if task.project_id:
                budget = self.repository.get_budget_by_project(task.project_id)
                if budget and budget.attempts_consumed >= budget.max_attempts:
                    self.repository.update_failure_remediation_status(
                        failure_record.id, RemediationStatus.UNRESOLVED
                    )
                    task.metadata = task.metadata or {}
                    task.metadata["first_pass_success"] = False
                    task.metadata["is_recovered"] = False
                    task.metadata["repair_attempt_count"] = 0
                    task.metadata["final_success"] = False
                    self.repository.update_task(task)
                    self._emit(
                        OrchestrationEventType.TASK_FAILED,
                        task_id=task.id,
                        run_id=run_id,
                        payload={
                            "reason": "Budget exhausted before INT-5 diagnostic repair attempt.",
                            "failure_id": failure_record.id,
                            "failure_class": failure_record.failure_class.value,
                        },
                    )
                    if should_use_worktree and wt_mgr is not None:
                        eff_cleanup = cleanup_policy or self.cleanup_policy
                        wt_mgr.cleanup_worktree(task.id, repo_path=workspace_path, policy=eff_cleanup)
                    return task

            # Schedule and execute bounded diagnostic repair attempt
            self.repository.update_failure_remediation_status(
                failure_record.id, RemediationStatus.PENDING_RETRY
            )
            self._emit(
                OrchestrationEventType.RETRY_SCHEDULED,
                task_id=task.id,
                payload={
                    "attempt": task.attempt_count + 1,
                    "failure_class": failure_record.failure_class.value,
                    "k_max": self.max_repair_attempts,
                },
            )

            # Synthesize minimal, actionable repair prompt
            repair_prompt = self.diagnostic_analyzer.generate_repair_prompt(
                task=task,
                graph=None,
                workspace_path=effective_workspace,
                failure_record=failure_record,
                prior_failures=prior_task_failures[:-1] if len(prior_task_failures) > 1 else (),
                constitution_spec=eff_spec,
            )

            # Baseline snapshot before repair execution
            repair_baseline_chk = self.checkpoint_manager.create_checkpoint(
                task_id=task.id,
                workspace_path=effective_workspace,
                ownership=effective_ownership,
                task_state="REPAIR_PENDING",
                attempt_count=task.attempt_count + 1,
                resume_notes="Baseline snapshot before INT-5 diagnostic repair execution",
            )
            self._emit(
                OrchestrationEventType.CHECKPOINT_CREATED,
                task_id=task.id,
                payload={"checkpoint_id": repair_baseline_chk.id},
            )

            # Transition FAILED -> READY -> RUNNING
            task = self.repository.transition_task_status(task.id, TaskStatus.READY)
            repair_run_id = str(uuid.uuid4())
            repair_run = Run(
                id=repair_run_id,
                project_id=task.project_id,
                target_task_id=task.id,
                status=RunStatus.ACTIVE,
                started_at=utc_now_iso(),
                worktree_path=effective_workspace if should_use_worktree else None,
                baseline_commit_sha=repair_baseline_chk.git_commit_sha or None,
            )
            self.repository.create_run(repair_run)
            task = self.repository.transition_task_status(task.id, TaskStatus.RUNNING)
            self._emit(
                OrchestrationEventType.TASK_STARTED,
                task_id=task.id,
                run_id=repair_run_id,
                payload={"attempt": task.attempt_count, "is_repair": True},
            )

            # Execute Model Repair
            repair_routed_decision = None
            try:
                if self.model_router and self.model_executor:
                    _, repair_routed_decision = await self._execute_routed_model_request(
                        task=task,
                        run_id=repair_run_id,
                        prompt_text=repair_prompt,
                        workspace_path=effective_workspace,
                        effective_timeout=effective_timeout,
                        event_callback=_on_runtime_event,
                    )
                else:
                    await asyncio.wait_for(
                        self._safe_execute_runtime(
                            prompt=repair_prompt,
                            workspace_path=effective_workspace,
                            timeout_seconds=effective_timeout,
                            event_callback=_on_runtime_event,
                        ),
                        timeout=effective_timeout,
                    )
            except asyncio.TimeoutError:
                if repair_routed_decision is None and routed_decision is not None and hasattr(self.model_router, "record_execution_outcome"):
                    self.model_router.record_execution_outcome(
                        provider=routed_decision.selected_provider,
                        model=routed_decision.selected_model,
                        latency_ms=effective_timeout * 1000.0,
                        success=False,
                        error_message="TimeoutError",
                    )
                try:
                    await self.runtime.cancel()
                except Exception:
                    pass
                repair_exc = TimeoutError(f"Repair execution timed out after {effective_timeout}s")
                self.repository.update_run_status(repair_run.id, RunStatus.FAILED)
                task = self.repository.transition_task_status(task.id, TaskStatus.FAILED)
                self.repository.update_failure_remediation_status(
                    failure_record.id, RemediationStatus.UNRESOLVED
                )
                task = self.repository.get_task(task.id) or task
                task.metadata = task.metadata or {}
                task.metadata["first_pass_success"] = False
                task.metadata["is_recovered"] = False
                task.metadata["repair_attempt_count"] = 1
                task.metadata["final_success"] = False
                self.repository.update_task(task)
                self._emit(
                    OrchestrationEventType.TASK_FAILED,
                    task_id=task.id,
                    run_id=repair_run_id,
                    payload={"error": str(repair_exc), "failure_id": failure_record.id, "remediation": "UNRESOLVED"},
                )
                if should_use_worktree and wt_mgr is not None:
                    eff_cleanup = cleanup_policy or self.cleanup_policy
                    wt_mgr.cleanup_worktree(task.id, repo_path=workspace_path, policy=eff_cleanup)
                raise repair_exc
            except asyncio.CancelledError:
                try:
                    await self.runtime.cancel()
                except Exception:
                    pass
                self.repository.update_run_status(repair_run.id, RunStatus.FAILED)
                if should_use_worktree and wt_mgr is not None:
                    eff_cleanup = cleanup_policy or self.cleanup_policy
                    wt_mgr.cleanup_worktree(task.id, repo_path=workspace_path, policy=eff_cleanup)
                raise
            except Exception as repair_exc:
                self.repository.update_run_status(repair_run.id, RunStatus.FAILED)
                task = self.repository.transition_task_status(task.id, TaskStatus.FAILED)
                self.repository.update_failure_remediation_status(
                    failure_record.id, RemediationStatus.UNRESOLVED
                )
                task = self.repository.get_task(task.id) or task
                task.metadata = task.metadata or {}
                task.metadata["first_pass_success"] = False
                task.metadata["is_recovered"] = False
                task.metadata["repair_attempt_count"] = 1
                task.metadata["final_success"] = False
                self.repository.update_task(task)
                self._emit(
                    OrchestrationEventType.TASK_FAILED,
                    task_id=task.id,
                    run_id=repair_run_id,
                    payload={"error": str(repair_exc), "failure_id": failure_record.id, "remediation": "UNRESOLVED"},
                )
                if should_use_worktree and wt_mgr is not None:
                    eff_cleanup = cleanup_policy or self.cleanup_policy
                    wt_mgr.cleanup_worktree(task.id, repo_path=workspace_path, policy=eff_cleanup)
                raise repair_exc

            # Transition RUNNING -> VERIFYING
            task = self.repository.transition_task_status(task.id, TaskStatus.VERIFYING)
            self._emit(
                OrchestrationEventType.VERIFICATION_STARTED,
                task_id=task.id,
                run_id=repair_run_id,
                payload={"is_repair": True},
            )

            # Independent Subprocess Verification of Repair
            if "container_runner" in verif_sig.parameters and container_runner is not None:
                repair_verif_result = await self.verification_engine.execute_verification(
                    task_id=task.id,
                    spec=verification_spec,
                    workspace_boundary=effective_workspace,
                    run_id=repair_run_id,
                    container_runner=container_runner,
                )
            else:
                repair_verif_result = await self.verification_engine.execute_verification(
                    task_id=task.id,
                    spec=verification_spec,
                    workspace_boundary=effective_workspace,
                    run_id=repair_run_id,
                )
            self.repository.create_verification_result(repair_verif_result)
            self._emit(
                OrchestrationEventType.VERIFICATION_COMPLETED,
                task_id=task.id,
                run_id=repair_run_id,
                payload={
                    "passed": repair_verif_result.passed,
                    "status": repair_verif_result.status.value,
                    "evidence_hash": repair_verif_result.evidence_hash,
                    "is_repair": True,
                },
            )

            post_repair_chk = self.checkpoint_manager.create_checkpoint(
                task_id=task.id,
                run_id=repair_run_id,
                workspace_path=effective_workspace,
                ownership=effective_ownership,
                task_state="VERIFYING",
                run_status=RunStatus.COMPLETED.value
                if repair_verif_result.passed
                else RunStatus.FAILED.value,
                attempt_count=task.attempt_count,
                verification_result_id=repair_verif_result.id,
                evidence_hash=repair_verif_result.evidence_hash,
                resume_notes=f"Post-repair verification snapshot: status={repair_verif_result.status.value}",
            )
            self._emit(
                OrchestrationEventType.CHECKPOINT_SAVED,
                task_id=task.id,
                run_id=repair_run_id,
                payload={"checkpoint_id": post_repair_chk.id},
            )

            if (
                repair_verif_result.passed
                and repair_verif_result.status == VerificationStatus.PASS
            ):
                self.repository.update_run_status(repair_run.id, RunStatus.COMPLETED)
                if should_use_worktree and wt_mgr is not None:
                    wt_mgr.commit_worktree_changes(
                        task.id,
                        commit_message=f"aeo(repair): {task.title or task.id}",
                    )
                    task = self.repository.transition_task_status(task.id, TaskStatus.COMPLETED_IN_WORKTREE)
                    task = self.repository.transition_task_status(task.id, TaskStatus.VERIFIED)

                    eff_policy = integration_policy or self.integration_policy
                    target_br = (user_snapshot.initial_branch if user_snapshot else "") or "master"
                    integ_res = wt_mgr.integrate_task(
                        task_id=task.id,
                        repo_path=workspace_path,
                        target_branch=target_br,
                        policy=eff_policy,
                    )

                    task = self.repository.transition_task_status(task.id, TaskStatus.READY_FOR_INTEGRATION)
                    if integ_res.success and integ_res.integration_status == "INTEGRATED":
                        task = self.repository.transition_task_status(task.id, TaskStatus.INTEGRATED)
                    elif integ_res.integration_status == "INTEGRATION_CONFLICT":
                        task = self.repository.transition_task_status(task.id, TaskStatus.INTEGRATION_CONFLICT)

                    if not integ_res.success and integ_res.diagnostic:
                        task = self.repository.get_task(task.id) or task
                        task.metadata = task.metadata or {}
                        task.metadata["integration_diagnostic"] = integ_res.diagnostic
                        self.repository.update_task(task)

                    eff_cleanup = cleanup_policy or self.cleanup_policy
                    wt_mgr.cleanup_worktree(task.id, repo_path=workspace_path, policy=eff_cleanup)
                else:
                    task = self.repository.transition_task_status(task.id, TaskStatus.COMPLETED)

                self.repository.update_failure_remediation_status(
                    failure_record.id, RemediationStatus.REPAIRED
                )
                self.repository.mark_task_failures_repaired(
                    task.project_id, task.id, task.graph_version
                )
                task = self.repository.get_task(task.id) or task
                task.metadata = task.metadata or {}
                task.metadata["first_pass_success"] = False
                task.metadata["is_recovered"] = True
                task.metadata["repair_attempt_count"] = prior_repairs_count + 1
                task.metadata["final_success"] = True
                self.repository.update_task(task)
                try:
                    if proj_meta.get("repo_memory_enabled", True):
                        RepoMemoryStore(workspace_path).record_postmortem(
                            task_id=task.id,
                            title=task.title or task.id,
                            lesson=f"Repaired {failure_record.failure_class.value} failure via INT-5 diagnosis.",
                        )
                except Exception:
                    pass
                self._emit(
                    OrchestrationEventType.TASK_COMPLETED,
                    task_id=task.id,
                    run_id=repair_run_id,
                    payload={"recovered": True, "repair_attempt": prior_repairs_count + 1},
                )
                return task
            else:
                self.repository.update_run_status(repair_run.id, RunStatus.FAILED)
                task = self.repository.transition_task_status(task.id, TaskStatus.FAILED)
                self.repository.update_failure_remediation_status(
                    failure_record.id, RemediationStatus.UNRESOLVED
                )
                task = self.repository.get_task(task.id) or task
                task.metadata = task.metadata or {}
                task.metadata["first_pass_success"] = False
                task.metadata["is_recovered"] = False
                task.metadata["repair_attempt_count"] = prior_repairs_count + 1
                task.metadata["final_success"] = False
                self.repository.update_task(task)
                self._emit(
                    OrchestrationEventType.TASK_FAILED,
                    task_id=task.id,
                    run_id=repair_run_id,
                    payload={
                        "reason": repair_verif_result.summary,
                        "failure_id": failure_record.id,
                        "remediation": "UNRESOLVED",
                        "repair_exhausted": True,
                    },
                )
                if should_use_worktree and wt_mgr is not None:
                    eff_cleanup = cleanup_policy or self.cleanup_policy
                    wt_mgr.cleanup_worktree(task.id, repo_path=workspace_path, policy=eff_cleanup)
                return task

        # Non-repairable or recovery not enabled
        if failure_record.failure_class == FailureClass.CLASS_C_SECURITY:
            self.repository.update_failure_remediation_status(
                failure_record.id, RemediationStatus.ESCALATED
            )
        elif self.enable_int5_recovery:
            self.repository.update_failure_remediation_status(
                failure_record.id, RemediationStatus.UNRESOLVED
            )

        task = self.repository.get_task(task.id) or task
        task.metadata = task.metadata or {}
        task.metadata["first_pass_success"] = False
        task.metadata["is_recovered"] = False
        task.metadata["repair_attempt_count"] = 0
        task.metadata["final_success"] = False
        self.repository.update_task(task)

        self._emit(
            OrchestrationEventType.TASK_FAILED,
            task_id=task.id,
            run_id=run_id,
            payload={
                "reason": verif_result.summary,
                "failure_id": failure_record.id,
                "failure_class": failure_record.failure_class.value,
                "error_type": failure_record.diagnostic.error_type,
            },
        )
        if should_use_worktree and wt_mgr is not None:
            eff_cleanup = cleanup_policy or self.cleanup_policy
            wt_mgr.cleanup_worktree(task.id, repo_path=workspace_path, policy=eff_cleanup)
        return task
