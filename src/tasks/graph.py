"""Task Graph domain model, DAG algorithms, validation, and ready-task scheduling logic."""

from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
import heapq
import uuid
from typing import Any

from src.tasks.models import (
    Task,
    TaskStatus,
    TaskPriority,
    utc_now_iso,
)


class GraphStatus(str, Enum):
    """Lifecycle status states for a Task Graph."""

    DRAFT = "DRAFT"          # Initial proposed plan, non-executable
    APPROVED = "APPROVED"    # Human/Review approved, ready for activation
    ACTIVE = "ACTIVE"        # Authoritative, executable, immutable structure
    REJECTED = "REJECTED"    # Human/Review rejected, non-executable terminal review state
    ARCHIVED = "ARCHIVED"    # Superseded or completed historical graph


class DependencyType(str, Enum):
    """Dependency relationship type. Phase 2 MVP strictly supports BLOCKING."""

    BLOCKING = "BLOCKING"


# Priority weight mapping for deterministic tie-breaking (higher weight executes first)
PRIORITY_WEIGHTS: dict[TaskPriority, int] = {
    TaskPriority.CRITICAL: 4,
    TaskPriority.HIGH: 3,
    TaskPriority.MEDIUM: 2,
    TaskPriority.LOW: 1,
}


@dataclass(frozen=True)
class TaskDependency:
    """Represents a directed dependency edge: task_id depends on depends_on_task_id."""

    task_id: str
    depends_on_task_id: str
    project_id: str = ""
    graph_version: int = 1
    dependency_type: DependencyType = DependencyType.BLOCKING
    created_at: str = field(default_factory=utc_now_iso)


@dataclass
class PlanningBudget:
    """Bounded control limits for task graph planning and decomposition."""

    max_tasks: int = 25
    max_depth: int = 5                  # Longest directed path length (edge count) from root to leaf
    max_dependency_fanout: int = 8      # Max direct outgoing dependencies per single task
    max_planning_attempts: int = 3      # Max generation retries for planner model


@dataclass
class GraphValidationResult:
    """Actionable diagnostic result of a task graph validation check."""

    is_valid: bool = True
    errors: list[str] = field(default_factory=list)
    cycles_detected: list[list[str]] = field(default_factory=list)
    missing_dependencies: list[tuple[str, str]] = field(default_factory=list)
    budget_violations: list[str] = field(default_factory=list)

    @property
    def diagnostic_summary(self) -> str:
        """Returns human-readable diagnostic message explaining why graph is invalid."""
        if self.is_valid:
            return "GRAPH_VALID: All DAG invariants and constraints satisfied."
        
        lines = ["GRAPH_INVALID:"]
        for err in self.errors:
            lines.append(f"  - Error: {err}")
        for cycle in self.cycles_detected:
            cycle_str = " -> ".join(cycle)
            lines.append(f"  - Cycle detected: {cycle_str}")
        for task_id, missing_id in self.missing_dependencies:
            lines.append(f"  - Missing dependency: Task '{task_id}' depends on non-existent task '{missing_id}'")
        for viol in self.budget_violations:
            lines.append(f"  - Budget violation: {viol}")
        return "\n".join(lines)


class GraphValidationError(Exception):
    """Raised when an operation is attempted on an invalid task graph."""

    def __init__(self, message: str, validation_result: GraphValidationResult | None = None):
        super().__init__(message)
        self.validation_result = validation_result


class GraphCycleError(GraphValidationError):
    """Raised when a dependency cycle is detected within the task graph."""


class InvalidGraphStateError(Exception):
    """Raised when attempting an operation invalid for the current GraphStatus."""


# Legal state transitions for GraphStatus
LEGAL_GRAPH_TRANSITIONS: dict[GraphStatus, set[GraphStatus]] = {
    GraphStatus.DRAFT: {GraphStatus.APPROVED, GraphStatus.REJECTED, GraphStatus.ARCHIVED},
    GraphStatus.APPROVED: {GraphStatus.ACTIVE, GraphStatus.ARCHIVED},
    GraphStatus.ACTIVE: {GraphStatus.ARCHIVED},
    GraphStatus.REJECTED: {GraphStatus.ARCHIVED},
    GraphStatus.ARCHIVED: set(),
}


@dataclass
class TaskGraph:
    """Directed Acyclic Graph (DAG) managing tasks, dependencies, and execution readiness."""

    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    project_id: str = ""
    version: int = 1
    status: GraphStatus = GraphStatus.DRAFT
    tasks: dict[str, Task] = field(default_factory=dict)
    dependencies: list[TaskDependency] = field(default_factory=list)
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)
    metadata: dict[str, Any] = field(default_factory=dict)

    # -------------------------------------------------------------------------
    # Status Lifecycle Operations
    # -------------------------------------------------------------------------

    def set_status(self, new_status: GraphStatus) -> None:
        """Transitions the graph status following the explicit graph approval lifecycle."""
        allowed = LEGAL_GRAPH_TRANSITIONS.get(self.status, set())
        if new_status not in allowed:
            raise InvalidGraphStateError(
                f"Invalid graph transition: cannot transition from {self.status.value} to {new_status.value}. "
                f"Allowed transitions from {self.status.value}: {[s.value for s in allowed]}"
            )
        self.status = new_status
        self.updated_at = utc_now_iso()

    # -------------------------------------------------------------------------
    # Graph Modification Operations
    # -------------------------------------------------------------------------

    def add_task(self, task: Task) -> None:
        """Adds a task node to the graph. Rejects duplicate task IDs."""
        if not task.id:
            raise ValueError("Task ID cannot be empty.")
        if task.id in self.tasks:
            raise ValueError(f"Duplicate task ID '{task.id}' already exists in graph version {self.version}.")
        
        # Bind task to project and graph version
        task.project_id = self.project_id or task.project_id
        task.graph_version = self.version
        self.tasks[task.id] = task
        self.updated_at = utc_now_iso()

    def remove_task(self, task_id: str) -> None:
        """Removes a task node and cleans up all associated incoming and outgoing dependencies."""
        if task_id in self.tasks:
            del self.tasks[task_id]
            self.dependencies = [
                dep for dep in self.dependencies
                if dep.task_id != task_id and dep.depends_on_task_id != task_id
            ]
            self.updated_at = utc_now_iso()

    def get_task(self, task_id: str) -> Task | None:
        """Retrieves task by ID from the graph."""
        return self.tasks.get(task_id)

    def add_dependency(
        self,
        task_id: str,
        depends_on_task_id: str,
        dependency_type: DependencyType = DependencyType.BLOCKING,
    ) -> TaskDependency:
        """Adds a directed dependency edge (task_id depends on depends_on_task_id)."""
        if dependency_type != DependencyType.BLOCKING:
            raise ValueError(f"Phase 2 MVP supports ONLY 'BLOCKING' dependency type. Got '{dependency_type}'.")
        
        if task_id == depends_on_task_id:
            raise ValueError(f"Self-dependency rejected: task '{task_id}' cannot depend on itself.")
        
        if task_id not in self.tasks:
            raise ValueError(f"Cannot add dependency: downstream task '{task_id}' not found in graph.")
        if depends_on_task_id not in self.tasks:
            raise ValueError(f"Cannot add dependency: prerequisite task '{depends_on_task_id}' not found in graph.")

        # Check for existing duplicate dependency edge
        for existing in self.dependencies:
            if existing.task_id == task_id and existing.depends_on_task_id == depends_on_task_id:
                raise ValueError(
                    f"Duplicate dependency rejected: '{task_id}' already depends on '{depends_on_task_id}'."
                )

        dep = TaskDependency(
            project_id=self.project_id,
            graph_version=self.version,
            task_id=task_id,
            depends_on_task_id=depends_on_task_id,
            dependency_type=dependency_type,
        )
        self.dependencies.append(dep)
        self.updated_at = utc_now_iso()
        return dep

    def remove_dependency(self, task_id: str, depends_on_task_id: str) -> bool:
        """Removes a specific dependency edge between two tasks."""
        initial_len = len(self.dependencies)
        self.dependencies = [
            dep for dep in self.dependencies
            if not (dep.task_id == task_id and dep.depends_on_task_id == depends_on_task_id)
        ]
        removed = len(self.dependencies) < initial_len
        if removed:
            self.updated_at = utc_now_iso()
        return removed

    # -------------------------------------------------------------------------
    # Graph Query Operations
    # -------------------------------------------------------------------------

    def get_dependencies(self, task_id: str) -> set[str]:
        """Returns the set of direct upstream prerequisite task IDs that task_id depends on."""
        return {dep.depends_on_task_id for dep in self.dependencies if dep.task_id == task_id}

    def get_dependents(self, task_id: str) -> set[str]:
        """Returns the set of direct downstream dependent task IDs that depend on task_id."""
        return {dep.task_id for dep in self.dependencies if dep.depends_on_task_id == task_id}

    def get_max_depth(self) -> int:
        """Computes the maximum directed path length (number of edge hops) from root to leaf in the DAG."""
        if not self.tasks or not self.dependencies:
            return 0
        
        # Build adjacency list: u -> list of downstream v
        adj: dict[str, list[str]] = {tid: [] for tid in self.tasks}
        in_degree: dict[str, int] = {tid: 0 for tid in self.tasks}
        for dep in self.dependencies:
            if dep.depends_on_task_id in adj and dep.task_id in in_degree:
                adj[dep.depends_on_task_id].append(dep.task_id)
                in_degree[dep.task_id] += 1

        # Distance map
        dist: dict[str, int] = {tid: 0 for tid in self.tasks}
        # Start from all root nodes (in_degree == 0)
        queue = [tid for tid, deg in in_degree.items() if deg == 0]

        visited_count = 0
        while queue:
            curr = queue.pop(0)
            visited_count += 1
            curr_dist = dist[curr]
            for neighbor in adj[curr]:
                if curr_dist + 1 > dist[neighbor]:
                    dist[neighbor] = curr_dist + 1
                in_degree[neighbor] -= 1
                if in_degree[neighbor] == 0:
                    queue.append(neighbor)

        return max(dist.values()) if dist else 0

    # -------------------------------------------------------------------------
    # DAG Validation & Cycle Detection
    # -------------------------------------------------------------------------

    def validate(self, budget: PlanningBudget | None = None) -> GraphValidationResult:
        """Validates all DAG invariants, cycle absence, missing references, and budget limits."""
        result = GraphValidationResult(is_valid=True)

        # 1. Missing task references & self dependencies
        seen_edges: set[tuple[str, str]] = set()
        for dep in self.dependencies:
            if dep.task_id == dep.depends_on_task_id:
                result.is_valid = False
                result.errors.append(f"Self-dependency detected: task '{dep.task_id}' depends on itself.")
            
            if dep.task_id not in self.tasks:
                result.is_valid = False
                result.missing_dependencies.append((dep.task_id, dep.depends_on_task_id))
            if dep.depends_on_task_id not in self.tasks:
                result.is_valid = False
                result.missing_dependencies.append((dep.task_id, dep.depends_on_task_id))

            edge = (dep.task_id, dep.depends_on_task_id)
            if edge in seen_edges:
                result.is_valid = False
                result.errors.append(f"Duplicate dependency edge detected: {dep.task_id} -> {dep.depends_on_task_id}")
            seen_edges.add(edge)

        # 2. Cycle Detection using DFS path tracing
        cycles = self._find_all_cycles()
        if cycles:
            result.is_valid = False
            result.cycles_detected = cycles
            for c in cycles:
                result.errors.append(f"Cycle detected: {' -> '.join(c)}")

        # 3. Planning Budget Verification (if budget specified)
        if budget:
            task_count = len(self.tasks)
            if task_count > budget.max_tasks:
                result.is_valid = False
                msg = f"Task count ({task_count}) exceeds maximum allowed budget ({budget.max_tasks})."
                result.budget_violations.append(msg)
                result.errors.append(msg)

            # Check fan-out (max outgoing dependencies per task)
            for tid in self.tasks:
                fanout = len(self.get_dependencies(tid))
                if fanout > budget.max_dependency_fanout:
                    result.is_valid = False
                    msg = (
                        f"Task '{tid}' dependency fanout ({fanout}) exceeds maximum allowed "
                        f"budget ({budget.max_dependency_fanout})."
                    )
                    result.budget_violations.append(msg)
                    result.errors.append(msg)

            # Check max depth
            if not cycles:
                depth = self.get_max_depth()
                if depth > budget.max_depth:
                    result.is_valid = False
                    msg = f"DAG depth ({depth} hops) exceeds maximum allowed budget ({budget.max_depth} hops)."
                    result.budget_violations.append(msg)
                    result.errors.append(msg)

        return result

    def _find_all_cycles(self) -> list[list[str]]:
        """Finds directed cycles in the graph using DFS recursion and returns explicit cycle paths."""
        adj: dict[str, list[str]] = {tid: [] for tid in self.tasks}
        for dep in self.dependencies:
            if dep.depends_on_task_id in adj and dep.task_id in self.tasks:
                # Directed edge: prerequisite -> downstream
                adj[dep.depends_on_task_id].append(dep.task_id)

        visited: dict[str, int] = {tid: 0 for tid in self.tasks}  # 0=unvisited, 1=visiting, 2=visited
        cycles: list[list[str]] = []
        path: list[str] = []

        def dfs(node: str) -> None:
            visited[node] = 1
            path.append(node)

            for neighbor in adj.get(node, []):
                if visited.get(neighbor) == 1:
                    # Cycle found: extract cycle from path
                    cycle_start = path.index(neighbor)
                    cycle = path[cycle_start:] + [neighbor]
                    cycles.append(cycle)
                elif visited.get(neighbor) == 0:
                    dfs(neighbor)

            path.pop()
            visited[node] = 2

        for tid in sorted(self.tasks.keys()):
            if visited[tid] == 0:
                dfs(tid)

        return cycles

    # -------------------------------------------------------------------------
    # Deterministic Topological Sorting
    # -------------------------------------------------------------------------

    def topological_sort(self) -> list[str]:
        """Returns deterministically sorted list of task IDs using Kahn's algorithm with priority tie-breakers."""
        validation = self.validate()
        if not validation.is_valid:
            if validation.cycles_detected:
                cycle_str = " -> ".join(validation.cycles_detected[0])
                raise GraphCycleError(f"Cannot topologically sort cyclic graph. Cycle: {cycle_str}", validation)
            raise GraphValidationError(f"Cannot topologically sort invalid graph: {validation.errors}", validation)

        if not self.tasks:
            return []

        # in_degree: number of unresolved prerequisite dependencies for each task
        in_degree: dict[str, int] = {tid: len(self.get_dependencies(tid)) for tid in self.tasks}
        # adj: prerequisite -> list of dependent tasks
        adj: dict[str, list[str]] = {tid: [] for tid in self.tasks}
        for dep in self.dependencies:
            adj[dep.depends_on_task_id].append(dep.task_id)

        # Min-heap queue with deterministic tie-breaker tuple:
        # (-priority_weight, task_id) -> highest priority tasks pop first; identical priority breaks ties by task_id ascending
        heap: list[tuple[int, str]] = []
        for tid, deg in in_degree.items():
            if deg == 0:
                p_weight = PRIORITY_WEIGHTS.get(self.tasks[tid].priority, 2)
                heapq.heappush(heap, (-p_weight, tid))

        ordered: list[str] = []
        while heap:
            _, curr_id = heapq.heappop(heap)
            ordered.append(curr_id)

            for dependent in sorted(adj[curr_id]):
                in_degree[dependent] -= 1
                if in_degree[dependent] == 0:
                    p_weight = PRIORITY_WEIGHTS.get(self.tasks[dependent].priority, 2)
                    heapq.heappush(heap, (-p_weight, dependent))

        if len(ordered) != len(self.tasks):
            raise GraphCycleError("Cycle detected during topological sorting.")

        return ordered

    # -------------------------------------------------------------------------
    # Ready Task Scheduling Logic
    # -------------------------------------------------------------------------

    def get_ready_tasks(self) -> list[Task]:
        """Calculates and returns all tasks currently READY for execution in deterministic priority order.
        
        A task is READY iff:
          1. task.status in (PENDING, READY)
          2. All prerequisite dependencies have task.status == COMPLETED
          3. No upstream prerequisite dependency has failed.
        """
        ready_tasks: list[Task] = []

        for tid, task in self.tasks.items():
            # Only unstarted / ready tasks are candidates
            if task.status not in (TaskStatus.PENDING, TaskStatus.READY):
                continue

            prereq_ids = self.get_dependencies(tid)
            all_prereqs_completed = True
            any_prereq_failed = False

            for pid in prereq_ids:
                prereq_task = self.tasks.get(pid)
                if not prereq_task:
                    all_prereqs_completed = False
                    break
                if prereq_task.status in (TaskStatus.FAILED, TaskStatus.INTEGRATION_CONFLICT, TaskStatus.NEEDS_HUMAN):
                    any_prereq_failed = True
                    break
                if prereq_task.status not in (TaskStatus.COMPLETED, TaskStatus.INTEGRATED, TaskStatus.READY_FOR_INTEGRATION):
                    all_prereqs_completed = False

            if all_prereqs_completed and not any_prereq_failed:
                ready_tasks.append(task)

        # Sort deterministically by priority descending, then task ID ascending
        ready_tasks.sort(
            key=lambda t: (-PRIORITY_WEIGHTS.get(t.priority, 2), t.id)
        )
        return ready_tasks

    # -------------------------------------------------------------------------
    # Failure Propagation Semantics
    # -------------------------------------------------------------------------

    def propagate_failures(self) -> list[tuple[str, str]]:
        """Propagates failure state from FAILED tasks down to all downstream dependent tasks.
        
        Downstream dependent tasks are transitioned to PAUSED with structured block metadata.
        Downstream tasks are NEVER marked FAILED unless they execute and fail themselves.
        
        Returns:
            list[tuple[task_id, blocked_by_task_id]] of tasks that were newly blocked.
        """
        blocked_records: list[tuple[str, str]] = []
        failed_task_ids = [
            tid for tid, t in self.tasks.items()
            if t.status in (TaskStatus.FAILED, TaskStatus.INTEGRATION_CONFLICT)
        ]

        for failed_id in failed_task_ids:
            failed_task = self.tasks.get(failed_id)
            if failed_task and not failed_task.is_required:
                # Optional task failure does not block downstream execution
                continue

            # BFS traverse all downstream dependents
            queue = [failed_id]
            visited = set()


            while queue:
                curr = queue.pop(0)
                dependents = self.get_dependents(curr)

                for dep_id in sorted(dependents):
                    if dep_id in visited:
                        continue
                    visited.add(dep_id)
                    dep_task = self.tasks.get(dep_id)

                    if dep_task and dep_task.status not in (
                        TaskStatus.COMPLETED,
                        TaskStatus.INTEGRATED,
                        TaskStatus.FAILED,
                        TaskStatus.INTEGRATION_CONFLICT,
                    ):
                        # Transition task to PAUSED if not already PAUSED
                        if dep_task.status == TaskStatus.PENDING:
                            dep_task.transition_to(TaskStatus.READY)
                            dep_task.transition_to(TaskStatus.RUNNING)
                            dep_task.transition_to(TaskStatus.PAUSED)
                        elif dep_task.status == TaskStatus.READY:
                            dep_task.transition_to(TaskStatus.RUNNING)
                            dep_task.transition_to(TaskStatus.PAUSED)
                        elif dep_task.status == TaskStatus.RUNNING:
                            dep_task.transition_to(TaskStatus.PAUSED)

                        dep_task.metadata = dep_task.metadata or {}
                        dep_task.metadata.update({
                            "blocked_by": curr,
                            "root_failure": failed_id,
                            "reason": f"Prerequisite task '{curr}' failed or is blocked by failure.",
                        })
                        blocked_records.append((dep_id, curr))
                        queue.append(dep_id)

        self.updated_at = utc_now_iso()
        return blocked_records
