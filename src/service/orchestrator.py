"""Application service coordinating project planning, review, and graph execution."""

from typing import Any, Callable
from datetime import datetime, timezone
import json
import os
import re
import subprocess

from src.diagnostics.redaction import SecretRedactor
from src.intelligence.repo_memory import RepoMemoryStore
from src.policies.confinement import (
    canonicalize_path,
    get_sanitized_git_env,
    is_path_inside_workspace,
    is_sensitive_path,
)
from src.project.models import Project
from src.persistence.repository import PersistenceRepository
from src.planner.engine import PlanningEngine
from src.planner.models import PlannerRequest, PlannerResponse, PlanningBudget
from src.review.service import PlanReviewService
from src.review.identity import LocalOperatorIdentityProvider
from src.review.hasher import compute_canonical_graph_hash
from src.review.models import ReviewPresentation, PlanApprovalEvent
from src.scheduler.graph_scheduler import GraphExecutionScheduler
from src.scheduler.models import GraphExecutionResult, GraphExecutionStatus
from src.tasks.graph import TaskGraph, GraphStatus
from src.tasks.models import Task, TaskStatus
from src.verification.models import VerificationSpec, VerificationStatus
from src.observability.events import OrchestrationEvent, OrchestrationEventType
from src.constitution.loader import ConstitutionLoader
from src.constitution.validator import ConstitutionComplianceAuditor, ComplianceRiskLevel
from src.constitution.models import ConstitutionSpec
from src.documentation.engine import LivingDocumentationEngine
from src.documentation.models import DocumentationAuditReport, DocumentationClass, ReleaseGateReport
from src.documentation.release_gate import ReleaseVerificationGate
from src.economics.budget_guard import BudgetGuard
from src.economics.models import BudgetLimitMutationRecord
from src.routing.router import ModelRouter
from src.routing.models import RoutingDecision
from src.runtime.executor import VerifiedModelExecutor
from src.intelligence.analyzer import ExecutionIntelligenceEngine
from src.intelligence.models import ExecutionIntelligenceReport
from src.benchmarking.engine import BenchmarkExecutionEngine
from src.benchmarking.engine import BenchmarkExecutionEngine
from src.benchmarking.models import BenchmarkScorecard
from src.routing.models import CATEGORY_RISK_MAP, RiskLevel, TaskCategory
from src.routing.policy import RoutingPolicy, RoutingPolicyRegistry, build_canonical_v1_policy
from src.routing.governance_models import (
    GovernanceVerdict,
    PolicyApprovalEvent,
    PolicyProposal,
    PromotionCriteria,
)
from src.routing.governance import PolicyGovernanceEngine
from src.routing.governance_service import PolicyGovernanceService
from src.worktree.manager import WorktreeManager
from src.worktree.models import (
    IntegrationPolicy,
    CleanupPolicy,
    WorktreeLifecycleState,
    DirectMergeAuthorization,
)
from src.worktree.lock import ProcessWorkspaceLock, ConcurrentExecutionError
from src.service.models import (
    ProjectStatus,
    ProjectSummary,
    ProjectNotFoundError,
    InvalidProjectStateError,
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class OrchestratorService:
    """Thin application control-plane facade coordinating planning, review, and execution."""

    def __init__(
        self,
        repository: PersistenceRepository,
        planning_engine: PlanningEngine,
        review_service: PlanReviewService,
        scheduler: GraphExecutionScheduler,
        doc_engine: LivingDocumentationEngine | None = None,
        constitution_loader: ConstitutionLoader | None = None,
        event_sink: Callable[[OrchestrationEvent], None] | None = None,
        budget_guard: BudgetGuard | None = None,
        model_router: ModelRouter | None = None,
        model_executor: VerifiedModelExecutor | None = None,
        intelligence_engine: ExecutionIntelligenceEngine | None = None,
        benchmark_engine: BenchmarkExecutionEngine | None = None,
        governance_service: PolicyGovernanceService | None = None,
        governance_engine: PolicyGovernanceEngine | None = None,
        worktree_manager: WorktreeManager | None = None,
        integration_policy: IntegrationPolicy | None = None,
        cleanup_policy: CleanupPolicy | None = None,
        worker_bridge: Any | None = None,
        distributed_gate: Any | None = None,
        node_registry: Any | None = None,
        lease_manager: Any | None = None,
        distributed_dispatcher: Any | None = None,
        distributed_coordinator: Any | None = None,
    ) -> None:
        self.repository = repository
        self.planning_engine = planning_engine
        self.review_service = review_service
        self.scheduler = scheduler
        self.doc_engine = doc_engine
        self.constitution_loader = constitution_loader or ConstitutionLoader()
        self.event_sink = event_sink
        self.budget_guard = budget_guard
        if getattr(self.scheduler, "budget_guard", None) is None and self.budget_guard is not None:
            self.scheduler.budget_guard = self.budget_guard
        if getattr(self.scheduler, "doc_engine", None) is None and self.doc_engine is not None:
            self.scheduler.doc_engine = self.doc_engine
        self.worker_bridge = worker_bridge
        self.model_router = model_router
        self.model_executor = model_executor
        self.intelligence_engine = intelligence_engine
        self.benchmark_engine = benchmark_engine or (
            BenchmarkExecutionEngine(repository=self.repository, model_executor=self.model_executor)
            if self.model_executor
            else None
        )
        self.governance_service = governance_service or PolicyGovernanceService(
            policies_dir=".agent/policies",
            policy_registry=self.model_router.policy_registry if self.model_router else None,
            identity_provider=self.review_service.identity_provider if self.review_service else None,
            auditor=ConstitutionComplianceAuditor(),
        )
        self.governance_engine = governance_engine or PolicyGovernanceEngine(
            auditor=ConstitutionComplianceAuditor(),
        )
        if worktree_manager is not None:
            if not getattr(worktree_manager, "require_direct_merge_authorization", True) and not getattr(worktree_manager, "allow_unauthorized_direct_merge_for_testing", False):
                raise ValueError("Production OrchestratorService strictly forbids WorktreeManager with disabled direct-merge authorization.")
        self.worktree_manager = worktree_manager or WorktreeManager(repository=self.repository, require_direct_merge_authorization=True)
        self.integration_policy = integration_policy or IntegrationPolicy.MANUAL_REVIEW
        self.cleanup_policy = cleanup_policy or CleanupPolicy.PRUNE_COMPLETED
        self.distributed_gate_controller = distributed_gate
        self.node_registry = node_registry
        self.lease_manager = lease_manager
        self.distributed_dispatcher = distributed_dispatcher
        self.distributed_coordinator = distributed_coordinator


    def _emit(self, event_type: OrchestrationEventType, payload: dict[str, Any]) -> None:
        if self.event_sink:
            self.event_sink(OrchestrationEvent(event_type=event_type, task_id="", payload=payload))

    def _get_project_or_raise(self, project_id: str) -> Project:
        proj = self.repository.get_project(project_id)
        if not proj:
            raise ProjectNotFoundError(f"Project '{project_id}' not found.")
        return proj

    def _resolve_graph_version(self, project: Project, version: int | None = None) -> int:
        if version is not None:
            return version
        active_ver = (project.metadata or {}).get("active_graph_version")
        if active_ver is not None:
            return int(active_ver)
        versions = self.repository.list_graph_versions(project.id)
        if versions:
            return versions[-1].version
        return 1

    def create_project(
        self,
        name: str,
        root_path: str,
        specification: str,
        metadata: dict[str, Any] | None = None,
        org_id: str | None = None,
    ) -> Project:
        """Creates and persists a new engineering project."""
        if not name or not name.strip():
            raise ValueError("Project name cannot be empty.")
        if not root_path or not root_path.strip():
            raise ValueError("Project root path cannot be empty.")
        if not specification or not specification.strip():
            raise ValueError("Project specification cannot be empty.")

        clean_root = root_path.strip()
        allowed_roots_raw = os.environ.get("AEO_WORKSPACE_ROOTS", "").strip()
        if allowed_roots_raw:
            canon_root = canonicalize_path(clean_root)
            allowed_roots = [canonicalize_path(r.strip()) for r in allowed_roots_raw.split(os.pathsep) if r.strip()]
            if allowed_roots and not any(is_path_inside_workspace(canon_root, ar) for ar in allowed_roots):
                raise ValueError(
                    f"Project root_path '{clean_root}' is outside allowed AEO_WORKSPACE_ROOTS boundaries."
                )

        meta = dict(metadata) if metadata else {}
        sb = meta.get("execution_sandbox")
        if sb is not None and str(sb).strip():
            norm_sb = str(sb).strip().lower()
            if norm_sb not in ("worktree_local", "docker_container", "auto"):
                raise ValueError("execution_sandbox must be one of: worktree_local, docker_container, auto.")
            meta["execution_sandbox"] = norm_sb
        d_net = meta.get("docker_network")
        if d_net is not None and str(d_net).strip():
            norm_net = str(d_net).strip().lower()
            if norm_net not in ("none", "bridge"):
                raise ValueError("docker_network must be 'none' or 'bridge'.")
            meta["docker_network"] = norm_net
        d_img = meta.get("docker_image")
        if d_img is not None and str(d_img).strip():
            clean_img = str(d_img).strip()
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/@-]{0,254}", clean_img):
                raise ValueError(f"Invalid docker_image specification: '{clean_img}'.")
            meta["docker_image"] = clean_img

        proj = Project(
            name=name.strip(),
            root_path=clean_root,
            specification=specification.strip(),
            metadata=meta,
            org_id=org_id,
        )
        saved = self.repository.create_project(proj)
        self._emit(OrchestrationEventType.PROJECT_CREATED, {"project_id": saved.id, "name": saved.name})
        return saved

    def inspect_repository(self, project_id: str) -> dict[str, Any]:
        """Inspects the project repository tree, test files, and entrypoints.
        
        Returns a structured summary dictionary distinguishing observed facts from inferred assumptions.
        """
        project = self._get_project_or_raise(project_id)
        root_path = os.path.abspath(project.root_path)
        if not os.path.exists(root_path):
            return {
                "project_id": project_id,
                "root_path": root_path,
                "exists": False,
                "summary": f"Workspace directory '{root_path}' does not exist on disk.",
                "files": [],
                "test_files": [],
                "test_framework": None,
                "observed_facts": {"exists": False},
                "inferred_assumptions": {},
            }

        scanned_files: list[str] = []
        test_files: list[str] = []
        test_framework: str | None = None
        is_git_repo = os.path.isdir(os.path.join(root_path, ".git"))

        ignore_dirs = {
            ".git",
            ".aeo",
            "__pycache__",
            ".pytest_cache",
            "venv",
            ".venv",
            "node_modules",
            "dist",
            "build",
            ".mypy_cache",
            ".tox",
            "target",
        }
        secret_extensions = (".pem", ".key", ".pfx", ".p12", ".credentials", ".secret")

        for dirpath, dirnames, filenames in os.walk(root_path):
            dirnames[:] = [d for d in dirnames if d not in ignore_dirs and not d.startswith(".agent")]
            for f in filenames:
                lower_f = f.lower()
                # Exclude secrets and credentials from scanned context
                if lower_f.startswith(".env") or any(lower_f.endswith(ext) for ext in secret_extensions):
                    continue

                rel = os.path.relpath(os.path.join(dirpath, f), root_path).replace("\\", "/")
                scanned_files.append(rel)
                if "test" in lower_f or rel.startswith("tests/"):
                    test_files.append(rel)
                if lower_f in ("pytest.ini", "setup.cfg", "pyproject.toml") and not test_framework:
                    test_framework = "pytest"
                elif lower_f == "package.json" and not test_framework:
                    test_framework = "npm/jest"
                elif lower_f == "cargo.toml" and not test_framework:
                    test_framework = "cargo"
                elif lower_f == "go.mod" and not test_framework:
                    test_framework = "go test"

        if not test_framework and any(f.endswith(".py") for f in test_files):
            test_framework = "pytest"

        current_branch: str | None = None
        branch_inspection_error: str | None = None
        if is_git_repo:
            try:
                proc = subprocess.run(
                    ["git", "rev-parse", "--abbrev-ref", "HEAD"],
                    cwd=root_path,
                    capture_output=True,
                    text=True,
                    check=False,
                    env=get_sanitized_git_env(),
                )
                if proc.returncode == 0:
                    current_branch = proc.stdout.strip()
                else:
                    branch_inspection_error = proc.stderr.strip() or f"git exited with code {proc.returncode}"
            except (subprocess.SubprocessError, FileNotFoundError, OSError) as err:
                branch_inspection_error = str(err)

        observed_facts = {
            "is_git_repository": is_git_repo,
            "current_branch": current_branch,
            "branch_inspection_error": branch_inspection_error,
            "root_path": root_path,
            "total_files_discovered": len(scanned_files),
            "detected_test_framework": test_framework or "None",
            "sample_files": scanned_files[:15],
            "test_files": test_files[:10],
        }

        inferred_assumptions = {
            "default_verification_command": (
                "pytest" if test_framework == "pytest"
                else "cargo test" if test_framework == "cargo"
                else "go test ./..." if test_framework == "go test"
                else "npm test" if test_framework == "npm/jest"
                else "python -m unittest discover"
            ),
            "workspace_isolation_supported": is_git_repo,
        }

        summary_parts = [
            f"=== Repository Context for Project: {project.name} ({project_id}) ===",
            f"Observed Facts:",
            f"  - Repository root: {root_path}",
            f"  - Git repository: {'Yes' if is_git_repo else 'No'}",
            f"  - Current branch: {current_branch or 'N/A'}",
            f"  - Total files discovered: {len(scanned_files)}",
            f"  - Key files: {', '.join(scanned_files[:15])}" if scanned_files else "  - Key files: None (clean repository)",
            f"  - Detected test framework: {test_framework or 'None'}",
            f"  - Test files: {', '.join(test_files[:10])}" if test_files else "  - Test files: None",
            f"Inferred Assumptions:",
            f"  - Default verification command: {inferred_assumptions['default_verification_command']}",
            f"  - Workspace isolation: {'Git Worktrees' if is_git_repo else 'Direct Workspace'}",
        ]
        summary_text = "\n".join(summary_parts)

        return {
            "project_id": project_id,
            "root_path": root_path,
            "exists": True,
            "is_git_repository": is_git_repo,
            "current_branch": current_branch,
            "total_files": len(scanned_files),
            "files": scanned_files[:100],
            "test_files": test_files[:50],
            "test_framework": test_framework,
            "observed_facts": observed_facts,
            "inferred_assumptions": inferred_assumptions,
            "summary": summary_text,
        }

    async def generate_plan(
        self,
        project_id: str,
        budget: PlanningBudget | None = None,
        existing_repo_summary: str = "",
        metadata: dict[str, Any] | None = None,
    ) -> tuple[TaskGraph, PlannerResponse]:
        """Invokes PlanningEngine to generate and persist a DRAFT task graph for a project."""
        project = self._get_project_or_raise(project_id)
        self._emit(OrchestrationEventType.PROJECT_PLANNING_STARTED, {"project_id": project_id})

        effective_summary = existing_repo_summary
        if not effective_summary or not effective_summary.strip():
            inspection = self.inspect_repository(project_id)
            effective_summary = inspection.get("summary", "")

        try:
            mem_ctx = RepoMemoryStore(project.root_path).render_prompt_context()
            if mem_ctx:
                effective_summary = f"{effective_summary}\n\nRepository Memory & Conventions:\n{mem_ctx}"
        except Exception:
            pass

        saved_graph, response = await self.planning_engine.plan_project(
            project_id=project.id,
            specification=project.specification,
            existing_repo_summary=effective_summary,
            budget=budget,
            metadata=metadata,
        )

        # Update project active graph version
        meta = dict(project.metadata or {})
        meta["active_graph_version"] = saved_graph.version
        project.metadata = meta
        project.updated_at = _utc_now_iso()
        self.repository.update_project(project)

        self._emit(
            OrchestrationEventType.PROJECT_PLAN_READY,
            {"project_id": project_id, "version": saved_graph.version, "tasks_count": len(saved_graph.tasks)},
        )
        return saved_graph, response

    def get_plan(self, project_id: str, version: int | None = None) -> TaskGraph:
        """Retrieves a specific or active TaskGraph for the project."""
        project = self._get_project_or_raise(project_id)
        v = self._resolve_graph_version(project, version)
        graph = self.repository.get_graph(project_id, v)
        if not graph:
            raise ValueError(f"TaskGraph for project '{project_id}' version {v} not found.")
        return graph

    def get_plan_review(self, project_id: str, version: int | None = None) -> ReviewPresentation:
        """Presents an immutable review snapshot with canonical content hash."""
        self._get_project_or_raise(project_id)
        return self.review_service.present_plan(project_id, version)

    def approve_plan(
        self,
        project_id: str,
        version: int | None = None,
        expected_content_hash: str = "",
        notes: str = "",
        reviewer_name: str | None = None,
    ) -> tuple[TaskGraph, PlanApprovalEvent]:
        """Atomically approves a DRAFT graph when the content hash matches."""
        project = self._get_project_or_raise(project_id)
        ver = self._resolve_graph_version(project, version)
        if reviewer_name and isinstance(self.review_service.identity_provider, LocalOperatorIdentityProvider):
            self.review_service.identity_provider._override_id = reviewer_name

        graph, event = self.review_service.approve_plan(project_id, ver, expected_content_hash, notes)
        self._emit(
            OrchestrationEventType.PROJECT_APPROVED,
            {"project_id": project_id, "version": ver, "content_hash": expected_content_hash},
        )
        return graph, event

    def reject_plan(
        self,
        project_id: str,
        version: int | None = None,
        reason: str = "",
        expected_content_hash: str | None = None,
        reviewer_name: str | None = None,
    ) -> tuple[TaskGraph, PlanApprovalEvent]:
        """Rejects a DRAFT graph."""
        project = self._get_project_or_raise(project_id)
        ver = self._resolve_graph_version(project, version)
        if reviewer_name and isinstance(self.review_service.identity_provider, LocalOperatorIdentityProvider):
            self.review_service.identity_provider._override_id = reviewer_name

        hash_to_use = expected_content_hash
        if hash_to_use is None:
            graph = self.get_plan(project_id, ver)
            hash_to_use = compute_canonical_graph_hash(graph)

        return self.review_service.reject_plan(project_id, ver, hash_to_use, reason)

    def request_changes(
        self,
        project_id: str,
        version: int | None = None,
        feedback: str = "",
        expected_content_hash: str | None = None,
        reviewer_name: str | None = None,
    ) -> tuple[TaskGraph, PlanApprovalEvent]:
        """Requests changes on a DRAFT graph."""
        project = self._get_project_or_raise(project_id)
        ver = self._resolve_graph_version(project, version)
        if reviewer_name and isinstance(self.review_service.identity_provider, LocalOperatorIdentityProvider):
            self.review_service.identity_provider._override_id = reviewer_name

        hash_to_use = expected_content_hash
        if hash_to_use is None:
            graph = self.get_plan(project_id, ver)
            hash_to_use = compute_canonical_graph_hash(graph)

        return self.review_service.request_changes(project_id, ver, hash_to_use, feedback)

    async def execute_project(
        self,
        project_id: str,
        version: int | None = None,
        workspace_path: str | None = None,
        verify_documentation_after_run: bool = False,
        max_duration_seconds: float | None = None,
        stop_controller: Any | None = None,
        require_distributed: bool = False,
    ) -> GraphExecutionResult:
        """Executes an authorized project plan sequentially via the scheduler under process lock."""
        project = self._get_project_or_raise(project_id)
        target_version = self._resolve_graph_version(project, version)
        ws_path = workspace_path or project.root_path

        lock = None
        if self.worktree_manager:
            lock = self.worktree_manager.workspace_lock(ws_path)
            lock.acquire(project_id=project_id)
        else:
            lock = ProcessWorkspaceLock(ws_path)
            lock.acquire(project_id=project_id)

        try:
            self._emit(
                OrchestrationEventType.PROJECT_EXECUTION_STARTED,
                {"project_id": project_id, "version": target_version},
            )

            result = await self.scheduler.run_graph(
                project_id,
                target_version,
                ws_path,
                max_duration_seconds=max_duration_seconds,
                workspace_lock=lock,
                stop_controller=stop_controller,
                require_distributed=require_distributed,
            )

            if result.status == GraphExecutionStatus.COMPLETED:
                self._emit(OrchestrationEventType.PROJECT_COMPLETED, {"project_id": project_id, "version": target_version})
                # Optional post-execution documentation verification
                if verify_documentation_after_run and self.doc_engine:
                    try:
                        self.audit_documentation(
                            project_id=project_id,
                            version=target_version,
                            workspace_path=ws_path,
                            execute_snippets=False,
                        )
                    except Exception:
                        # Post-execution doc audit failure never rolls back completed execution
                        pass
            elif result.status == GraphExecutionStatus.FAILED:
                self._emit(OrchestrationEventType.PROJECT_FAILED, {"project_id": project_id, "version": target_version, "reason": result.reason})
            elif result.status in (GraphExecutionStatus.PAUSED, GraphExecutionStatus.BLOCKED):
                self._emit(OrchestrationEventType.PROJECT_PAUSED, {"project_id": project_id, "version": target_version, "reason": result.reason})

            return result
        finally:
            if lock:
                lock.release()

    async def resume_project(
        self,
        project_id: str,
        version: int | None = None,
        workspace_path: str | None = None,
        max_duration_seconds: float | None = None,
        stop_controller: Any | None = None,
    ) -> GraphExecutionResult:
        """Explicitly resumes an interrupted or paused project execution."""
        project = self._get_project_or_raise(project_id)
        target_version = self._resolve_graph_version(project, version)

        # Un-pause downstream tasks whose upstream failure blockers were resolved (e.g. via retry_task).
        graph = self.repository.get_graph(project_id, target_version)
        if graph:
            blocking_states = (TaskStatus.FAILED, TaskStatus.INTEGRATION_CONFLICT, TaskStatus.NEEDS_HUMAN)

            def _has_failed_ancestor(tid: str, seen: set[str] | None = None) -> bool:
                visited = seen or set()
                for dep_id in graph.get_dependencies(tid):
                    if dep_id in visited:
                        continue
                    visited.add(dep_id)
                    dep_t = graph.tasks.get(dep_id)
                    if dep_t and (dep_t.status in blocking_states or _has_failed_ancestor(dep_id, visited)):
                        return True
                return False

            for tid, task in graph.tasks.items():
                if task.status == TaskStatus.PAUSED and not _has_failed_ancestor(tid):
                    if task.metadata:
                        cleaned = dict(task.metadata)
                        for key in (
                            "blocked_by",
                            "root_failure",
                            "reason",
                            "budget_deferred",
                            "deferred_reason",
                            "shortfall_usd",
                            "shortfall_tokens",
                            "verdict",
                        ):
                            cleaned.pop(key, None)
                        task.metadata = cleaned
                        self.repository.update_task(task)
                    self.repository.transition_task_status(tid, TaskStatus.READY)

        self._emit(
            OrchestrationEventType.PROJECT_RESUMED,
            {"project_id": project_id, "version": target_version},
        )
        return await self.execute_project(
            project_id,
            target_version,
            workspace_path,
            max_duration_seconds=max_duration_seconds,
            stop_controller=stop_controller,
        )

    def list_projects(self, org_id: str | None = None) -> list[ProjectSummary]:
        """Lists persisted projects with their current lifecycle summary, newest first."""
        projects = self.repository.list_projects(org_id=org_id)
        summaries = [self.get_project_status(p.id) for p in projects]
        summaries.sort(key=lambda s: s.updated_at or s.created_at or "", reverse=True)
        return summaries

    def get_project(self, project_id: str) -> Project:
        """Returns the project domain entity."""
        return self._get_project_or_raise(project_id)

    def get_project_status(self, project_id: str, version: int | None = None) -> ProjectSummary:
        """Computes and aggregates the current project lifecycle status and task metrics."""
        project = self._get_project_or_raise(project_id)
        target_version = self._resolve_graph_version(project, version)
        graph = self.repository.get_graph(project_id, target_version)

        if not graph:
            return ProjectSummary(
                project_id=project.id,
                name=project.name,
                root_path=project.root_path,
                specification=project.specification,
                status=ProjectStatus.CREATED,
                active_graph_version=None,
                graph_status=None,
                tasks_total=0,
                tasks_completed=0,
                tasks_failed=0,
                tasks_paused=0,
                tasks_pending=0,
                created_at=project.created_at,
                updated_at=project.updated_at,
                metadata=project.metadata or {},
            )

        completed_statuses = (
            TaskStatus.COMPLETED,
            TaskStatus.INTEGRATED,
            TaskStatus.VERIFIED,
            TaskStatus.COMPLETED_IN_WORKTREE,
            TaskStatus.READY_FOR_INTEGRATION,
        )
        completed = sum(1 for t in graph.tasks.values() if t.status in completed_statuses)
        failed = sum(1 for t in graph.tasks.values() if t.status in (TaskStatus.FAILED, TaskStatus.INTEGRATION_CONFLICT))
        paused = sum(1 for t in graph.tasks.values() if t.status in (TaskStatus.PAUSED, TaskStatus.NEEDS_HUMAN))
        pending = sum(
            1 for t in graph.tasks.values()
            if t.status in (TaskStatus.PENDING, TaskStatus.READY, TaskStatus.RUNNING, TaskStatus.VERIFYING, TaskStatus.CHECKPOINTED)
        )

        # Derive project lifecycle status from graph and task states
        if graph.status == GraphStatus.DRAFT:
            proj_status = ProjectStatus.AWAITING_APPROVAL
        elif graph.status == GraphStatus.APPROVED:
            proj_status = ProjectStatus.APPROVED
        elif graph.status == GraphStatus.REJECTED:
            proj_status = ProjectStatus.FAILED
        elif graph.status == GraphStatus.ARCHIVED:
            proj_status = ProjectStatus.COMPLETED
        elif graph.status == GraphStatus.ACTIVE:
            if completed == len(graph.tasks) and len(graph.tasks) > 0:
                proj_status = ProjectStatus.COMPLETED
            elif failed > 0 and pending == 0:
                proj_status = ProjectStatus.FAILED
            elif paused > 0:
                proj_status = ProjectStatus.PAUSED
            else:
                proj_status = ProjectStatus.EXECUTING
        else:
            proj_status = ProjectStatus.EXECUTING

        return ProjectSummary(
            project_id=project.id,
            name=project.name,
            root_path=project.root_path,
            specification=project.specification,
            status=proj_status,
            active_graph_version=graph.version,
            graph_status=graph.status.value,
            tasks_total=len(graph.tasks),
            tasks_completed=completed,
            tasks_failed=failed,
            tasks_paused=paused,
            tasks_pending=pending,
            created_at=project.created_at,
            updated_at=project.updated_at,
            metadata=project.metadata or {},
        )

    def get_task_failures(
        self, project_id: str, task_id: str, version: int | None = None
    ) -> list[dict[str, Any]]:
        """Retrieves structured failure history and diagnostics for a specific task."""
        project = self._get_project_or_raise(project_id)
        ver = self._resolve_graph_version(project, version)
        failures = self.repository.get_failures_for_task(project.id, task_id, ver)
        return [f.to_dict() for f in failures]

    def get_project_failures(
        self, project_id: str, version: int | None = None
    ) -> list[dict[str, Any]]:
        """Retrieves all structured failure records across all tasks in a project graph version."""
        project = self._get_project_or_raise(project_id)
        ver = self._resolve_graph_version(project, version)
        failures = self.repository.get_failure_records_for_project(project.id, ver)
        return [f.to_dict() for f in failures]

    def get_execution_status(self, project_id: str, version: int | None = None) -> dict[str, Any]:
        """Provides raw execution summary including task statuses, verification results, and failures."""
        summary = self.get_project_status(project_id, version)
        ver = summary.active_graph_version or 1
        graph = self.repository.get_graph(project_id, ver)
        tasks_info = {}
        if graph:
            for tid, t in graph.tasks.items():
                verif = self.repository.get_latest_verification_result(tid)
                failures = self.repository.get_failures_for_task(project_id, tid, ver)
                wt = self.repository.get_worktree(tid)
                tasks_info[tid] = {
                    "title": t.title,
                    "status": t.status.value,
                    "priority": t.priority.value,
                    "attempt_count": t.attempt_count,
                    "discovery_depth": t.discovery_depth,
                    "discovery_reason": t.discovery_reason,
                    "is_required": t.is_required,
                    "verification_status": verif.status.value if verif else None,
                    "worktree_path": wt.worktree_path if wt else None,
                    "worktree_branch": wt.branch_name if wt else None,
                    "worktree_state": wt.lifecycle_state.value if wt else None,
                    "failures": [f.to_dict() for f in failures],
                }
        latest_doc = self.get_latest_documentation_audit(project_id, ver)
        return {
            "summary": summary.to_dict(),
            "tasks": tasks_info,
            "latest_documentation_audit": (
                {
                    "id": latest_doc.id,
                    "is_valid": latest_doc.is_valid,
                    "errors_count": latest_doc.errors_count,
                    "warnings_count": latest_doc.warnings_count,
                    "evidence_hash": latest_doc.evidence_hash,
                    "created_at": latest_doc.created_at,
                }
                if latest_doc
                else None
            ),
        }

    def get_project_diff(self, project_id: str, version: int | None = None) -> dict[str, Any]:
        """Inspects Git diffs, changed files, and verification states across task worktrees."""
        project = self._get_project_or_raise(project_id)
        target_version = self._resolve_graph_version(project, version)
        graph = self.repository.get_graph(project_id, target_version)
        if not graph:
            return {"project_id": project_id, "tasks": {}, "diffs": []}

        diffs = []
        tasks_map = {}
        if self.worktree_manager and self.worktree_manager.is_git_repository(project.root_path):
            for task_id, task in graph.tasks.items():
                tdiff = self.worktree_manager.get_task_diff(project.root_path, task_id)
                tdiff["title"] = task.title
                tdiff["task_status"] = task.status.value
                tdiff["files"] = tdiff.get("changed_files", [])
                verif = self.repository.get_latest_verification_result(task_id)
                tdiff["verification_passed"] = (verif.status == VerificationStatus.PASS) if verif else None
                diffs.append(tdiff)
                tasks_map[task_id] = tdiff
        return {"project_id": project_id, "tasks": tasks_map, "diffs": diffs}

    def integrate_project(
        self,
        project_id: str,
        task_id: str | None = None,
        policy: IntegrationPolicy | None = None,
        target_branch: str | None = None,
        authorization: DirectMergeAuthorization | None = None,
    ) -> dict[str, Any]:
        """Integrates completed or verified task branches into the target branch."""
        project = self._get_project_or_raise(project_id)
        if not self.worktree_manager or not self.worktree_manager.is_git_repository(project.root_path):
            raise ValueError(f"Project '{project_id}' root path is not a valid Git repository.")

        target_version = self._resolve_graph_version(project)
        graph = self.repository.get_graph(project_id, target_version)
        if not graph:
            raise ValueError(f"TaskGraph for project '{project_id}' not found.")

        target_tasks = [task_id] if task_id else list(graph.tasks.keys())
        results = []
        task_results_map = {}
        eff_policy = policy or self.integration_policy or IntegrationPolicy.MANUAL_REVIEW
        branch = target_branch or "master"

        lock = self.worktree_manager.workspace_lock(project.root_path)
        lock.acquire(project_id=project_id)
        try:
            for tid in target_tasks:
                task = graph.tasks.get(tid) or self.repository.get_task(tid)
                if not task:
                    continue

                if task.status not in (
                    TaskStatus.READY_FOR_INTEGRATION,
                    TaskStatus.VERIFIED,
                    TaskStatus.COMPLETED_IN_WORKTREE,
                    TaskStatus.COMPLETED,
                    TaskStatus.INTEGRATED,
                ):
                    continue

                auth_to_use = authorization
                if auth_to_use is None and eff_policy == IntegrationPolicy.DIRECT_MERGE:
                    try:
                        reviewer = self.review_service.identity_provider.get_current_reviewer()
                        authority = getattr(self.worktree_manager, "authorization_authority", None)
                        if authority:
                            auth_to_use = authority.issue_authorization(
                                authorized_by=reviewer,
                                task_id=tid,
                                target_branch=branch,
                                repo_root=project.root_path,
                            )
                    except Exception:
                        pass

                integ_res = self.worktree_manager.integrate_task(
                    task_id=tid,
                    repo_path=project.root_path,
                    target_branch=branch,
                    policy=eff_policy,
                    authorization=auth_to_use,
                )

                if integ_res.success and integ_res.integration_status == "INTEGRATED":
                    current_t = self.repository.get_task(tid) or task
                    if current_t.status != TaskStatus.INTEGRATED:
                        self.repository.transition_task_status(tid, TaskStatus.INTEGRATED)
                    self.worktree_manager.cleanup_worktree(
                        tid,
                        repo_path=project.root_path,
                        policy=CleanupPolicy.PRUNE_COMPLETED,
                        force=True,
                    )
                elif integ_res.integration_status == "INTEGRATION_CONFLICT":
                    current_t = self.repository.get_task(tid) or task
                    if current_t.status != TaskStatus.INTEGRATION_CONFLICT:
                        self.repository.transition_task_status(tid, TaskStatus.INTEGRATION_CONFLICT)

                display_status = (
                    "CONFLICT"
                    if integ_res.integration_status == "INTEGRATION_CONFLICT"
                    else integ_res.integration_status
                )
                r_entry = {
                    "task_id": tid,
                    "success": integ_res.success,
                    "target_branch": integ_res.target_branch,
                    "status": display_status,
                    "integration_status": integ_res.integration_status,
                    "message": integ_res.diagnostic,
                    "diagnostic": integ_res.diagnostic,
                    "commit_sha": integ_res.merged_commit_sha,
                    "merged_commit_sha": integ_res.merged_commit_sha,
                }
                results.append(r_entry)
                task_results_map[tid] = r_entry
        finally:
            lock.release()

        return {
            "project_id": project_id,
            "policy": eff_policy.value,
            "task_results": task_results_map,
            "results": results,
        }

    # -------------------------------------------------------------------------
    # Phase 3: Living Documentation & Ground-Truth Verification Facade
    # -------------------------------------------------------------------------

    def audit_documentation(
        self,
        project_id: str,
        version: int | None = None,
        workspace_path: str | None = None,
        execute_snippets: bool = False,
    ) -> DocumentationAuditReport:
        """Audits living documentation against the ground-truth workspace and persists report."""
        project = self._get_project_or_raise(project_id)
        target_version = self._resolve_graph_version(project, version)
        ws_path = workspace_path or project.root_path

        if not self.doc_engine:
            raise RuntimeError("LivingDocumentationEngine is not configured on this service instance.")

        return self.doc_engine.audit_and_persist(
            workspace_path=ws_path,
            project_id=project_id,
            graph_version=target_version,
            execute_snippets=execute_snippets,
        )

    def generate_documentation_scaffold(
        self,
        project_id: str,
        doc_class: DocumentationClass | str = DocumentationClass.README,
        workspace_path: str | None = None,
    ) -> str:
        """Generates a ground-truth grounded documentation scaffold from inspected workspace assets."""
        project = self._get_project_or_raise(project_id)
        ws_path = workspace_path or project.root_path

        if not self.doc_engine:
            raise RuntimeError("LivingDocumentationEngine is not configured on this service instance.")

        return self.doc_engine.generate_scaffold(
            doc_class=doc_class,
            workspace_path=ws_path,
            project_name=project.name,
            description=project.specification,
            project_id=project_id,
        )

    def verify_release_gate(
        self,
        project_id: str,
        version: int | None = None,
        workspace_path: str | None = None,
    ) -> ReleaseGateReport:
        """Executes read-only multi-artifact release verification gate audit."""
        project = self._get_project_or_raise(project_id)
        target_version = self._resolve_graph_version(project, version)
        ws_path = workspace_path or project.root_path

        gate = ReleaseVerificationGate(
            repository=self.repository,
            verifier=self.doc_engine.verifier if self.doc_engine else None,
        )
        return gate.evaluate(
            project_id=project_id,
            graph_version=target_version,
            workspace_path=ws_path,
        )

    def get_latest_documentation_audit(
        self,
        project_id: str,
        version: int | None = None,
    ) -> DocumentationAuditReport | None:
        """Retrieves the most recent documentation audit for a project."""
        project = self._get_project_or_raise(project_id)
        target_version = self._resolve_graph_version(project, version)
        return self.repository.get_latest_documentation_audit(project_id, target_version)

    def get_documentation_audits(
        self,
        project_id: str,
        version: int | None = None,
    ) -> list[DocumentationAuditReport]:
        """Retrieves historical documentation audits for a project."""
        project = self._get_project_or_raise(project_id)
        target_version = self._resolve_graph_version(project, version)
        return self.repository.get_documentation_audits_for_project(project_id, target_version)

    # -------------------------------------------------------------------------
    # Phase 3: Engineering Constitution Facade
    # -------------------------------------------------------------------------

    def audit_constitution(
        self,
        project_id: str,
        additional_text: str = "",
    ) -> dict[str, Any]:
        """Audits project specification and input text against constitutional laws."""
        project = self._get_project_or_raise(project_id)
        full_text = f"{project.specification}\n{additional_text}".strip()
        ConstitutionComplianceAuditor.audit_prompt_text(full_text, fail_closed=True)
        return {"project_id": project_id, "compliant": True}

    def get_project_constitution(self, project_id: str) -> Any:
        """Loads and returns the compiled constitution specification for a project."""
        project = self._get_project_or_raise(project_id)
        try:
            loader = ConstitutionLoader(root_dir=project.root_path)
            return loader.load_spec()
        except Exception:
            return self.constitution_loader.load_spec()

    # -------------------------------------------------------------------------
    # Phase 3: Dynamic Task Discovery Query Facade
    # -------------------------------------------------------------------------

    def get_project_discoveries(
        self,
        project_id: str,
        version: int | None = None,
    ) -> list[dict[str, Any]]:
        """Queries all dynamic task discovery records for a project."""
        project = self._get_project_or_raise(project_id)
        ver = self._resolve_graph_version(project, version)
        records = self.repository.get_discovery_audits_for_project(project_id, ver)
        return [
            {
                "id": r.id,
                "parent_task_id": r.parent_task_id,
                "relationship": r.relationship,
                "fingerprint": r.fingerprint,
                "discovered_task_ids": list(r.discovered_task_ids),
                "reason": r.reason,
                "created_at": r.created_at,
            }
            for r in records
        ]

    # -------------------------------------------------------------------------
    # Phase 4: Unified Control Plane (Economics, Routing, & Intelligence)
    # -------------------------------------------------------------------------

    def get_project_economics(
        self,
        project_id: str,
        graph_version: int | None = None,
    ) -> dict[str, Any]:
        """Queries authoritative economics status, token consumption, and budget reservation states."""
        project = self._get_project_or_raise(project_id)
        ver = self._resolve_graph_version(project, graph_version)
        budget = self.repository.get_budget_by_project(project.id)

        all_invocations = self.repository.get_model_invocations_for_project(project.id)
        invocations = [i for i in all_invocations if i.graph_version == ver]

        all_reservations = self.repository.get_budget_reservations_for_project(project.id)
        reservations = [r for r in all_reservations if r.graph_version == ver]

        pending_reserved = self.repository.get_project_pending_reserved_spend(project.id)
        total_estimated_spend = sum(i.estimated_cost_usd for i in invocations)
        actual_costs = [i.actual_cost_usd for i in invocations if i.actual_cost_usd is not None]
        total_actual_spend = sum(actual_costs) if actual_costs else None

        total_input_tokens = sum(i.input_tokens for i in invocations)
        total_output_tokens = sum(i.output_tokens for i in invocations)
        budget_limit = budget.max_model_spend_usd if budget else 100.0
        max_tokens = budget.max_tokens_total if budget else 10000000

        return {
            "project_id": project.id,
            "graph_version": ver,
            "budget_limit_usd": budget_limit,
            "max_tokens_total": max_tokens,
            "total_estimated_spend_usd": round(total_estimated_spend, 6),
            "total_actual_spend_usd": round(total_actual_spend, 6) if total_actual_spend is not None else None,
            "pending_reserved_usd": round(pending_reserved, 6),
            "remaining_budget_usd": round(budget_limit - total_estimated_spend - pending_reserved, 6),
            "total_input_tokens": total_input_tokens,
            "total_output_tokens": total_output_tokens,
            "total_tokens": total_input_tokens + total_output_tokens,
            "total_invocations": len(invocations),
            "total_reservations": len(reservations),
            "reservations_by_status": {
                "PENDING": sum(1 for r in reservations if r.status.value == "PENDING"),
                "COMMITTED": sum(1 for r in reservations if r.status.value == "COMMITTED"),
                "RELEASED": sum(1 for r in reservations if r.status.value == "RELEASED"),
                "RECONCILIATION_REQUIRED": sum(1 for r in reservations if r.status.value == "RECONCILIATION_REQUIRED"),
            },
        }

    def get_budget_admission_preview(
        self,
        project_id: str,
        version: int | None = None,
    ) -> dict[str, Any]:
        """Simulates pre-flight admission decisions for all tasks against remaining budget."""
        from src.economics.budget_guard import BudgetGuard
        from src.economics.estimator import AdmissionVerdict, BudgetStrategy, TaskCostEstimator

        project = self._get_project_or_raise(project_id)
        ver = self._resolve_graph_version(project, version)
        graph = self.repository.get_graph(project_id, ver)
        guard = self.budget_guard or BudgetGuard(repository=self.repository)
        remaining = guard.get_remaining_budget(project_id, ver)
        meta = project.metadata or {}
        strategy = BudgetStrategy.coerce(meta.get("budget_strategy"))

        estimator = TaskCostEstimator(
            pricing_registry=guard.pricing_registry,
            model_router=self.model_router,
        )
        historical = self.repository.get_model_invocations_for_project(project_id)

        task_previews: list[dict[str, Any]] = []
        counts = {v.value: 0 for v in AdmissionVerdict}
        deferred_count = 0

        if graph:
            ordered = sorted(
                graph.tasks.values(),
                key=lambda t: t.id,
            )
            for t in ordered:
                decision = estimator.evaluate_admission(
                    task=t,
                    remaining=remaining,
                    strategy=strategy,
                    historical_invocations=historical,
                )
                t_meta = t.metadata or {}
                is_deferred = bool(t_meta.get("budget_deferred"))
                if is_deferred:
                    deferred_count += 1
                # Completed/integrated tasks are already settled; only tally active/remaining tasks in summary counts
                is_settled = t.status in (
                    TaskStatus.COMPLETED,
                    TaskStatus.INTEGRATED,
                    TaskStatus.READY_FOR_INTEGRATION,
                )
                if not is_settled:
                    counts[decision.verdict.value] = counts.get(decision.verdict.value, 0) + 1
                chosen = decision.selected_estimate or decision.primary_estimate
                task_previews.append(
                    {
                        "task_id": t.id,
                        "title": t.title,
                        "priority": t.priority.value,
                        "status": t.status.value,
                        "is_required": bool(getattr(t, "is_required", True)),
                        "budget_deferred": is_deferred,
                        "verdict": "COMPLETED" if is_settled else decision.verdict.value,
                        "is_admitted": True if is_settled else decision.is_admitted,
                        "selected_provider": decision.selected_provider,
                        "selected_model": decision.selected_model,
                        "downgraded_from_provider": decision.downgraded_from_provider,
                        "downgraded_from_model": decision.downgraded_from_model,
                        "allow_downgrade": decision.primary_estimate.allow_downgrade,
                        "complexity_tier": decision.primary_estimate.complexity_tier,
                        "risk_level": decision.primary_estimate.risk_level,
                        "estimated_cost_usd": chosen.estimated_cost_usd,
                        "estimated_total_tokens": chosen.estimated_total_tokens,
                        "shortfall_usd": float(t_meta.get("shortfall_usd") or decision.shortfall_usd or 0.0),
                        "shortfall_tokens": int(t_meta.get("shortfall_tokens") or decision.shortfall_tokens or 0),
                        "reason": str(t_meta.get("deferred_reason") or decision.reason),
                    }
                )

        return {
            "project_id": project_id,
            "graph_version": ver,
            "budget_strategy": strategy.value,
            "remaining_budget": remaining.to_dict(),
            "tasks": task_previews,
            "summary": {
                "admit_primary": counts.get(AdmissionVerdict.ADMIT_PRIMARY.value, 0),
                "admit_downgraded": counts.get(AdmissionVerdict.ADMIT_DOWNGRADED.value, 0),
                "defer_low_budget": counts.get(AdmissionVerdict.DEFER_LOW_BUDGET.value, 0),
                "blocked_high_risk": counts.get(AdmissionVerdict.BLOCKED_HIGH_RISK.value, 0),
                "deferred_count": deferred_count,
            },
        }

    def mutate_budget_limit(
        self,
        project_id: str,
        operator_id: str,
        new_max_spend_usd: float,
        new_max_tokens: int | None = None,
        reason: str = "",
    ) -> BudgetLimitMutationRecord:
        """Mutates spend and token limits for a project with mandatory operator justification."""
        project = self._get_project_or_raise(project_id)
        if not self.budget_guard:
            self.budget_guard = BudgetGuard(self.repository)
        record = self.budget_guard.mutate_budget_limit(
            project_id=project.id,
            operator_id=operator_id,
            new_max_spend_usd=new_max_spend_usd,
            new_max_tokens=new_max_tokens,
            reason=reason,
        )
        self._emit(
            OrchestrationEventType.BUDGET_LIMIT_MUTATED,
            {
                "project_id": project.id,
                "mutation_id": record.id,
                "new_max_spend_usd": new_max_spend_usd,
                "operator_id": operator_id,
            },
        )
        return record

    def get_routing_history(
        self,
        project_id: str,
        graph_version: int | None = None,
    ) -> list[RoutingDecision]:
        """Retrieves immutable audit records of all routing decisions for a project."""
        project = self._get_project_or_raise(project_id)
        ver = self._resolve_graph_version(project, graph_version)
        decisions = self.repository.get_routing_decisions_for_project(project.id)
        return [d for d in decisions if d.graph_version == ver]

    def get_execution_intelligence(
        self,
        project_id: str,
        graph_version: int | None = None,
        min_observations: int = 3,
        analysis_policy_version: str = "v1.0.0",
    ) -> ExecutionIntelligenceReport:
        """Synthesizes historical execution telemetry into reliability metrics and advisory recommendations."""
        project = self._get_project_or_raise(project_id)
        ver = self._resolve_graph_version(project, graph_version)
        if not self.intelligence_engine:
            self.intelligence_engine = ExecutionIntelligenceEngine(self.repository)
        return self.intelligence_engine.analyze_project(
            project_id=project.id,
            graph_version=ver,
            min_observations=min_observations,
            analysis_policy_version=analysis_policy_version,
        )

    # -------------------------------------------------------------------------
    # Phase 5: Constitution & Compliance
    # -------------------------------------------------------------------------

    def get_effective_constitution(self, project_id: str) -> ConstitutionSpec:
        """Resolves and loads the authoritative ConstitutionSpec for a project."""
        project = self._get_project_or_raise(project_id)
        if not self.constitution_loader:
            self.constitution_loader = ConstitutionLoader()
        return self.constitution_loader.load_effective_spec(workspace_path=project.root_path)

    def audit_project_constitution(self, project_id: str) -> dict[str, Any]:
        """Performs a comprehensive structural and hierarchical audit of a project's constitution."""
        project = self._get_project_or_raise(project_id)
        if not self.constitution_loader:
            self.constitution_loader = ConstitutionLoader()
        spec = self.constitution_loader.load_effective_spec(workspace_path=project.root_path)
        
        spec_audit = ConstitutionComplianceAuditor.audit_spec(spec)
        hierarchy_audit = ConstitutionComplianceAuditor.audit_effective_hierarchy(spec)

        all_findings = list(spec_audit.findings)
        seen_finding_keys = {(f.rule_id, f.message) for f in all_findings}
        for hf in hierarchy_audit.findings:
            if (hf.rule_id, hf.message) not in seen_finding_keys:
                all_findings.append(hf)
                seen_finding_keys.add((hf.rule_id, hf.message))

        is_compliant = spec_audit.is_compliant and hierarchy_audit.is_compliant
        highest_risk = (
            ComplianceRiskLevel.CRITICAL.value
            if any(f.severity == ComplianceRiskLevel.CRITICAL for f in all_findings)
            else (
                ComplianceRiskLevel.HIGH.value
                if any(f.severity == ComplianceRiskLevel.HIGH for f in all_findings)
                else (ComplianceRiskLevel.MEDIUM.value if all_findings else ComplianceRiskLevel.LOW.value)
            )
        )

        return {
            "project_id": project.id,
            "project_name": project.name,
            "provenance": spec.provenance,
            "constitution_version": spec.version,
            "constitution_checksum": spec.checksum,
            "rules_count": len(spec.rules),
            "policies_count": len(spec.policies),
            "compliant": is_compliant,
            "is_compliant": is_compliant,
            "risk_level": highest_risk,
            "critical_violations_count": sum(1 for f in all_findings if f.severity == ComplianceRiskLevel.CRITICAL),
            "findings_count": len(all_findings),
            "findings": [
                {
                    "rule_id": f.rule_id,
                    "severity": f.severity.value,
                    "message": f.message,
                    "matched_pattern": f.matched_pattern,
                }
                for f in all_findings
            ],
            "audited_at": datetime.now(timezone.utc).isoformat(),
        }

    async def run_benchmark(
        self,
        project_id: str,
        provider: str,
        model: str,
        category: TaskCategory | str | None = None,
        dataset_version: str = "v1.0.0",
        pricing_schedule_version: str = "v1.0.0",
        artifacts_dir: str = ".agent/benchmarks",
    ) -> BenchmarkScorecard:
        """Executes the offline benchmark suite against the specified model/provider."""
        if not self.model_executor:
            raise RuntimeError("Cannot run benchmark: Model executor is not configured.")
        engine = BenchmarkExecutionEngine(
            repository=self.repository,
            model_executor=self.model_executor,
            artifacts_dir=artifacts_dir,
            event_listener=self.event_sink,
        )
        return await engine.run_benchmark(
            project_id=project_id,
            provider=provider,
            model=model,
            category=category,
            dataset_version=dataset_version,
            pricing_schedule_version=pricing_schedule_version,
        )

    def list_benchmark_scorecards(self, artifacts_dir: str = ".agent/benchmarks") -> list[BenchmarkScorecard]:
        """Lists all persisted benchmark scorecards."""
        engine = BenchmarkExecutionEngine(
            repository=self.repository,
            model_executor=self.model_executor,  # type: ignore
            artifacts_dir=artifacts_dir,
        )
        return engine.list_scorecards()

    def get_benchmark_scorecard(
        self, scorecard_id_or_path: str, artifacts_dir: str = ".agent/benchmarks"
    ) -> BenchmarkScorecard | None:
        """Retrieves a specific benchmark scorecard by ID or path."""
        engine = BenchmarkExecutionEngine(
            repository=self.repository,
            model_executor=self.model_executor,  # type: ignore
            artifacts_dir=artifacts_dir,
        )
        return engine.load_scorecard(scorecard_id_or_path)

    # =========================================================================
    # POLICY GOVERNANCE WORKFLOWS (TASK-7.2)
    # =========================================================================

    def check_policy_evidence(
        self,
        scorecard_ids: list[str],
        artifacts_dir: str = ".agent/benchmarks",
        criteria: PromotionCriteria | None = None,
    ) -> list[GovernanceVerdict]:
        """Evaluates benchmark scorecards without mutating policy artifacts (READ-ONLY)."""
        scorecards: list[BenchmarkScorecard] = []
        for sc_id in scorecard_ids:
            sc = self.get_benchmark_scorecard(sc_id, artifacts_dir=artifacts_dir)
            if not sc:
                raise ValueError(f"Benchmark scorecard '{sc_id}' not found in '{artifacts_dir}'.")
            scorecards.append(sc)

        verdicts: list[GovernanceVerdict] = []
        for sc in scorecards:
            cat = TaskCategory(sc.category)
            risk = CATEGORY_RISK_MAP.get(cat, RiskLevel.HIGH_RISK)
            cr = criteria or PromotionCriteria(
                category=cat,
                risk_level=risk,
                min_accuracy=0.90 if risk == RiskLevel.MEDIUM_RISK else 0.85,
                min_observations=10,
                allow_primary_promotion=False,
            )
            verdicts.append(self.governance_engine.evaluate_benchmark_scorecard(scorecard=sc, criteria=cr))
        return verdicts

    def propose_policy(
        self,
        scorecard_ids: list[str],
        rationale: str,
        target_version: str | None = None,
        artifacts_dir: str = ".agent/benchmarks",
        criteria: PromotionCriteria | None = None,
    ) -> PolicyProposal:
        """Evaluates evidence, generates an immutable PolicyProposal, and saves it to disk."""
        verdicts = self.check_policy_evidence(
            scorecard_ids=scorecard_ids,
            artifacts_dir=artifacts_dir,
            criteria=criteria,
        )

        parent_version = self.model_router.policy_registry.default_version if self.model_router else "v1.0.0"
        parent_policy = self.model_router.policy_registry.get_policy(parent_version) if self.model_router else build_canonical_v1_policy()

        proposal = self.governance_engine.generate_policy_proposal(
            parent_policy=parent_policy,
            verdicts=verdicts,
            target_version=target_version,
            rationale=rationale,
        )

        self.governance_service.save_proposal(proposal)
        return proposal

    def review_policy_proposal(self, proposal_id: str) -> dict[str, Any]:
        """Read-only presentation of a policy proposal and its approval status."""
        return self.governance_service.present_proposal(proposal_id)

    def approve_policy_proposal(
        self,
        proposal_id: str,
        expected_hash: str,
        reason: str = "",
    ) -> PolicyApprovalEvent:
        """Records human operator approval for a policy proposal."""
        return self.governance_service.approve_proposal(
            proposal_id=proposal_id,
            expected_hash=expected_hash,
            reason=reason,
        )

    def reject_policy_proposal(
        self,
        proposal_id: str,
        expected_hash: str,
        reason: str,
    ) -> PolicyApprovalEvent:
        """Records human operator rejection for a policy proposal."""
        return self.governance_service.reject_proposal(
            proposal_id=proposal_id,
            expected_hash=expected_hash,
            reason=reason,
        )

    def request_policy_changes(
        self,
        proposal_id: str,
        expected_hash: str,
        reason: str,
    ) -> PolicyApprovalEvent:
        """Records change request notes for a policy proposal."""
        return self.governance_service.request_changes(
            proposal_id=proposal_id,
            expected_hash=expected_hash,
            reason=reason,
        )

    def activate_policy(
        self,
        proposal_id: str,
        expected_hash: str,
    ) -> tuple[RoutingPolicy, str]:
        """Validates approval, compiles target RoutingPolicy, and atomically updates active policy pointer."""
        return self.governance_service.activate_policy(
            proposal_id=proposal_id,
            expected_hash=expected_hash,
        )

    def rollback_policy(
        self,
        target_version: str,
        reason: str,
    ) -> str:
        """Rolls back the active policy pointer to an earlier registered policy version."""
        return self.governance_service.rollback_policy(
            target_version=target_version,
            reason=reason,
        )

    def get_active_policy_state(self) -> dict[str, Any]:
        """Returns the current persistent active policy state and history."""
        return self.governance_service.get_active_policy_state()

    def update_project_settings(
        self,
        project_id: str,
        *,
        execution_strategy: str | None = None,
        budget_strategy: str | None = None,
        execution_sandbox: str | None = None,
        integration_policy: str | None = None,
        docker_image: str | None = None,
        docker_network: str | None = None,
        target_branch: str | None = None,
        repo_memory_enabled: bool | None = None,
    ) -> ProjectSummary:
        """Updates per-project execution strategy, sandbox, and integration metadata."""
        project = self._get_project_or_raise(project_id)
        meta = dict(project.metadata or {})

        if execution_strategy is not None:
            norm_strat = execution_strategy.strip().lower()
            if norm_strat not in ("single", "adaptive", "squad"):
                raise ValueError("execution_strategy must be one of: single, adaptive, squad.")
            meta["execution_strategy"] = norm_strat

        if budget_strategy is not None:
            norm_bstrat = budget_strategy.strip().lower()
            if norm_bstrat not in ("downgrade_then_pivot", "pivot_only", "strict_halt"):
                raise ValueError("budget_strategy must be one of: downgrade_then_pivot, pivot_only, strict_halt.")
            meta["budget_strategy"] = norm_bstrat

        if execution_sandbox is not None:
            norm_sb = execution_sandbox.strip().lower()
            if norm_sb not in ("worktree_local", "docker_container", "auto"):
                raise ValueError("execution_sandbox must be one of: worktree_local, docker_container, auto.")
            meta["execution_sandbox"] = norm_sb

        if integration_policy is not None:
            norm_pol = integration_policy.strip().upper()
            if norm_pol not in ("MANUAL_REVIEW", "DIRECT_MERGE"):
                raise ValueError("integration_policy must be MANUAL_REVIEW or DIRECT_MERGE.")
            meta["integration_policy"] = norm_pol

        if docker_image is not None and docker_image.strip():
            meta["docker_image"] = docker_image.strip()

        if docker_network is not None and docker_network.strip():
            norm_net = docker_network.strip().lower()
            if norm_net not in ("none", "bridge"):
                raise ValueError("docker_network must be 'none' or 'bridge'.")
            meta["docker_network"] = norm_net

        if target_branch is not None and target_branch.strip():
            meta["target_branch"] = target_branch.strip()

        if repo_memory_enabled is not None:
            meta["repo_memory_enabled"] = bool(repo_memory_enabled)

        project.metadata = meta
        project.updated_at = _utc_now_iso()
        self.repository.update_project(project)
        return self.get_project_status(project_id)

    async def retry_task(
        self,
        project_id: str,
        task_id: str,
        hint: str | None = None,
        override_verification_cmd: str | None = None,
        workspace_path: str | None = None,
        version: int | None = None,
    ) -> Task:
        """Retries a single task in place with optional operator guidance hint and verification override."""
        from src.scheduler.prompt import build_task_execution_prompt

        project = self._get_project_or_raise(project_id)
        target_version = self._resolve_graph_version(project, version)
        graph = self.repository.get_graph(project_id, target_version)
        if not graph:
            raise ValueError(f"TaskGraph for project '{project_id}' version {target_version} not found.")
        if graph.status in (GraphStatus.DRAFT, GraphStatus.REJECTED):
            raise InvalidProjectStateError(
                f"Cannot retry task in graph status '{graph.status.value}'; approve the plan first."
            )

        task = self.repository.get_task(task_id) or graph.tasks.get(task_id)
        if not task or task.project_id != project_id:
            raise ValueError(f"Task '{task_id}' not found in project '{project_id}'.")

        meta = dict(task.metadata or {})
        if hint is not None and hint.strip():
            ConstitutionComplianceAuditor.audit_prompt_text(hint.strip(), fail_closed=True)
            meta["operator_hint"] = hint.strip()
        meta.pop("repair_prompt", None)
        task.metadata = meta

        if override_verification_cmd is not None and override_verification_cmd.strip():
            task.verification_commands = (override_verification_cmd.strip(),)

        if task.status not in (
            TaskStatus.PENDING,
            TaskStatus.FAILED,
            TaskStatus.PAUSED,
            TaskStatus.CHECKPOINTED,
            TaskStatus.READY,
        ):
            task.status = TaskStatus.FAILED
        self.repository.update_task(task)

        ws_path = workspace_path or project.root_path
        lock = (
            self.worktree_manager.workspace_lock(ws_path)
            if self.worktree_manager
            else ProcessWorkspaceLock(ws_path)
        )
        lock.acquire(project_id=project_id)
        try:
            eff_spec = self.constitution_loader.load_effective_spec(workspace_path=ws_path, allow_fallback=True)
            try:
                mem_ctx = RepoMemoryStore(ws_path).render_prompt_context()
                if mem_ctx:
                    task.metadata["repo_memory_context"] = mem_ctx
                    self.repository.update_task(task)
            except Exception:
                pass

            diag = (task.metadata or {}).get("last_failure_diagnostic")
            prompt = build_task_execution_prompt(
                task=task,
                graph=graph,
                workspace_path=ws_path,
                previous_diagnostic=diag,
                constitution_spec=eff_spec,
            )
            commands_tuple = tuple(task.verification_commands) if task.verification_commands else ("pytest",)
            verif_spec = VerificationSpec(name=f"verif_{task.id}", commands=commands_tuple)
            base_ref = self.scheduler._resolve_task_base_ref(task, graph, ws_path)
            result_task = await self.scheduler.single_task_loop.execute_task(
                task_id=task.id,
                verification_spec=verif_spec,
                workspace_path=ws_path,
                instruction_prompt=prompt,
                base_ref=base_ref,
                integration_policy=self.integration_policy,
                cleanup_policy=self.cleanup_policy,
                workspace_lock=lock,
            )
            return result_task
        finally:
            lock.release()

    def _resolve_task_worktree_dir(self, project: Project, task_id: str) -> str:
        wt = self.repository.get_worktree(task_id)
        candidates = []
        if wt and wt.worktree_path:
            candidates.append(wt.worktree_path)
        candidates.append(os.path.join(project.root_path, f".worktree_aeo_{task_id}"))
        for cand in candidates:
            canon = canonicalize_path(cand)
            if canon and os.path.isdir(canon):
                return canon
        raise ValueError(f"Active worktree directory for task '{task_id}' was not found on disk.")

    def list_worktree_files(self, project_id: str, task_id: str) -> dict[str, Any]:
        """Lists non-sensitive workspace files inside an isolated task worktree."""
        project = self._get_project_or_raise(project_id)
        wt_dir = self._resolve_task_worktree_dir(project, task_id)
        ignore_dirs = {".git", ".aeo", "__pycache__", ".pytest_cache", "node_modules", ".venv", "venv"}
        files: list[dict[str, Any]] = []
        for dp, dns, fns in os.walk(wt_dir):
            dns[:] = sorted(d for d in dns if d not in ignore_dirs)
            for fn in sorted(fns):
                full_p = os.path.join(dp, fn)
                rel = os.path.relpath(full_p, wt_dir).replace("\\", "/")
                if is_sensitive_path(rel):
                    continue
                try:
                    size = os.path.getsize(full_p)
                except OSError:
                    size = 0
                files.append({"path": rel, "size_bytes": size})
                if len(files) >= 500:
                    break
            if len(files) >= 500:
                break
        return {"project_id": project_id, "task_id": task_id, "worktree_path": wt_dir, "files": files}

    def read_worktree_file(self, project_id: str, task_id: str, rel_path: str) -> dict[str, Any]:
        """Reads a single confined, secret-redacted file from an isolated task worktree."""
        project = self._get_project_or_raise(project_id)
        wt_dir = self._resolve_task_worktree_dir(project, task_id)
        target = os.path.join(wt_dir, rel_path)
        canon_target = canonicalize_path(target)
        if not canon_target or not is_path_inside_workspace(canon_target, wt_dir):
            raise ValueError(f"Path '{rel_path}' escapes task worktree boundary.")
        if is_sensitive_path(rel_path) or is_sensitive_path(canon_target):
            raise ValueError(f"Access to sensitive path '{rel_path}' is prohibited.")
        if not os.path.isfile(canon_target):
            raise ValueError(f"File '{rel_path}' does not exist in task worktree.")

        max_bytes = 100 * 1024
        with open(canon_target, "rb") as f:
            raw = f.read(max_bytes + 1)
        truncated = len(raw) > max_bytes
        if truncated:
            raw = raw[:max_bytes]
        text = raw.decode("utf-8", errors="replace")
        return {
            "project_id": project_id,
            "task_id": task_id,
            "path": rel_path.replace("\\", "/"),
            "truncated": truncated,
            "content": SecretRedactor.redact(text),
        }





