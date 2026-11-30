"""Plan review service providing plan presentation, atomic approval, rejection, and request-changes workflows."""

from typing import Any, TYPE_CHECKING
if TYPE_CHECKING:
    from src.persistence.repository import PersistenceRepository
from src.review.identity import ReviewerIdentityProvider, LocalOperatorIdentityProvider
from src.review.hasher import compute_canonical_graph_hash
from src.review.models import (
    ReviewAction,
    PlanApprovalEvent,
    ReviewPresentation,
    StaleApprovalError,
    GraphAlreadyApprovedError,
    InvalidReviewActionError,
)
from src.tasks.graph import TaskGraph, GraphStatus


class PlanReviewService:
    """Coordinates plan review presentation and atomic, auditable human authorization workflows."""

    def __init__(
        self,
        repo: "PersistenceRepository",
        identity_provider: ReviewerIdentityProvider | None = None,
    ):
        self.repo = repo
        self.identity_provider = identity_provider or LocalOperatorIdentityProvider()

    def present_plan(self, project_id: str, version: int | None = None) -> ReviewPresentation:
        """Presents a complete candidate TaskGraph for human review."""
        project = self.repo.get_project(project_id)
        if not project:
            raise ValueError(f"Project '{project_id}' not found.")

        if version is not None:
            graph = self.repo.get_graph(project_id, version)
            if not graph:
                raise ValueError(f"TaskGraph for project '{project_id}' version {version} not found.")
        else:
            # Find latest graph version
            versions = self.repo.list_graph_versions(project_id)
            if not versions:
                raise ValueError(f"No task graphs found for project '{project_id}'.")
            graph = versions[-1]

        content_hash = compute_canonical_graph_hash(graph)
        execution_tiers = self._compute_execution_tiers(graph)

        tasks_data = []
        for task_id in sorted(graph.tasks.keys()):
            task = graph.tasks[task_id]
            obj = (task.metadata or {}).get("objective", "") if task.metadata else ""
            deps = sorted(list(graph.get_dependencies(task_id)))
            tasks_data.append({
                "id": task.id,
                "title": task.title,
                "description": task.description,
                "objective": obj,
                "priority": task.priority.value,
                "dependencies": deps,
                "acceptance_criteria": task.acceptance_criteria,
                "verification_commands": task.verification_commands,
            })

        warnings = (graph.metadata or {}).get("quality_warnings", [])

        # Calculate max fanout
        max_fanout = 0
        if graph.tasks:
            for task_id in graph.tasks:
                fanout = len(graph.get_dependents(task_id))
                if fanout > max_fanout:
                    max_fanout = fanout

        return ReviewPresentation(
            project_id=project.id,
            project_name=project.name,
            specification=project.specification,
            graph_version=graph.version,
            graph_status=graph.status.value,
            content_hash=content_hash,
            tasks_count=len(graph.tasks),
            dependencies_count=len(graph.dependencies),
            max_depth=graph.get_max_depth(),
            max_fanout=max_fanout,
            tasks=tasks_data,
            execution_tiers=execution_tiers,
            quality_warnings=warnings,
            created_at=graph.created_at,
        )

    def approve_plan(
        self,
        project_id: str,
        version: int,
        expected_content_hash: str,
        notes: str = "",
    ) -> tuple[TaskGraph, PlanApprovalEvent]:
        """Atomically approves a DRAFT plan if the expected content hash matches the live record."""
        graph = self.repo.get_graph(project_id, version)
        if not graph:
            raise ValueError(f"TaskGraph for project '{project_id}' version {version} not found.")

        if graph.status == GraphStatus.APPROVED:
            raise GraphAlreadyApprovedError(
                f"TaskGraph for project '{project_id}' version {version} is already APPROVED."
            )

        if graph.status != GraphStatus.DRAFT:
            raise InvalidReviewActionError(
                f"Cannot approve graph in status '{graph.status.value}'. Only DRAFT graphs can be approved."
            )

        live_hash = compute_canonical_graph_hash(graph)
        if live_hash != expected_content_hash:
            raise StaleApprovalError(
                f"Stale approval rejected: graph content has changed since review snapshot "
                f"(expected {expected_content_hash}, found {live_hash}). Re-review required."
            )

        reviewer_id = self.identity_provider.get_current_reviewer()
        event = PlanApprovalEvent(
            project_id=project_id,
            graph_version=version,
            reviewer_id=reviewer_id,
            action=ReviewAction.APPROVE,
            graph_content_hash=live_hash,
            previous_status=graph.status.value,
            resulting_status=GraphStatus.APPROVED.value,
            reason=notes,
        )

        updated_graph = self.repo.record_approval_event(event, target_status=GraphStatus.APPROVED)
        return updated_graph, event

    def reject_plan(
        self,
        project_id: str,
        version: int,
        expected_content_hash: str,
        reason: str,
    ) -> tuple[TaskGraph, PlanApprovalEvent]:
        """Atomically rejects a DRAFT plan with an explicit required reason."""
        if not reason or not reason.strip():
            raise ValueError("Rejection reason is mandatory and cannot be empty.")

        graph = self.repo.get_graph(project_id, version)
        if not graph:
            raise ValueError(f"TaskGraph for project '{project_id}' version {version} not found.")

        if graph.status != GraphStatus.DRAFT:
            raise InvalidReviewActionError(
                f"Cannot reject graph in status '{graph.status.value}'. Only DRAFT graphs can be rejected."
            )

        live_hash = compute_canonical_graph_hash(graph)
        if live_hash != expected_content_hash:
            raise StaleApprovalError(
                f"Stale review action rejected: graph content has changed since review snapshot "
                f"(expected {expected_content_hash}, found {live_hash})."
            )

        reviewer_id = self.identity_provider.get_current_reviewer()
        event = PlanApprovalEvent(
            project_id=project_id,
            graph_version=version,
            reviewer_id=reviewer_id,
            action=ReviewAction.REJECT,
            graph_content_hash=live_hash,
            previous_status=graph.status.value,
            resulting_status=GraphStatus.REJECTED.value,
            reason=reason.strip(),
        )

        updated_graph = self.repo.record_approval_event(event, target_status=GraphStatus.REJECTED)
        return updated_graph, event

    def request_changes(
        self,
        project_id: str,
        version: int,
        expected_content_hash: str,
        feedback: str,
    ) -> tuple[TaskGraph, PlanApprovalEvent]:
        """Records human feedback, transitions candidate to REJECTED, and stops cleanly without invoking the planner."""
        if not feedback or not feedback.strip():
            raise ValueError("Change request feedback is mandatory and cannot be empty.")

        graph = self.repo.get_graph(project_id, version)
        if not graph:
            raise ValueError(f"TaskGraph for project '{project_id}' version {version} not found.")

        if graph.status != GraphStatus.DRAFT:
            raise InvalidReviewActionError(
                f"Cannot request changes on graph in status '{graph.status.value}'. Only DRAFT graphs can be modified."
            )

        live_hash = compute_canonical_graph_hash(graph)
        if live_hash != expected_content_hash:
            raise StaleApprovalError(
                f"Stale review action rejected: graph content has changed since review snapshot "
                f"(expected {expected_content_hash}, found {live_hash})."
            )

        reviewer_id = self.identity_provider.get_current_reviewer()
        event = PlanApprovalEvent(
            project_id=project_id,
            graph_version=version,
            reviewer_id=reviewer_id,
            action=ReviewAction.REQUEST_CHANGES,
            graph_content_hash=live_hash,
            previous_status=graph.status.value,
            resulting_status=GraphStatus.REJECTED.value,
            reason=feedback.strip(),
            metadata={"feedback": feedback.strip()},
        )

        updated_graph = self.repo.record_approval_event(event, target_status=GraphStatus.REJECTED)
        return updated_graph, event

    def _compute_execution_tiers(self, graph: TaskGraph) -> list[list[str]]:
        """Groups tasks into topological execution stages/tiers."""
        if not graph.tasks:
            return []

        in_degrees = {t_id: 0 for t_id in graph.tasks}
        adj = {t_id: [] for t_id in graph.tasks}
        for dep in graph.dependencies:
            if dep.depends_on_task_id in adj and dep.task_id in in_degrees:
                adj[dep.depends_on_task_id].append(dep.task_id)
                in_degrees[dep.task_id] += 1

        tiers: list[list[str]] = []
        current_tier = sorted([t_id for t_id, deg in in_degrees.items() if deg == 0])

        while current_tier:
            tiers.append(current_tier)
            next_tier_candidates = []
            for u in current_tier:
                for v in adj[u]:
                    in_degrees[v] -= 1
                    if in_degrees[v] == 0:
                        next_tier_candidates.append(v)
            current_tier = sorted(next_tier_candidates)

        return tiers
