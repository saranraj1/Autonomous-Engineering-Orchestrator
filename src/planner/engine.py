"""Planning engine orchestrating multi-level validation, structured retries, and versioning."""

from typing import Any
from src.persistence.repository import PersistenceRepository
from src.planner.interface import PlannerProvider
from src.planner.models import (
    PlannerRequest,
    PlannerResponse,
    PlanningDiagnostic,
    PlanningErrorCode,
    PlanSchemaValidationError,
    PlanningFailedException,
    PlanningFatalError,
)
from src.planner.schema import SchemaValidator, ProposedPlan
from src.planner.quality import DecompositionQualityValidator
from src.tasks.graph import (
    TaskGraph,
    PlanningBudget,
    GraphStatus,
    DependencyType,
    utc_now_iso,
)
from src.tasks.models import Task, TaskPriority


class PlanningEngine:
    """Orchestrates candidate plan generation, 3-level validation, and atomic DRAFT persistence."""

    def __init__(
        self,
        repo: PersistenceRepository,
        provider: PlannerProvider,
        quality_validator: DecompositionQualityValidator | None = None,
    ):
        self.repo = repo
        self.provider = provider
        self.quality_validator = quality_validator or DecompositionQualityValidator()

    async def plan_project(
        self,
        project_id: str,
        specification: str,
        existing_repo_summary: str = "",
        budget: PlanningBudget | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> tuple[TaskGraph, PlannerResponse]:
        """Generates, validates, and persists a candidate project plan as a DRAFT TaskGraph.
        
        Args:
            project_id: Project identifier.
            specification: User project specification text.
            existing_repo_summary: Optional untrusted repository summary context.
            budget: Planning complexity budget limits.
            metadata: Optional planning metadata.
            
        Returns:
            Tuple of (persisted_draft_task_graph, planner_response).
            
        Raises:
            ValueError: If project does not exist.
            PlanningFatalError: If a non-retryable provider/auth failure occurs.
            PlanningFailedException: If retry attempts are exhausted without a valid graph.
        """
        # 1. Verify project exists
        project = self.repo.get_project(project_id)
        if not project:
            raise ValueError(f"Project '{project_id}' not found in repository.")

        active_budget = budget or PlanningBudget()
        active_metadata = metadata or {}

        # 2. Assign canonical graph_version via control plane
        existing_graphs = self.repo.list_graph_versions(project_id)
        if existing_graphs:
            assigned_version = max(g.version for g in existing_graphs) + 1
        else:
            assigned_version = 1

        diagnostics: list[PlanningDiagnostic] = []
        last_response: PlannerResponse | None = None

        # 3. Bounded Generation & Validation Loop
        for attempt in range(1, active_budget.max_planning_attempts + 1):
            request = PlannerRequest(
                project_id=project_id,
                specification=specification,
                existing_repo_summary=existing_repo_summary,
                budget=active_budget,
                metadata={**active_metadata, "attempt": attempt, "assigned_version": assigned_version},
                feedback_diagnostics=diagnostics,
            )

            try:
                response = await self.provider.generate_plan_raw(request)
                last_response = response
            except PlanningFatalError:
                raise
            except Exception as e:
                # Non-retryable general exception from provider
                raise PlanningFatalError(
                    f"Unexpected fatal provider error: {str(e)}",
                    error_code=PlanningErrorCode.PROVIDER_UNAVAILABLE,
                ) from e

            # Level 1: Schema Validation
            try:
                proposed_plan = SchemaValidator.validate(response.raw_response)
            except PlanSchemaValidationError as e:
                diagnostics = [
                    PlanningDiagnostic(
                        code=PlanningErrorCode.SCHEMA_VIOLATION,
                        message=e.message,
                        instruction="Ensure the output is strictly valid JSON conforming to the ProposedPlan schema.",
                    )
                ]
                continue

            # Level 1.5: Decomposition Quality Validation
            hard_violations, warnings = self.quality_validator.validate_quality(proposed_plan)
            if hard_violations:
                quality_diagnostics: list[PlanningDiagnostic] = []
                for violation in hard_violations:
                    err_code = (
                        PlanningErrorCode.TRANSITIVE_REDUNDANCY
                        if violation.rule_id == "QR10_TRANSITIVE_REDUNDANCY"
                        else PlanningErrorCode.TASK_QUALITY_HARD_VIOLATION
                    )
                    quality_diagnostics.append(
                        PlanningDiagnostic(
                            code=err_code,
                            message=violation.message,
                            task_ids=violation.task_ids,
                            instruction=violation.instruction,
                        )
                    )
                diagnostics = quality_diagnostics
                continue

            # Build TaskGraph container (incorporating any non-blocking heuristic quality warnings)
            warning_dicts = [w.to_dict() for w in warnings]
            draft_graph = TaskGraph(
                id=f"graph-{project_id}-v{assigned_version}",
                project_id=project_id,
                version=assigned_version,
                status=GraphStatus.DRAFT,
                metadata={
                    "summary": proposed_plan.summary,
                    "planner_provider": self.provider.provider_id,
                    "planner_model": response.model_name,
                    "planner_source": (
                        response.metadata.get("source")
                        or ("live_model" if response.model_name not in ("deterministic-fallback",) else "deterministic_fallback")
                    ) if response.metadata else ("live_model" if response.model_name != "deterministic-fallback" else "deterministic_fallback"),
                    "fallback_reason": response.metadata.get("fallback_reason") if response.metadata else None,
                    "attempts_used": attempt,
                    "quality_warnings": warning_dicts,
                    "created_at": utc_now_iso(),
                },
            )

            # Map ProposedTasks to domain Tasks
            for p_task in proposed_plan.tasks:
                task_meta = {"objective": p_task.objective}
                domain_task = Task(
                    id=p_task.id,
                    project_id=project_id,
                    graph_version=assigned_version,
                    title=p_task.title,
                    description=p_task.description,
                    priority=TaskPriority(p_task.priority),
                    is_required=bool(getattr(p_task, "is_required", True)),
                    acceptance_criteria=p_task.acceptance_criteria,
                    verification_commands=p_task.verification_commands,
                    metadata=task_meta,
                )
                draft_graph.add_task(domain_task)

            # Map ProposedDependencies to domain TaskDependencies
            for p_dep in proposed_plan.dependencies:
                draft_graph.add_dependency(
                    task_id=p_dep.task_id,
                    depends_on_task_id=p_dep.depends_on_task_id,
                    dependency_type=DependencyType.BLOCKING,
                )

            # Level 2 & 3: DAG Invariant & Planning Budget Validation
            val_result = draft_graph.validate(budget=active_budget)
            if not val_result.is_valid:
                new_diagnostics: list[PlanningDiagnostic] = []

                for cycle in val_result.cycles_detected:
                    new_diagnostics.append(
                        PlanningDiagnostic(
                            code=PlanningErrorCode.CYCLE_DETECTED,
                            message=f"Directed cycle detected: {' -> '.join(cycle)}",
                            task_ids=tuple(cycle),
                            instruction="Remove or reverse circular dependency edges to ensure a strict DAG.",
                        )
                    )

                for task_id, missing_id in val_result.missing_dependencies:
                    new_diagnostics.append(
                        PlanningDiagnostic(
                            code=PlanningErrorCode.MISSING_TASK_REFERENCE,
                            message=f"Task '{task_id}' depends on non-existent task '{missing_id}'.",
                            task_ids=(task_id, missing_id),
                            instruction="Ensure all prerequisite task IDs are defined in the tasks list.",
                        )
                    )

                for viol in val_result.budget_violations:
                    code = PlanningErrorCode.BUDGET_TASKS_EXCEEDED
                    if "depth" in viol.lower():
                        code = PlanningErrorCode.BUDGET_DEPTH_EXCEEDED
                    elif "fanout" in viol.lower():
                        code = PlanningErrorCode.BUDGET_FANOUT_EXCEEDED

                    new_diagnostics.append(
                        PlanningDiagnostic(
                            code=code,
                            message=viol,
                            instruction="Decompose tasks or reduce fanout/depth to fit within the configured budget limits.",
                        )
                    )

                for err in val_result.errors:
                    if err.startswith("Cycle detected:") or err.startswith("Budget violation:"):
                        continue
                    new_diagnostics.append(
                        PlanningDiagnostic(
                            code=PlanningErrorCode.SCHEMA_VIOLATION,
                            message=err,
                            instruction="Fix structural graph error.",
                        )
                    )

                diagnostics = new_diagnostics
                continue

            # 4. Validated Proposal -> Persist atomically as DRAFT in SQLite
            saved_graph = self.repo.create_graph(draft_graph)
            return saved_graph, response

        # 5. Attempts exhausted
        diag_summary = [f"[{d.code}] {d.message}" for d in diagnostics]
        raise PlanningFailedException(
            message=f"Failed to generate a valid task graph after {active_budget.max_planning_attempts} attempts. Diagnostics: {diag_summary}",
            attempts=active_budget.max_planning_attempts,
            last_diagnostics=diagnostics,
        )
