"""Multi-Task Graph Scheduler executing approved task graphs sequentially (concurrency=1)."""

import asyncio
import time
import inspect
from typing import Callable, Any
from src.persistence.repository import PersistenceRepository
from src.runtime.interface import AgentRuntime
from src.verification.engine import VerificationEngine
from src.verification.models import VerificationSpec, VerificationStatus
from src.checkpoints.manager import CheckpointManager
from src.checkpoints.recovery import ThreeTierRecoveryEngine
from src.checkpoints.models import RecoveryStatus, WorkspaceOwnership
from src.tasks.graph import TaskGraph, GraphStatus, TaskStatus
from src.tasks.models import Task
from src.tasks.run import RunStatus
from src.observability.events import (
    OrchestrationEvent,
    OrchestrationEventType,
    utc_now_iso,
)
from src.scheduler.models import (
    GraphExecutionStatus,
    GraphExecutionResult,
    UnauthorizedGraphExecutionError,
)
from src.scheduler.prompt import build_task_execution_prompt
from src.scheduler.single_task_loop import SingleTaskExecutionLoop, BudgetExhaustedError
from src.diagnostics.models import FailureClass, RemediationStatus, INT5_K_MAX
from src.diagnostics.analyzer import DiagnosticAnalyzer
from src.discovery.models import (
    DiscoveredTaskSpec,
    DiscoveryProposal,
    DiscoveryRelationship,
    DiscoveryError,
    DiscoveryAuthorizationRequiredError,
)
from src.discovery.engine import TaskDiscoveryEngine
from src.tasks.models import TaskPriority
from src.routing.router import ModelRouter
from src.runtime.executor import VerifiedModelExecutor
from src.constitution.models import ConstitutionSpec
from src.constitution.loader import ConstitutionLoader
from src.worktree.manager import WorktreeManager
from src.worktree.models import IntegrationPolicy, CleanupPolicy, WorktreeLifecycleState
from src.economics.budget_guard import BudgetGuard
from src.economics.estimator import (
    AdmissionVerdict,
    BudgetAdmissionDecision,
    BudgetStrategy,
    TaskCostEstimator,
)


class GraphExecutionScheduler:
    """Deterministic, sequential multi-task graph execution engine."""

    def __init__(
        self,
        repository: PersistenceRepository,
        runtime: AgentRuntime,
        verification_engine: VerificationEngine,
        checkpoint_manager: CheckpointManager,
        recovery_engine: ThreeTierRecoveryEngine | None = None,
        single_task_loop: SingleTaskExecutionLoop | None = None,
        event_listener: Callable[[OrchestrationEvent], None] | None = None,
        diagnostic_analyzer: DiagnosticAnalyzer | None = None,
        discovery_engine: TaskDiscoveryEngine | None = None,
        model_router: ModelRouter | None = None,
        model_executor: VerifiedModelExecutor | None = None,
        constitution_loader: ConstitutionLoader | None = None,
        constitution_spec: ConstitutionSpec | None = None,
        enable_int5_recovery: bool = False,
        max_repair_attempts: int = 1,
        worktree_manager: WorktreeManager | None = None,
        integration_policy: IntegrationPolicy = IntegrationPolicy.MANUAL_REVIEW,
        cleanup_policy: CleanupPolicy = CleanupPolicy.PRUNE_COMPLETED,
        worker_bridge: Any | None = None,
        distributed_gate: Any | None = None,
        distributed_coordinator: Any | None = None,
        budget_guard: BudgetGuard | None = None,
        cost_estimator: TaskCostEstimator | None = None,
        doc_engine: Any | None = None,
    ):
        self.repository = repository
        self.runtime = runtime
        self.verification_engine = verification_engine
        self.checkpoint_manager = checkpoint_manager
        self.recovery_engine = recovery_engine or ThreeTierRecoveryEngine(repository)
        self.diagnostic_analyzer = diagnostic_analyzer or DiagnosticAnalyzer()
        self.discovery_engine = discovery_engine or TaskDiscoveryEngine(repository)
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
        self.distributed_gate = distributed_gate
        self.distributed_coordinator = distributed_coordinator
        self.budget_guard = budget_guard
        self.cost_estimator = cost_estimator
        self.doc_engine = doc_engine
        self.single_task_loop = single_task_loop or SingleTaskExecutionLoop(
            repository=repository,
            runtime=runtime,
            verification_engine=verification_engine,
            checkpoint_manager=checkpoint_manager,
            event_listener=event_listener,
            diagnostic_analyzer=self.diagnostic_analyzer,
            model_router=model_router,
            model_executor=model_executor,
            constitution_loader=constitution_loader,
            constitution_spec=constitution_spec,
            enable_int5_recovery=enable_int5_recovery,
            max_repair_attempts=self.max_repair_attempts,
            worktree_manager=worktree_manager,
            integration_policy=integration_policy,
            cleanup_policy=cleanup_policy,
            worker_bridge=worker_bridge,
        )
        self.event_listener = event_listener

    def _evaluate_task_budget_admission(
        self,
        task: Task,
        project_id: str,
        version: int,
        budget_strategy: BudgetStrategy,
    ) -> BudgetAdmissionDecision | None:
        """Evaluates pre-flight USD and token budget admission prior to worktree allocation."""
        if not hasattr(self.repository, "get_budget_by_project") or not hasattr(
            self.repository, "get_project_total_spend"
        ):
            return None

        budget = self.repository.get_budget_by_project(project_id)
        guard = self.budget_guard
        if budget is None and guard is None:
            return None
        if guard is None:
            guard = BudgetGuard(repository=self.repository)

        estimator = self.cost_estimator or TaskCostEstimator(
            pricing_registry=guard.pricing_registry,
            model_router=self.model_router,
        )
        historical: list[Any] | None = None
        if hasattr(self.repository, "get_model_invocations_for_project"):
            try:
                historical = self.repository.get_model_invocations_for_project(project_id)
            except Exception:
                historical = None

        remaining = guard.get_remaining_budget(project_id, version)
        return estimator.evaluate_admission(
            task=task,
            remaining=remaining,
            strategy=budget_strategy,
            historical_invocations=historical,
        )

    def _run_doc_audit_fallback(
        self,
        project_id: str,
        version: int,
        workspace_path: str,
        task_id: str = "",
    ) -> bool:
        """Runs deterministic zero-token documentation audit when code tasks are budget-deferred."""
        if self.doc_engine is None:
            return False
        try:
            report = self.doc_engine.audit_and_persist(
                workspace_path=workspace_path,
                project_id=project_id,
                graph_version=version,
                execute_snippets=False,
            )
            overall = getattr(getattr(report, "overall_status", None), "value", "COMPLETED")
            self._emit(
                OrchestrationEventType.BUDGET_PIVOT,
                task_id=task_id,
                payload={
                    "action": "DOC_AUDIT_FALLBACK",
                    "doc_audit_status": overall,
                    "cost_usd": 0.0,
                    "reason": "Executed deterministic $0 documentation audit while heavy tasks remain paused.",
                },
            )
            return True
        except Exception:
            return False


    def _emit(
        self,
        event_type: OrchestrationEventType,
        task_id: str = "",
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

    async def _try_execute_distributed_task(
        self,
        task: Task,
        workspace_path: str,
        commands: list[str],
        prompt: str,
        timeout_seconds: float,
        require_distributed: bool,
    ) -> Task | None:
        """Dispatches a task over mTLS to an online distributed worker when cluster gate is active."""
        coord = self.distributed_coordinator
        if coord is None or not hasattr(coord, "dispatch_remote_task"):
            return None
        if not coord.node_registry.list_online_nodes():
            if require_distributed:
                raise RuntimeError("Distributed execution required but no online worker nodes are available.")
            return None

        t = self.repository.get_task(task.id) or task
        if t.status == TaskStatus.PENDING:
            self.repository.transition_task_status(t.id, TaskStatus.READY)
            t = self.repository.get_task(t.id) or t
        if t.status == TaskStatus.READY:
            self.repository.transition_task_status(t.id, TaskStatus.RUNNING)
            t = self.repository.get_task(t.id) or t

        try:
            res = await asyncio.to_thread(
                coord.dispatch_remote_task,
                task_id=t.id,
                workspace_path=workspace_path,
                commands=commands,
                prompt=prompt,
                timeout_seconds=timeout_seconds,
            )
        except Exception as exc:
            if require_distributed:
                self.repository.transition_task_status(t.id, TaskStatus.FAILED)
                reloaded = self.repository.get_task(t.id) or t
                meta = dict(reloaded.metadata or {})
                meta["distributed_error"] = str(exc)
                reloaded.metadata = meta
                self.repository.update_task(reloaded)
                return reloaded
            return None

        passed = bool(res.get("passed"))
        if t.status == TaskStatus.RUNNING:
            self.repository.transition_task_status(t.id, TaskStatus.VERIFYING)
        next_status = TaskStatus.COMPLETED if passed else TaskStatus.FAILED
        self.repository.transition_task_status(t.id, next_status)
        reloaded = self.repository.get_task(t.id) or t
        meta = dict(reloaded.metadata or {})
        meta["distributed_node_id"] = res.get("node_id")
        meta["distributed_evidence_hash"] = res.get("evidence_hash")
        meta["distributed_status"] = res.get("status")
        reloaded.metadata = meta
        self.repository.update_task(reloaded)
        self._emit(
            OrchestrationEventType.VERIFICATION_PASSED if passed else OrchestrationEventType.VERIFICATION_FAILED,
            task_id=t.id,
            payload={
                "distributed_node_id": res.get("node_id"),
                "evidence_hash": res.get("evidence_hash"),
                "passed": passed,
            },
        )
        return reloaded

    def reconcile_graph_state(self, project_id: str, version: int, workspace_path: str) -> None:
        """Reconciles interrupted/crashed task states across the graph based on evidence hierarchy."""
        graph = self.repository.get_graph(project_id, version)
        if not graph:
            return

        self._emit(
            OrchestrationEventType.GRAPH_RECOVERY_STARTED,
            task_id="",
            payload={"project_id": project_id, "version": version},
        )

        # 1. Startup reconciliation of orphaned worktrees (Safety Priority A)
        wt_mgr = self.worktree_manager or (getattr(self.single_task_loop, "worktree_manager", None) if self.single_task_loop else None)
        if wt_mgr and wt_mgr.is_git_repository(workspace_path):
            try:
                wt_mgr.reconcile_orphaned_worktrees(workspace_path)
            except Exception:
                pass

        for task_id, task in graph.tasks.items():
            # Reconcile stale ACTIVE runs from interrupted/crashed executions
            try:
                active_runs = self.repository.get_runs_for_task(task_id)
                for r in active_runs:
                    if r.status == RunStatus.ACTIVE:
                        self.repository.update_run_status(r.id, RunStatus.FAILED)
            except Exception:
                pass

            # Check if Git integration already succeeded before the crash
            wt_meta = self.repository.get_worktree(task_id) if self.repository else None
            if wt_meta and wt_meta.lifecycle_state == WorktreeLifecycleState.INTEGRATED:
                if task.status not in (TaskStatus.INTEGRATED, TaskStatus.COMPLETED):
                    self.repository.transition_task_status(task_id, TaskStatus.INTEGRATED)
                continue

            if task.status == TaskStatus.RUNNING:
                chk = self.repository.get_latest_checkpoint_for_task(task_id)
                if chk:
                    self.checkpoint_manager.reconcile_git_workspace(chk, current_workspace_path=workspace_path)
                self.repository.transition_task_status(task_id, TaskStatus.PAUSED)
                self.repository.transition_task_status(task_id, TaskStatus.READY)

            elif task.status == TaskStatus.VERIFYING:
                chk = self.repository.get_latest_checkpoint_for_task(task_id)
                verif = self.repository.get_latest_verification_result(task_id)
                chk_hash = (chk.evidence_hash or (chk.metadata or {}).get("evidence_hash")) if chk else ""
                verif_hash = (verif.evidence_hash or (verif.metadata or {}).get("evidence_hash")) if verif else ""

                if verif and verif.passed and verif.status == VerificationStatus.PASS and chk and chk_hash and chk_hash == verif_hash:
                    # Verified evidence matches workspace -> mark COMPLETED
                    self.repository.transition_task_status(task_id, TaskStatus.COMPLETED)
                else:
                    if chk:
                        self.checkpoint_manager.reconcile_git_workspace(chk, current_workspace_path=workspace_path)
                    self.repository.transition_task_status(task_id, TaskStatus.FAILED)
                    self.repository.transition_task_status(task_id, TaskStatus.READY)

            elif task.status == TaskStatus.CHECKPOINTED:
                chk = self.repository.get_latest_checkpoint_for_task(task_id)
                if chk:
                    self.checkpoint_manager.reconcile_git_workspace(chk, current_workspace_path=workspace_path)
                self.repository.transition_task_status(task_id, TaskStatus.READY)

        self._emit(
            OrchestrationEventType.GRAPH_RECOVERY_COMPLETED,
            task_id="",
            payload={"project_id": project_id, "version": version},
        )

    async def run_graph(
        self,
        project_id: str,
        version: int,
        workspace_path: str,
        max_duration_seconds: float | None = None,
        workspace_lock: Any | None = None,
        stop_controller: Any | None = None,
        require_distributed: bool = False,
    ) -> GraphExecutionResult:
        """Executes an authorized task graph sequentially to completion or terminal state."""
        lock = workspace_lock
        own_lock = False
        if lock is None:
            if self.worktree_manager:
                lock = self.worktree_manager.workspace_lock(workspace_path)
            else:
                from src.worktree.lock import ProcessWorkspaceLock
                lock = ProcessWorkspaceLock(workspace_path)
            lock.acquire(project_id=project_id)
            own_lock = True

        try:
            return await self._run_graph_locked(
                project_id,
                version,
                workspace_path,
                max_duration_seconds=max_duration_seconds,
                workspace_lock=lock,
                stop_controller=stop_controller,
                require_distributed=require_distributed,
            )
        finally:
            if own_lock and lock:
                lock.release()

    async def _run_graph_locked(
        self,
        project_id: str,
        version: int,
        workspace_path: str,
        max_duration_seconds: float | None = None,
        workspace_lock: Any | None = None,
        stop_controller: Any | None = None,
        require_distributed: bool = False,
    ) -> GraphExecutionResult:
        start_time = time.time()
        start_iso = utc_now_iso()

        # 1. Authority / Authorization Boundary Check
        graph = self.repository.get_graph(project_id, version)
        if not graph:
            raise ValueError(f"TaskGraph for project '{project_id}' version {version} not found.")

        if graph.status in (GraphStatus.DRAFT, GraphStatus.REJECTED, GraphStatus.ARCHIVED):
            raise UnauthorizedGraphExecutionError(
                f"Cannot execute graph in status '{graph.status.value}'. "
                f"Graph must be APPROVED or ACTIVE by human review."
            )

        # 1b. Multi-node distributed gate check (fails closed only when require_distributed=True)
        dist_decision = None
        if self.distributed_gate is not None:
            dist_decision = self.distributed_gate.evaluate(require_distributed=require_distributed)
        elif require_distributed:
            from src.distributed.gate import DistributedExecutionGate
            dist_decision = DistributedExecutionGate().evaluate(require_distributed=True)

        # Transition APPROVED -> ACTIVE upon start
        if graph.status == GraphStatus.APPROVED:
            graph = self.repository.update_graph_status(project_id, version, GraphStatus.ACTIVE)

        self._emit(
            OrchestrationEventType.GRAPH_EXECUTION_STARTED,
            task_id="",
            payload={"project_id": project_id, "version": version, "total_tasks": len(graph.tasks)},
        )

        # 2. Crash Recovery / State Reconciliation
        self.reconcile_graph_state(project_id, version, workspace_path)

        # Reload clean graph after reconciliation
        graph = self.repository.get_graph(project_id, version)
        if not graph:
            raise ValueError(f"TaskGraph for project '{project_id}' version {version} could not be loaded.")

        tasks_completed: list[str] = [t.id for t in graph.tasks.values() if t.status in (TaskStatus.COMPLETED, TaskStatus.INTEGRATED)]
        tasks_failed: list[str] = [t.id for t in graph.tasks.values() if t.status == TaskStatus.FAILED]
        tasks_paused: list[str] = [t.id for t in graph.tasks.values() if t.status == TaskStatus.PAUSED]
        proj_obj = self.repository.get_project(project_id) if hasattr(self.repository, "get_project") else None
        proj_meta = (getattr(proj_obj, "metadata", None) or {}) if proj_obj else {}
        budget_strategy = BudgetStrategy.coerce(proj_meta.get("budget_strategy"))
        doc_audit_fallback_ran = False
        budget_exhausted = False
        security_paused = False
        operator_paused = False
        exit_reason = ""

        # 3. Main Sequential Scheduling Loop (concurrency = 1)
        while True:
            # Check cooperative operator cancel/pause signals
            if stop_controller is not None:
                is_cancelled = getattr(stop_controller, "is_cancelled", None)
                should_pause = getattr(stop_controller, "should_pause_after_task", None)
                if (callable(is_cancelled) and is_cancelled()) or (callable(should_pause) and should_pause()):
                    operator_paused = True
                    cancelled_now = callable(is_cancelled) and is_cancelled()
                    exit_reason = (
                        "Execution cancelled by operator."
                        if cancelled_now
                        else "Execution paused after task completion by operator."
                    )
                    self._emit(OrchestrationEventType.GRAPH_PAUSED, payload={"reason": exit_reason})
                    break

            # Check execution deadline / watchdog (Priority A)
            if max_duration_seconds is not None and (time.time() - start_time) >= max_duration_seconds:
                budget_exhausted = True
                exit_reason = f"Execution deadline exceeded ({max_duration_seconds}s limit reached)."
                self._emit(OrchestrationEventType.GRAPH_PAUSED, payload={"reason": exit_reason})
                break

            # Check execution budget limits
            budget = self.repository.get_budget_by_project(project_id)
            if budget and budget.attempts_consumed >= budget.max_attempts:
                budget_exhausted = True
                exit_reason = f"Execution budget attempts limit reached ({budget.max_attempts})."
                self._emit(OrchestrationEventType.GRAPH_PAUSED, payload={"reason": exit_reason})
                break

            # Query ready tasks strictly from TaskGraph
            ready_tasks = graph.get_ready_tasks()
            if not ready_tasks:
                # No more ready tasks -> exit scheduling loop to evaluate terminal state
                break

            # Pre-flight Budget Admission: Check -> Downgrade (Q1-A) -> Safe Defer & Pivot (Q2-A)
            current_task = None
            task_override: tuple[str, str, str] | None = None
            for candidate in ready_tasks:
                admission = self._evaluate_task_budget_admission(
                    task=candidate,
                    project_id=project_id,
                    version=version,
                    budget_strategy=budget_strategy,
                )
                if admission is None or admission.verdict == AdmissionVerdict.ADMIT_PRIMARY:
                    current_task = candidate
                    task_override = None
                    break

                if admission.verdict == AdmissionVerdict.ADMIT_DOWNGRADED:
                    current_task = candidate
                    if admission.selected_provider and admission.selected_model:
                        task_override = (
                            admission.selected_provider,
                            admission.selected_model,
                            admission.reason,
                        )
                        cand_meta = dict(candidate.metadata or {})
                        cand_meta["budget_downgrade"] = {
                            "from_provider": admission.downgraded_from_provider,
                            "from_model": admission.downgraded_from_model,
                            "to_provider": admission.selected_provider,
                            "to_model": admission.selected_model,
                            "reason": admission.reason,
                        }
                        candidate.metadata = cand_meta
                        self.repository.update_task(candidate)
                        self._emit(
                            OrchestrationEventType.BUDGET_PIVOT,
                            task_id=candidate.id,
                            payload={
                                "action": "DOWNGRADE_MODEL",
                                "from_provider": admission.downgraded_from_provider,
                                "from_model": admission.downgraded_from_model,
                                "to_provider": admission.selected_provider,
                                "to_model": admission.selected_model,
                                "estimated_cost_usd": admission.selected_estimate.estimated_cost_usd
                                if admission.selected_estimate
                                else 0.0,
                                "remaining_usd": admission.remaining_budget.remaining_usd,
                                "remaining_tokens": admission.remaining_budget.remaining_tokens,
                            },
                        )
                    break

                if budget_strategy == BudgetStrategy.STRICT_HALT:
                    budget_exhausted = True
                    exit_reason = admission.reason
                    if candidate.id not in tasks_paused:
                        tasks_paused.append(candidate.id)
                    self._emit(
                        OrchestrationEventType.BUDGET_PIVOT,
                        task_id=candidate.id,
                        payload={
                            "action": "HALT_LOW_BUDGET",
                            "verdict": admission.verdict.value,
                            "shortfall_usd": admission.shortfall_usd,
                            "shortfall_tokens": admission.shortfall_tokens,
                            "remaining_usd": admission.remaining_budget.remaining_usd,
                            "remaining_tokens": admission.remaining_budget.remaining_tokens,
                            "reason": admission.reason,
                        },
                    )
                    current_task = None
                    break

                # Safe Deferral before worktree allocation -> pause heavy task & try smaller ready tasks
                defer_meta = dict(candidate.metadata or {})
                defer_meta.update(
                    {
                        "budget_deferred": True,
                        "deferred_reason": admission.reason,
                        "verdict": admission.verdict.value,
                        "estimated_cost_usd": admission.primary_estimate.estimated_cost_usd,
                        "estimated_tokens": admission.primary_estimate.estimated_total_tokens,
                        "shortfall_usd": admission.shortfall_usd,
                        "shortfall_tokens": admission.shortfall_tokens,
                    }
                )
                candidate.metadata = defer_meta
                self.repository.update_task(candidate)
                if candidate.status in (TaskStatus.PENDING, TaskStatus.READY):
                    self.repository.transition_task_status(candidate.id, TaskStatus.PAUSED)
                    candidate.status = TaskStatus.PAUSED
                if candidate.id not in tasks_paused:
                    tasks_paused.append(candidate.id)
                self._emit(
                    OrchestrationEventType.BUDGET_PIVOT,
                    task_id=candidate.id,
                    payload={
                        "action": "DEFER_TASK",
                        "verdict": admission.verdict.value,
                        "shortfall_usd": admission.shortfall_usd,
                        "shortfall_tokens": admission.shortfall_tokens,
                        "estimated_cost_usd": admission.primary_estimate.estimated_cost_usd,
                        "estimated_tokens": admission.primary_estimate.estimated_total_tokens,
                        "remaining_usd": admission.remaining_budget.remaining_usd,
                        "remaining_tokens": admission.remaining_budget.remaining_tokens,
                        "reason": admission.reason,
                    },
                )

            if budget_exhausted:
                break

            if current_task is None:
                # All ready tasks were budget-deferred -> run deterministic $0 doc-audit fallback if available
                if not doc_audit_fallback_ran:
                    doc_audit_fallback_ran = self._run_doc_audit_fallback(
                        project_id=project_id,
                        version=version,
                        workspace_path=workspace_path,
                        task_id=tasks_paused[-1] if tasks_paused else "",
                    )
                budget_exhausted = True
                exit_reason = (
                    "Remaining budget insufficient for ready tasks; deferred heavy work and paused cleanly."
                )
                break
            self._emit(
                OrchestrationEventType.TASK_SELECTED,
                task_id=current_task.id,
                payload={"priority": current_task.priority.value, "attempt": current_task.attempt_count + 1},
            )

            # Build prompt with criteria, verification commands, prerequisites, previous diagnostics, and constitution
            eff_spec = self.constitution_spec
            if eff_spec is None:
                loader = self.constitution_loader or ConstitutionLoader(root_dir=workspace_path)
                eff_spec = loader.load_effective_spec(workspace_path=workspace_path, allow_fallback=True)

            repair_prompt = (current_task.metadata or {}).get("repair_prompt")
            diag = (current_task.metadata or {}).get("last_failure_diagnostic")
            if not (current_task.metadata or {}).get("repo_memory_context"):
                try:
                    from src.intelligence.repo_memory import RepoMemoryStore

                    mem_ctx = RepoMemoryStore(workspace_path).render_prompt_context()
                    if mem_ctx:
                        current_task.metadata = dict(current_task.metadata or {})
                        current_task.metadata["repo_memory_context"] = mem_ctx
                except Exception:
                    pass
            prompt = repair_prompt or build_task_execution_prompt(
                task=current_task,
                graph=graph,
                workspace_path=workspace_path,
                previous_diagnostic=diag,
                constitution_spec=eff_spec,
            )

            # Prepare verification specification
            commands_tuple = tuple(current_task.verification_commands) if current_task.verification_commands else ("pytest",)
            verif_spec = VerificationSpec(
                name=f"verif_{current_task.id}",
                commands=commands_tuple,
            )

            # Determine base_ref if dependent on prerequisite task
            base_ref = self._resolve_task_base_ref(current_task, graph, workspace_path)

            task_timeout = (current_task.metadata or {}).get("timeout_seconds")
            # Inspect single_task_loop.execute_task signature prior to execution to avoid
            # retrying on internal TypeErrors raised during task execution
            try:
                sig = inspect.signature(self.single_task_loop.execute_task)
                has_var_kwargs = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
            except (ValueError, TypeError):
                sig = None
                has_var_kwargs = False

            task_kwargs: dict[str, Any] = {
                "task_id": current_task.id,
                "verification_spec": verif_spec,
                "workspace_path": workspace_path,
                "instruction_prompt": prompt,
            }
            if sig is not None:
                if "base_ref" in sig.parameters or has_var_kwargs:
                    task_kwargs["base_ref"] = base_ref
                if "integration_policy" in sig.parameters or has_var_kwargs:
                    task_kwargs["integration_policy"] = self.integration_policy
                if "cleanup_policy" in sig.parameters or has_var_kwargs:
                    task_kwargs["cleanup_policy"] = self.cleanup_policy
                if "timeout_seconds" in sig.parameters or has_var_kwargs:
                    task_kwargs["timeout_seconds"] = task_timeout
                if "workspace_lock" in sig.parameters or has_var_kwargs:
                    task_kwargs["workspace_lock"] = workspace_lock
                if task_override is not None:
                    if "override_provider" in sig.parameters or has_var_kwargs:
                        task_kwargs["override_provider"] = task_override[0]
                    if "override_model" in sig.parameters or has_var_kwargs:
                        task_kwargs["override_model"] = task_override[1]
                    if "override_reason" in sig.parameters or has_var_kwargs:
                        task_kwargs["override_reason"] = task_override[2]
            else:
                task_kwargs.update({
                    "base_ref": base_ref,
                    "integration_policy": self.integration_policy,
                    "cleanup_policy": self.cleanup_policy,
                    "timeout_seconds": task_timeout,
                    "workspace_lock": workspace_lock,
                })

            try:
                executed_task = None
                if (
                    dist_decision is not None
                    and getattr(dist_decision, "enabled", False)
                    and self.distributed_coordinator is not None
                ):
                    executed_task = await self._try_execute_distributed_task(
                        task=current_task,
                        workspace_path=workspace_path,
                        commands=list(commands_tuple),
                        prompt=prompt,
                        timeout_seconds=float(task_timeout or 60.0),
                        require_distributed=require_distributed,
                    )
                if executed_task is None:
                    executed_task = await self.single_task_loop.execute_task(**task_kwargs)
            except BudgetExhaustedError:
                budget_exhausted = True
                exit_reason = "Execution budget limit exceeded during task execution."
                if current_task.id not in tasks_paused:
                    tasks_paused.append(current_task.id)
                break
            except Exception as ex:
                # Unexpected exception: transition through valid states to FAILED
                reloaded = self.repository.get_task(current_task.id)
                if reloaded and reloaded.status != TaskStatus.FAILED:
                    if reloaded.status == TaskStatus.PENDING:
                        self.repository.transition_task_status(current_task.id, TaskStatus.READY)
                    reloaded = self.repository.get_task(current_task.id)
                    if reloaded and reloaded.status == TaskStatus.READY:
                        self.repository.transition_task_status(current_task.id, TaskStatus.RUNNING)
                    reloaded = self.repository.get_task(current_task.id)
                    if reloaded and reloaded.status in (TaskStatus.RUNNING, TaskStatus.VERIFYING):
                        self.repository.transition_task_status(current_task.id, TaskStatus.FAILED)
                executed_task = self.repository.get_task(current_task.id)  # type: ignore

            # Update in-memory graph with authoritative persisted task
            reloaded_task = self.repository.get_task(current_task.id)
            if reloaded_task:
                graph.tasks[current_task.id] = reloaded_task

                # Check for discovery proposal in task metadata at defined scheduler boundary
                discovery_data = (reloaded_task.metadata or {}).pop("discovery_proposal", None) if reloaded_task.metadata else None
                if discovery_data and self.discovery_engine:
                    self.repository.update_task(reloaded_task)
                    try:
                        if isinstance(discovery_data, dict):
                            discovered_specs = []
                            for spec_dict in discovery_data.get("discovered_tasks", []):
                                priority_val = spec_dict.get("priority", "MEDIUM")
                                if isinstance(priority_val, str):
                                    try:
                                        p_enum = TaskPriority(priority_val.upper())
                                    except ValueError:
                                        p_enum = TaskPriority.MEDIUM
                                elif isinstance(priority_val, TaskPriority):
                                    p_enum = priority_val
                                else:
                                    p_enum = TaskPriority.MEDIUM

                                discovered_specs.append(
                                    DiscoveredTaskSpec(
                                        title=spec_dict["title"],
                                        description=spec_dict["description"],
                                        priority=p_enum,
                                        acceptance_criteria=tuple(spec_dict.get("acceptance_criteria", [])),
                                        verification_commands=tuple(spec_dict.get("verification_commands", [])),
                                        is_required=spec_dict.get("is_required", True),
                                        discovery_reason=spec_dict.get("discovery_reason", ""),
                                        metadata=spec_dict.get("metadata", {}),
                                    )
                                )
                            proposal = DiscoveryProposal(
                                project_id=project_id,
                                graph_version=version,
                                parent_task_id=current_task.id,
                                relationship=DiscoveryRelationship(discovery_data.get("relationship", "CHILD")),
                                discovered_tasks=tuple(discovered_specs),
                                proposed_by_run_id=discovery_data.get("run_id"),
                            )
                        else:
                            proposal = discovery_data

                        self._emit(
                            OrchestrationEventType.TASK_DISCOVERY_PROPOSED,
                            task_id=current_task.id,
                            payload={
                                "parent_task_id": current_task.id,
                                "relationship": proposal.relationship.value,
                                "task_count": len(proposal.discovered_tasks),
                                "fingerprint": proposal.fingerprint,
                            },
                        )

                        planning_budget = (
                            graph.planning_budget
                            if hasattr(graph, "planning_budget") and graph.planning_budget
                            else None
                        )
                        persisted_ids = self.discovery_engine.process_discovery(
                            proposal=proposal,
                            active_graph=graph,
                            planning_budget=planning_budget,
                        )

                        # Reload authoritative graph from SQLite after mutation
                        refreshed_graph = self.repository.get_graph(project_id, version)
                        if refreshed_graph:
                            graph = refreshed_graph

                        self._emit(
                            OrchestrationEventType.TASK_DISCOVERY_ACCEPTED,
                            task_id=current_task.id,
                            payload={
                                "parent_task_id": current_task.id,
                                "discovered_task_ids": persisted_ids,
                                "fingerprint": proposal.fingerprint,
                            },
                        )

                    except DiscoveryAuthorizationRequiredError as auth_err:
                        self._emit(
                            OrchestrationEventType.TASK_DISCOVERY_REQUIRES_AUTHORIZATION,
                            task_id=current_task.id,
                            payload={"reason": str(auth_err)},
                        )
                        security_paused = True
                        if current_task.id not in tasks_paused:
                            tasks_paused.append(current_task.id)
                        exit_reason = f"Discovered task requires human authorization: {auth_err}"
                        break

                    except DiscoveryError as disc_err:
                        self._emit(
                            OrchestrationEventType.TASK_DISCOVERY_REJECTED,
                            task_id=current_task.id,
                            payload={"reason": str(disc_err)},
                        )

                if reloaded_task.status in (
                    TaskStatus.COMPLETED,
                    TaskStatus.INTEGRATED,
                    TaskStatus.READY_FOR_INTEGRATION,
                ):
                    if current_task.id not in tasks_completed:
                        tasks_completed.append(current_task.id)
                    # Clear repair prompt on success
                    if reloaded_task.metadata and "repair_prompt" in reloaded_task.metadata:
                        reloaded_task.metadata.pop("repair_prompt", None)
                        self.repository.update_task(reloaded_task)
                    # Next loop iteration will automatically compute newly unlocked ready tasks

                elif reloaded_task.status == TaskStatus.INTEGRATION_CONFLICT:
                    if current_task.id not in tasks_failed:
                        tasks_failed.append(current_task.id)
                    # Propagate failures to downstream tasks
                    blocked_records = graph.propagate_failures()
                    for blocked_tid, blocker_id in blocked_records:
                        blocked_t = graph.tasks.get(blocked_tid)
                        if blocked_t:
                            self.repository.update_task(blocked_t)
                            if blocked_tid not in tasks_paused:
                                tasks_paused.append(blocked_tid)

                elif reloaded_task.status == TaskStatus.FAILED:
                    latest_failure = self.repository.get_latest_failure_for_task(
                        project_id, current_task.id, graph.version
                    )
                    failure_class = (
                        latest_failure.failure_class
                        if latest_failure
                        else self._classify_failure(reloaded_task, workspace_path)
                    )

                    repair_count = (reloaded_task.metadata or {}).get("repair_attempt_count", 0) if self.enable_int5_recovery else 0
                    if (
                        failure_class == FailureClass.CLASS_A_REPAIRABLE
                        and reloaded_task.attempt_count < reloaded_task.max_attempts
                        and (not self.enable_int5_recovery or repair_count < self.max_repair_attempts)
                        and (
                            latest_failure is None
                            or latest_failure.remediation_status not in (RemediationStatus.UNRESOLVED, RemediationStatus.ESCALATED)
                        )
                    ):
                        # Class A: Preserve workspace, synthesize diagnostic repair prompt, and reset to READY
                        prior_failures = self.repository.get_failures_for_task(
                            project_id, current_task.id, graph.version
                        )
                        if latest_failure:
                            synthesized_prompt = self.diagnostic_analyzer.generate_repair_prompt(
                                task=reloaded_task,
                                graph=graph,
                                workspace_path=workspace_path,
                                failure_record=latest_failure,
                                prior_failures=prior_failures[:-1] if len(prior_failures) > 1 else (),
                            )
                            reloaded_task.metadata = reloaded_task.metadata or {}
                            reloaded_task.metadata["repair_prompt"] = synthesized_prompt
                            reloaded_task.metadata["last_failure_diagnostic"] = (
                                f"{latest_failure.diagnostic.error_type}: {latest_failure.diagnostic.error_message}"
                            )
                            self.repository.update_task(reloaded_task)
                            self.repository.update_failure_remediation_status(
                                latest_failure.id, RemediationStatus.PENDING_RETRY
                            )

                        self.repository.transition_task_status(current_task.id, TaskStatus.READY)
                        graph.tasks[current_task.id] = self.repository.get_task(current_task.id)  # type: ignore
                        self._emit(
                            OrchestrationEventType.RETRY_SCHEDULED,
                            task_id=current_task.id,
                            payload={"attempt": reloaded_task.attempt_count + 1, "failure_class": failure_class.value},
                        )

                    elif failure_class == FailureClass.CLASS_B_CORRUPTED and reloaded_task.attempt_count < reloaded_task.max_attempts:
                        # Class B: Roll back workspace to pre-task baseline checkpoint, then retry
                        self._rollback_task_workspace(current_task.id, workspace_path)
                        if latest_failure:
                            self.repository.update_failure_remediation_status(
                                latest_failure.id, RemediationStatus.PENDING_RETRY
                            )
                        self.repository.transition_task_status(current_task.id, TaskStatus.READY)
                        graph.tasks[current_task.id] = self.repository.get_task(current_task.id)  # type: ignore
                        self._emit(
                            OrchestrationEventType.RETRY_SCHEDULED,
                            task_id=current_task.id,
                            payload={"attempt": reloaded_task.attempt_count + 1, "failure_class": failure_class.value, "rolled_back": True},
                        )

                    elif failure_class == FailureClass.CLASS_C_SECURITY:
                        # Class C: Security violation -> Halt loop immediately without retry
                        if latest_failure:
                            self.repository.update_failure_remediation_status(
                                latest_failure.id, RemediationStatus.ESCALATED
                            )
                        security_paused = True
                        if current_task.id not in tasks_paused:
                            tasks_paused.append(current_task.id)
                        exit_reason = f"Security / policy violation encountered in task '{current_task.id}'."
                        break

                    else:
                        # Terminal failure: attempts exhausted or unrepairable/unknown
                        if latest_failure:
                            self.repository.update_failure_remediation_status(
                                latest_failure.id, RemediationStatus.UNRESOLVED
                            )
                        if current_task.id not in tasks_failed:
                            tasks_failed.append(current_task.id)
                        
                        # Propagate failures to downstream tasks
                        blocked_records = graph.propagate_failures()
                        for blocked_tid, blocker_id in blocked_records:
                            blocked_t = graph.tasks.get(blocked_tid)
                            if blocked_t:
                                self.repository.update_task(blocked_t)
                                if blocked_tid not in tasks_paused:
                                    tasks_paused.append(blocked_tid)

                elif reloaded_task.status == TaskStatus.PAUSED:
                    if current_task.id not in tasks_paused:
                        tasks_paused.append(current_task.id)

        deferred_tasks = [t for t in graph.tasks.values() if (t.metadata or {}).get("budget_deferred")]
        if deferred_tasks and not doc_audit_fallback_ran and not budget_exhausted:
            doc_audit_fallback_ran = self._run_doc_audit_fallback(
                project_id=project_id,
                version=version,
                workspace_path=workspace_path,
                task_id=deferred_tasks[-1].id,
            )
            exit_reason = exit_reason or (
                "Completed fitting tasks within remaining budget; deferred heavy tasks and ran $0 doc audit."
            )

        # 4. Determine Terminal Status
        terminal_status = self._determine_terminal_status(
            graph,
            budget_exhausted,
            security_paused=security_paused,
            operator_paused=operator_paused,
        )
        duration = time.time() - start_time
        end_iso = utc_now_iso()

        if terminal_status == GraphExecutionStatus.COMPLETED:
            self._emit(OrchestrationEventType.GRAPH_COMPLETED, payload={"completed_tasks": len(tasks_completed)})
            exit_reason = exit_reason or "All tasks completed successfully."
        elif terminal_status == GraphExecutionStatus.FAILED:
            self._emit(OrchestrationEventType.GRAPH_FAILED, payload={"failed_tasks": len(tasks_failed)})
            exit_reason = exit_reason or "One or more tasks failed terminally and blocked progress."
        elif terminal_status == GraphExecutionStatus.PAUSED:
            self._emit(OrchestrationEventType.GRAPH_PAUSED, payload={"reason": exit_reason})
            exit_reason = exit_reason or "Execution paused."
        elif terminal_status == GraphExecutionStatus.BLOCKED:
            self._emit(OrchestrationEventType.GRAPH_BLOCKED, payload={"reason": "Dependency deadlock or unresolved state."})
            exit_reason = exit_reason or "No ready tasks exist and unresolved dependencies prevent progress."

        return GraphExecutionResult(
            project_id=project_id,
            graph_version=version,
            status=terminal_status,
            tasks_completed=tasks_completed,
            tasks_failed=tasks_failed,
            tasks_paused=tasks_paused,
            execution_duration_seconds=round(duration, 3),
            reason=exit_reason,
            started_at=start_iso,
            ended_at=end_iso,
        )

    def _classify_failure(self, task: Task, workspace_path: str) -> FailureClass:
        """Classifies task failure based on verification results and workspace diagnostics."""
        meta = task.metadata or {}
        if meta.get("security_violation") or meta.get("confinement_breach"):
            return FailureClass.CLASS_C_SECURITY

        if meta.get("workspace_corrupted") or meta.get("git_corrupted"):
            return FailureClass.CLASS_B_CORRUPTED

        if meta.get("infrastructure_error") or meta.get("auth_unavailable"):
            return FailureClass.CLASS_D_INFRASTRUCTURE

        # Default standard verification test failure is repairable (Class A)
        return FailureClass.CLASS_A_REPAIRABLE

    def _rollback_task_workspace(self, task_id: str, workspace_path: str) -> None:
        """Rolls back the workspace to the pre-task baseline checkpoint."""
        chk = self.repository.get_latest_checkpoint_for_task(task_id)
        if chk:
            self.checkpoint_manager.reconcile_git_workspace(chk, current_workspace_path=workspace_path)

    def _determine_terminal_status(
        self,
        graph: TaskGraph,
        budget_exhausted: bool,
        security_paused: bool = False,
        operator_paused: bool = False,
    ) -> GraphExecutionStatus:
        """Evaluates and returns the deterministic terminal execution status of the graph."""
        if budget_exhausted or security_paused or operator_paused:
            return GraphExecutionStatus.PAUSED

        all_tasks = list(graph.tasks.values())
        if all(
            t.status in (TaskStatus.COMPLETED, TaskStatus.INTEGRATED, TaskStatus.READY_FOR_INTEGRATION)
            for t in all_tasks
        ):
            return GraphExecutionStatus.COMPLETED

        any_failed = any(
            t.status in (TaskStatus.FAILED, TaskStatus.INTEGRATION_CONFLICT)
            for t in all_tasks
        )
        any_paused = any(
            t.status in (TaskStatus.PAUSED, TaskStatus.NEEDS_HUMAN)
            for t in all_tasks
        )
        any_pending = any(
            t.status in (TaskStatus.PENDING, TaskStatus.READY)
            for t in all_tasks
        )

        if any_failed:
            return GraphExecutionStatus.FAILED
        elif any_paused:
            return GraphExecutionStatus.PAUSED
        else:
            return GraphExecutionStatus.BLOCKED

    def _resolve_task_base_ref(self, task: Task, graph: TaskGraph, repo_path: str) -> str:
        """Determines the Git base reference for a task worktree, respecting dependency commits/branches."""
        dep_ids = graph.get_dependencies(task.id) if graph else set()
        if not dep_ids:
            return "HEAD"

        for dep_id in sorted(dep_ids, reverse=True):
            if self.worktree_manager:
                dep_wt = self.repository.get_worktree(dep_id)
                if dep_wt:
                    if dep_wt.branch and self.worktree_manager.branch_exists(repo_path, dep_wt.branch):
                        return dep_wt.branch
                    if dep_wt.commit_sha and self.worktree_manager.commit_exists(repo_path, dep_wt.commit_sha):
                        return dep_wt.commit_sha
                    # Prerequisite was recorded, but neither its branch nor its commit is reachable
                    raise ValueError(
                        f"Prerequisite task '{dep_id}' worktree branch '{dep_wt.branch}' "
                        f"and commit '{dep_wt.commit_sha}' are not reachable in Git."
                    )
        return "HEAD"
