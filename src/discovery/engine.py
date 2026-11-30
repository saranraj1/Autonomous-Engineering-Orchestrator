from __future__ import annotations
from typing import Any, TYPE_CHECKING, Sequence
import uuid

if TYPE_CHECKING:
    from src.persistence.repository import PersistenceRepository

from src.discovery.models import (
    DiscoveredTaskSpec,
    DiscoveryAuditRecord,
    DiscoveryAuthorizationRequiredError,
    DiscoveryBudgetExceededError,
    DiscoveryDepthExceededError,
    DiscoveryProposal,
    DiscoveryRelationship,
    DiscoveryScopePolicy,
    DiscoveryValidationError,
    FanOutExceededError,
    utc_now_iso,
)
from src.tasks.models import Task, TaskStatus, TaskPriority
from src.tasks.graph import TaskGraph, TaskDependency, DependencyType, PlanningBudget
from src.constitution.validator import ConstitutionComplianceAuditor




class TaskDiscoveryEngine:
    """Validates and executes bounded, constitutional dynamic task discovery."""

    def __init__(
        self,
        repository: PersistenceRepository,
        policy: DiscoveryScopePolicy | None = None,
        quality_validator: Any | None = None,
    ):
        from src.planner.quality import DecompositionQualityValidator

        self.repository = repository
        self.policy = policy or DiscoveryScopePolicy()
        self.quality_validator = quality_validator or DecompositionQualityValidator()

    def process_discovery(
        self,
        proposal: DiscoveryProposal,
        active_graph: TaskGraph,
        planning_budget: PlanningBudget | None = None,
    ) -> list[str]:
        """Validates proposal against all invariant layers and transactionally commits graph mutation."""
        # 1. Idempotency Check
        existing_audit = self.repository.get_discovery_audit_by_fingerprint(
            proposal.project_id, proposal.graph_version, proposal.fingerprint
        )
        if existing_audit:
            return list(existing_audit.discovered_task_ids)

        # 2. Parent Task & Graph Validation
        if proposal.parent_task_id not in active_graph.tasks:
            raise DiscoveryValidationError(
                f"Parent task '{proposal.parent_task_id}' does not exist in graph version {active_graph.version}."
            )
        parent_task = active_graph.tasks[proposal.parent_task_id]

        if proposal.relationship == DiscoveryRelationship.PREREQUISITE:
            if parent_task.status in (TaskStatus.COMPLETED, TaskStatus.FAILED):
                raise DiscoveryValidationError(
                    f"Cannot discover prerequisite for terminal parent task '{parent_task.id}' (status: {parent_task.status.value})."
                )

        # 3. Depth Limits
        if proposal.relationship == DiscoveryRelationship.CHILD:
            target_depth = parent_task.discovery_depth + 1
        else:
            target_depth = parent_task.discovery_depth

        if target_depth > self.policy.max_discovery_depth:
            raise DiscoveryDepthExceededError(
                f"Discovered task depth {target_depth} exceeds maximum discovery depth {self.policy.max_discovery_depth}."
            )

        # 4. Fan-Out Limits
        existing_children = self.repository.get_discovered_tasks_for_parent(
            proposal.project_id, proposal.graph_version, proposal.parent_task_id
        )
        if len(existing_children) + len(proposal.discovered_tasks) > self.policy.max_children_per_parent:
            raise FanOutExceededError(
                f"Parent task '{parent_task.id}' total children ({len(existing_children) + len(proposal.discovered_tasks)}) "
                f"would exceed maximum fan-out limit {self.policy.max_children_per_parent}."
            )

        # 5. Global Budget Ceiling (Single authoritative owner: PlanningBudget.max_tasks)
        effective_max_tasks = planning_budget.max_tasks if planning_budget else 25
        if len(active_graph.tasks) + len(proposal.discovered_tasks) > effective_max_tasks:
            raise DiscoveryBudgetExceededError(
                f"Total graph tasks ({len(active_graph.tasks) + len(proposal.discovered_tasks)}) "
                f"would exceed global PlanningBudget ceiling ({effective_max_tasks})."
            )

        # 6. Constitution Compliance Audit (Fail-closed)
        for spec in proposal.discovered_tasks:
            full_text = f"{spec.title} {spec.description} {' '.join(spec.acceptance_criteria)} {' '.join(spec.verification_commands)} {spec.discovery_reason}"
            ConstitutionComplianceAuditor.audit_prompt_text(full_text, fail_closed=True)

        # 7. Quality Validation (TASK-2.4)
        from src.planner.schema import ProposedPlan, ProposedTask

        for spec in proposal.discovered_tasks:
            try:
                proposed_task = ProposedTask(

                    id="TASK-DISCOVERY-PRECHECK",
                    title=spec.title,
                    description=spec.description,
                    objective=spec.discovery_reason,
                    priority=spec.priority.value.upper(),
                    acceptance_criteria=list(spec.acceptance_criteria),
                    verification_commands=list(spec.verification_commands),
                )
                plan = ProposedPlan(
                    summary="Dynamic task discovery quality precheck",
                    tasks=[proposed_task],
                    dependencies=[],
                )
                hard_violations, _ = self.quality_validator.validate_quality(plan)
                if hard_violations:
                    violation_msgs = [f"[{v.rule_id}] {v.message}" for v in hard_violations]
                    raise DiscoveryValidationError(
                        f"Discovered task '{spec.title}' failed quality validation: {'; '.join(violation_msgs)}"
                    )
            except Exception as e:
                if isinstance(e, DiscoveryValidationError):
                    raise
                raise DiscoveryValidationError(
                    f"Discovered task '{spec.title}' failed schema/quality validation: {e}"
                )

        # 8. Scope Expansion & Human Authorization Envelope
        if self.policy.require_human_approval_for_scope_expansion:
            for spec in proposal.discovered_tasks:
                if spec.metadata.get("scope_expansion") or spec.metadata.get("requires_human_review") or spec.metadata.get("external_egress"):
                    raise DiscoveryAuthorizationRequiredError(
                        f"Discovered task '{spec.title}' exceeds pre-authorized envelope and requires explicit human approval."
                    )



        # 8. Deterministic Task ID Generation & Instantiation
        new_tasks: list[Task] = []
        new_dependencies: list[TaskDependency] = []
        new_task_ids: list[str] = []

        base_index = len(existing_children) + 1
        for idx, spec in enumerate(proposal.discovered_tasks):
            if proposal.relationship == DiscoveryRelationship.CHILD:
                task_id = f"{parent_task.id}_D{base_index + idx}"
            else:
                task_id = f"{parent_task.id}_PR{base_index + idx}"

            if task_id in active_graph.tasks:
                raise DiscoveryValidationError(
                    f"Deterministic task ID collision: '{task_id}' already exists in graph."
                )

            task = Task(
                id=task_id,
                project_id=proposal.project_id,
                graph_version=proposal.graph_version,
                title=spec.title,
                description=spec.description,
                status=TaskStatus.PENDING,
                priority=spec.priority,
                parent_id=parent_task.id,
                discovery_depth=target_depth,
                is_required=spec.is_required,
                discovery_reason=spec.discovery_reason,
                acceptance_criteria=list(spec.acceptance_criteria),
                verification_commands=list(spec.verification_commands),
                metadata=dict(spec.metadata),
            )
            new_tasks.append(task)
            new_task_ids.append(task_id)

            # 9. Dependency Wiring
            if proposal.relationship == DiscoveryRelationship.CHILD:
                # Parent P -> Child C (Child depends on Parent)
                new_dependencies.append(
                    TaskDependency(
                        task_id=task_id,
                        depends_on_task_id=parent_task.id,
                        project_id=proposal.project_id,
                        graph_version=proposal.graph_version,
                        dependency_type=DependencyType.BLOCKING,
                    )
                )
            else:
                # Prereq PR -> Parent P (Parent depends on Prereq)
                new_dependencies.append(
                    TaskDependency(
                        task_id=parent_task.id,
                        depends_on_task_id=task_id,
                        project_id=proposal.project_id,
                        graph_version=proposal.graph_version,
                        dependency_type=DependencyType.BLOCKING,
                    )
                )

        # 10. Tentative DAG Cycle Validation
        tentative_graph = TaskGraph(
            project_id=active_graph.project_id,
            version=active_graph.version,
            status=active_graph.status,
            tasks=dict(active_graph.tasks),
            dependencies=list(active_graph.dependencies),
        )
        for t in new_tasks:
            tentative_graph.add_task(t)
        for dep in new_dependencies:
            tentative_graph.add_dependency(dep.task_id, dep.depends_on_task_id, dep.dependency_type)


        validation_result = tentative_graph.validate()
        if not validation_result.is_valid:
            raise DiscoveryValidationError(
                f"Discovery proposal creates invalid DAG: {validation_result.diagnostic_summary}"
            )

        # 11. Atomic SQLite Transaction
        audit_record = DiscoveryAuditRecord(
            id=str(uuid.uuid4()),
            project_id=proposal.project_id,
            graph_version=proposal.graph_version,
            parent_task_id=parent_task.id,
            relationship=proposal.relationship.value,
            fingerprint=proposal.fingerprint,
            discovered_task_ids=tuple(new_task_ids),
            reason=proposal.discovered_tasks[0].discovery_reason if proposal.discovered_tasks else "",
            metadata={"run_id": proposal.proposed_by_run_id} if proposal.proposed_by_run_id else {},
        )

        persisted_ids = self.repository.persist_discovered_tasks(
            proposal=proposal,
            discovered_tasks=new_tasks,
            dependencies=new_dependencies,
            audit_record=audit_record,
        )

        return persisted_ids
