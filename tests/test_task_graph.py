"""Comprehensive unit and behavioral tests for TaskGraph domain model and DAG engine."""

import pytest
from src.tasks.models import Task, TaskStatus, TaskPriority
from src.tasks.graph import (
    TaskGraph,
    TaskDependency,
    GraphStatus,
    DependencyType,
    PlanningBudget,
    GraphValidationResult,
    GraphValidationError,
    GraphCycleError,
    InvalidGraphStateError,
)


# =============================================================================
# 1. Graph Construction & Node/Edge Operations
# =============================================================================

def test_graph_add_task_success():
    """Verifies adding unique tasks binds them to graph project and version."""
    graph = TaskGraph(project_id="proj-1", version=1)
    task1 = Task(id="TASK-001", title="Task 1")
    task2 = Task(id="TASK-002", title="Task 2")

    graph.add_task(task1)
    graph.add_task(task2)

    assert len(graph.tasks) == 2
    assert graph.get_task("TASK-001") == task1
    assert task1.project_id == "proj-1"
    assert task1.graph_version == 1


def test_graph_add_task_rejects_empty_or_duplicate_id():
    """Verifies duplicate task IDs and empty IDs are rejected."""
    graph = TaskGraph(project_id="proj-1", version=1)
    
    with pytest.raises(ValueError, match="Task ID cannot be empty"):
        graph.add_task(Task(id="", title="Empty ID"))

    task1 = Task(id="TASK-001", title="Task 1")
    graph.add_task(task1)

    with pytest.raises(ValueError, match="Duplicate task ID 'TASK-001'"):
        graph.add_task(Task(id="TASK-001", title="Duplicate"))


def test_graph_remove_task_cleans_associated_dependencies():
    """Verifies removing a task removes the node and cleans all incident dependency edges."""
    graph = TaskGraph(project_id="proj-1", version=1)
    t1 = Task(id="TASK-001")
    t2 = Task(id="TASK-002")
    t3 = Task(id="TASK-003")
    graph.add_task(t1)
    graph.add_task(t2)
    graph.add_task(t3)

    graph.add_dependency("TASK-002", "TASK-001")  # 2 depends on 1
    graph.add_dependency("TASK-003", "TASK-002")  # 3 depends on 2

    assert len(graph.dependencies) == 2

    # Remove middle task (TASK-002)
    graph.remove_task("TASK-002")
    assert graph.get_task("TASK-002") is None
    assert len(graph.dependencies) == 0


def test_graph_add_dependency_success_and_queries():
    """Verifies valid dependency addition, retrieval, and removal."""
    graph = TaskGraph(project_id="proj-1", version=1)
    t1 = Task(id="TASK-001")
    t2 = Task(id="TASK-002")
    graph.add_task(t1)
    graph.add_task(t2)

    dep = graph.add_dependency(task_id="TASK-002", depends_on_task_id="TASK-001")
    assert dep.task_id == "TASK-002"
    assert dep.depends_on_task_id == "TASK-001"
    assert dep.dependency_type == DependencyType.BLOCKING
    assert dep.graph_version == 1

    assert graph.get_dependencies("TASK-002") == {"TASK-001"}
    assert graph.get_dependents("TASK-001") == {"TASK-002"}

    assert graph.remove_dependency("TASK-002", "TASK-001") is True
    assert graph.get_dependencies("TASK-002") == set()
    assert graph.remove_dependency("TASK-002", "TASK-001") is False


def test_graph_add_dependency_rejects_self_dependency():
    """Verifies self-dependencies are strictly rejected."""
    graph = TaskGraph(project_id="proj-1", version=1)
    t1 = Task(id="TASK-001")
    graph.add_task(t1)

    with pytest.raises(ValueError, match="Self-dependency rejected"):
        graph.add_dependency("TASK-001", "TASK-001")


def test_graph_add_dependency_rejects_missing_task_references():
    """Verifies dependencies referencing unknown tasks are rejected."""
    graph = TaskGraph(project_id="proj-1", version=1)
    t1 = Task(id="TASK-001")
    graph.add_task(t1)

    with pytest.raises(ValueError, match="prerequisite task 'TASK-999' not found"):
        graph.add_dependency("TASK-001", "TASK-999")

    with pytest.raises(ValueError, match="downstream task 'TASK-888' not found"):
        graph.add_dependency("TASK-888", "TASK-001")


def test_graph_add_dependency_rejects_duplicate_edge():
    """Verifies duplicate dependency edges between same pair are rejected."""
    graph = TaskGraph(project_id="proj-1", version=1)
    t1 = Task(id="TASK-001")
    t2 = Task(id="TASK-002")
    graph.add_task(t1)
    graph.add_task(t2)

    graph.add_dependency("TASK-002", "TASK-001")
    with pytest.raises(ValueError, match="Duplicate dependency rejected"):
        graph.add_dependency("TASK-002", "TASK-001")


def test_graph_rejects_non_blocking_dependency():
    """Verifies that Phase 2 MVP strictly enforces BLOCKING dependency type."""
    graph = TaskGraph(project_id="proj-1", version=1)
    t1 = Task(id="TASK-001")
    t2 = Task(id="TASK-002")
    graph.add_task(t1)
    graph.add_task(t2)

    with pytest.raises(ValueError, match="Phase 2 MVP supports ONLY 'BLOCKING'"):
        graph.add_dependency("TASK-002", "TASK-001", dependency_type="OPTIONAL")  # type: ignore


# =============================================================================
# 2. Cycle Detection & Graph Validation
# =============================================================================

def test_cycle_detection_two_node_cycle():
    """Detects A -> B -> A cycle and returns actionable diagnostics."""
    graph = TaskGraph(project_id="proj-1")
    graph.add_task(Task(id="TASK-A"))
    graph.add_task(Task(id="TASK-B"))

    graph.dependencies.append(TaskDependency(task_id="TASK-B", depends_on_task_id="TASK-A"))
    graph.dependencies.append(TaskDependency(task_id="TASK-A", depends_on_task_id="TASK-B"))

    validation = graph.validate()
    assert validation.is_valid is False
    assert len(validation.cycles_detected) >= 1
    assert "Cycle detected: TASK-A -> TASK-B -> TASK-A" in validation.diagnostic_summary


def test_cycle_detection_three_node_cycle():
    """Detects A -> B -> C -> A cycle."""
    graph = TaskGraph(project_id="proj-1")
    graph.add_task(Task(id="TASK-A"))
    graph.add_task(Task(id="TASK-B"))
    graph.add_task(Task(id="TASK-C"))

    graph.dependencies.append(TaskDependency(task_id="TASK-B", depends_on_task_id="TASK-A"))
    graph.dependencies.append(TaskDependency(task_id="TASK-C", depends_on_task_id="TASK-B"))
    graph.dependencies.append(TaskDependency(task_id="TASK-A", depends_on_task_id="TASK-C"))

    validation = graph.validate()
    assert validation.is_valid is False
    assert any("TASK-A -> TASK-B -> TASK-C -> TASK-A" in " -> ".join(c) for c in validation.cycles_detected)


def test_cycle_detection_complex_branch_cycle():
    """Detects cycle in a branched graph: Root -> A -> B -> C -> D -> B."""
    graph = TaskGraph(project_id="proj-1")
    for tid in ["TASK-R", "TASK-A", "TASK-B", "TASK-C", "TASK-D", "TASK-E"]:
        graph.add_task(Task(id=tid))

    graph.dependencies.append(TaskDependency(task_id="TASK-A", depends_on_task_id="TASK-R"))
    graph.dependencies.append(TaskDependency(task_id="TASK-B", depends_on_task_id="TASK-A"))
    graph.dependencies.append(TaskDependency(task_id="TASK-C", depends_on_task_id="TASK-B"))
    graph.dependencies.append(TaskDependency(task_id="TASK-D", depends_on_task_id="TASK-C"))
    graph.dependencies.append(TaskDependency(task_id="TASK-B", depends_on_task_id="TASK-D"))  # Cycle B->C->D->B
    graph.dependencies.append(TaskDependency(task_id="TASK-E", depends_on_task_id="TASK-D"))

    validation = graph.validate()
    assert validation.is_valid is False
    assert any("TASK-B -> TASK-C -> TASK-D -> TASK-B" in " -> ".join(c) for c in validation.cycles_detected)


def test_diamond_graph_has_no_cycles():
    """Verifies a diamond graph (A -> B, A -> C, B -> D, C -> D) is valid and cycle-free."""
    graph = TaskGraph(project_id="proj-1")
    for tid in ["TASK-A", "TASK-B", "TASK-C", "TASK-D"]:
        graph.add_task(Task(id=tid))

    graph.add_dependency("TASK-B", "TASK-A")
    graph.add_dependency("TASK-C", "TASK-A")
    graph.add_dependency("TASK-D", "TASK-B")
    graph.add_dependency("TASK-D", "TASK-C")

    validation = graph.validate()
    assert validation.is_valid is True
    assert len(validation.cycles_detected) == 0
    assert "GRAPH_VALID" in validation.diagnostic_summary


# =============================================================================
# 3. Planning Budget Constraints
# =============================================================================

def test_planning_budget_violations():
    """Verifies budget limit enforcement for max_tasks, max_depth, and fanout."""
    graph = TaskGraph(project_id="proj-1")
    for i in range(1, 6):
        graph.add_task(Task(id=f"TASK-{i:03d}"))

    # Linear chain: 1 -> 2 -> 3 -> 4 -> 5 (depth = 4 edge hops)
    graph.add_dependency("TASK-002", "TASK-001")
    graph.add_dependency("TASK-003", "TASK-002")
    graph.add_dependency("TASK-004", "TASK-003")
    graph.add_dependency("TASK-005", "TASK-004")

    # 1. max_tasks violation (limit = 4, tasks = 5)
    b1 = PlanningBudget(max_tasks=4, max_depth=10, max_dependency_fanout=10)
    v1 = graph.validate(budget=b1)
    assert v1.is_valid is False
    assert any("exceeds maximum allowed budget (4)" in viol for viol in v1.budget_violations)

    # 2. max_depth violation (limit = 2 hops, actual = 4 hops)
    b2 = PlanningBudget(max_tasks=10, max_depth=2, max_dependency_fanout=10)
    v2 = graph.validate(budget=b2)
    assert v2.is_valid is False
    assert any("DAG depth (4 hops) exceeds maximum allowed budget (2 hops)" in viol for viol in v2.budget_violations)

    # 3. max_dependency_fanout violation
    fanout_graph = TaskGraph(project_id="proj-1")
    fanout_graph.add_task(Task(id="TASK-ROOT"))
    for i in range(1, 5):
        tid = f"TASK-DEP-{i}"
        fanout_graph.add_task(Task(id=tid))
        fanout_graph.add_dependency("TASK-ROOT", tid)  # ROOT has 4 outgoing dependencies

    b3 = PlanningBudget(max_tasks=10, max_depth=10, max_dependency_fanout=2)
    v3 = fanout_graph.validate(budget=b3)
    assert v3.is_valid is False
    assert any("dependency fanout (4) exceeds maximum allowed budget (2)" in viol for viol in v3.budget_violations)


# =============================================================================
# 4. Deterministic Topological Sorting
# =============================================================================

def test_topological_sort_linear_chain():
    """Sorts simple linear dependency chain."""
    graph = TaskGraph(project_id="proj-1")
    graph.add_task(Task(id="TASK-003", priority=TaskPriority.LOW))
    graph.add_task(Task(id="TASK-001", priority=TaskPriority.LOW))
    graph.add_task(Task(id="TASK-002", priority=TaskPriority.LOW))

    graph.add_dependency("TASK-002", "TASK-001")  # 1 -> 2
    graph.add_dependency("TASK-003", "TASK-002")  # 2 -> 3

    order = graph.topological_sort()
    assert order == ["TASK-001", "TASK-002", "TASK-003"]


def test_topological_sort_deterministic_priority_tie_breaking():
    """Verifies deterministic sorting when multiple nodes have in_degree == 0 using priority and task ID."""
    graph = TaskGraph(project_id="proj-1")
    # All are root tasks (in_degree = 0)
    t_med1 = Task(id="TASK-001", priority=TaskPriority.MEDIUM)
    t_crit = Task(id="TASK-002", priority=TaskPriority.CRITICAL)
    t_high = Task(id="TASK-003", priority=TaskPriority.HIGH)
    t_med2 = Task(id="TASK-004", priority=TaskPriority.MEDIUM)
    t_low  = Task(id="TASK-005", priority=TaskPriority.LOW)

    for t in [t_med1, t_crit, t_high, t_med2, t_low]:
        graph.add_task(t)

    # Expected order: CRITICAL (TASK-002) -> HIGH (TASK-003) -> MEDIUM tie-break (TASK-001 then TASK-004) -> LOW (TASK-005)
    order = graph.topological_sort()
    assert order == ["TASK-002", "TASK-003", "TASK-001", "TASK-004", "TASK-005"]


def test_topological_sort_diamond_graph():
    """Verifies topological sorting on diamond graph."""
    graph = TaskGraph(project_id="proj-1")
    graph.add_task(Task(id="TASK-A", priority=TaskPriority.HIGH))
    graph.add_task(Task(id="TASK-B", priority=TaskPriority.CRITICAL))
    graph.add_task(Task(id="TASK-C", priority=TaskPriority.MEDIUM))
    graph.add_task(Task(id="TASK-D", priority=TaskPriority.LOW))

    graph.add_dependency("TASK-B", "TASK-A")  # A -> B
    graph.add_dependency("TASK-C", "TASK-A")  # A -> C
    graph.add_dependency("TASK-D", "TASK-B")  # B -> D
    graph.add_dependency("TASK-D", "TASK-C")  # C -> D

    order = graph.topological_sort()
    # A must come first. Then B (CRITICAL) before C (MEDIUM). D must come last.
    assert order == ["TASK-A", "TASK-B", "TASK-C", "TASK-D"]


def test_topological_sort_raises_on_cycle():
    """Verifies GraphCycleError is raised when trying to sort a graph with a cycle."""
    graph = TaskGraph(project_id="proj-1")
    graph.add_task(Task(id="TASK-1"))
    graph.add_task(Task(id="TASK-2"))
    graph.dependencies.append(TaskDependency(task_id="TASK-2", depends_on_task_id="TASK-1"))
    graph.dependencies.append(TaskDependency(task_id="TASK-1", depends_on_task_id="TASK-2"))

    with pytest.raises(GraphCycleError, match="Cannot topologically sort cyclic graph"):
        graph.topological_sort()


def test_topological_sort_empty_graph():
    """Verifies empty graph sorts to empty list."""
    graph = TaskGraph(project_id="proj-1")
    assert graph.topological_sort() == []


# =============================================================================
# 5. Ready-Task Calculation
# =============================================================================

def test_ready_tasks_root_nodes_initially_ready():
    """Root nodes with no prerequisites are immediately READY."""
    graph = TaskGraph(project_id="proj-1")
    t1 = Task(id="TASK-001", priority=TaskPriority.HIGH, status=TaskStatus.PENDING)
    t2 = Task(id="TASK-002", priority=TaskPriority.CRITICAL, status=TaskStatus.PENDING)
    t3 = Task(id="TASK-003", priority=TaskPriority.LOW, status=TaskStatus.PENDING)
    graph.add_task(t1)
    graph.add_task(t2)
    graph.add_task(t3)

    graph.add_dependency("TASK-003", "TASK-001")  # 3 depends on 1

    ready = graph.get_ready_tasks()
    # TASK-002 and TASK-001 are ready. TASK-002 (CRITICAL) comes first.
    assert [t.id for t in ready] == ["TASK-002", "TASK-001"]


def test_ready_tasks_unlock_upon_dependency_completion():
    """Dependent tasks become READY only when all prerequisites are COMPLETED."""
    graph = TaskGraph(project_id="proj-1")
    t1 = Task(id="TASK-001", status=TaskStatus.PENDING)
    t2 = Task(id="TASK-002", status=TaskStatus.PENDING)
    t3 = Task(id="TASK-003", status=TaskStatus.PENDING)
    graph.add_task(t1)
    graph.add_task(t2)
    graph.add_task(t3)

    # 3 depends on 1 and 2
    graph.add_dependency("TASK-003", "TASK-001")
    graph.add_dependency("TASK-003", "TASK-002")

    assert [t.id for t in graph.get_ready_tasks()] == ["TASK-001", "TASK-002"]

    # 1 completes, 2 still pending -> 3 is NOT ready
    t1.status = TaskStatus.COMPLETED
    assert [t.id for t in graph.get_ready_tasks()] == ["TASK-002"]

    # 2 completes -> 3 is unlocked and READY
    t2.status = TaskStatus.COMPLETED
    assert [t.id for t in graph.get_ready_tasks()] == ["TASK-003"]


def test_ready_tasks_blocked_by_failed_upstream_dependency():
    """If an upstream prerequisite has FAILED, downstream task is NOT ready."""
    graph = TaskGraph(project_id="proj-1")
    t1 = Task(id="TASK-001", status=TaskStatus.FAILED)
    t2 = Task(id="TASK-002", status=TaskStatus.PENDING)
    graph.add_task(t1)
    graph.add_task(t2)

    graph.add_dependency("TASK-002", "TASK-001")

    # TASK-002 must NOT be ready because TASK-001 failed
    assert graph.get_ready_tasks() == []


# =============================================================================
# 6. Failure Propagation Semantics
# =============================================================================

def test_failure_propagation_pauses_downstream_dependents():
    """Verifies that upstream failure cascades PAUSED state with block metadata to all downstream tasks."""
    graph = TaskGraph(project_id="proj-1")
    t_a = Task(id="TASK-A", status=TaskStatus.FAILED)
    t_b = Task(id="TASK-B", status=TaskStatus.PENDING)
    t_c = Task(id="TASK-C", status=TaskStatus.READY)
    t_d = Task(id="TASK-D", status=TaskStatus.PENDING)
    t_unrelated = Task(id="TASK-OTHER", status=TaskStatus.PENDING)

    for t in [t_a, t_b, t_c, t_d, t_unrelated]:
        graph.add_task(t)

    # A -> B -> C -> D
    graph.add_dependency("TASK-B", "TASK-A")
    graph.add_dependency("TASK-C", "TASK-B")
    graph.add_dependency("TASK-D", "TASK-C")

    blocked = graph.propagate_failures()

    # B, C, D must be paused
    assert t_b.status == TaskStatus.PAUSED
    assert t_b.metadata["blocked_by"] == "TASK-A"
    assert t_b.metadata["root_failure"] == "TASK-A"

    assert t_c.status == TaskStatus.PAUSED
    assert t_c.metadata["blocked_by"] == "TASK-B"
    assert t_c.metadata["root_failure"] == "TASK-A"

    assert t_d.status == TaskStatus.PAUSED
    assert t_d.metadata["blocked_by"] == "TASK-C"
    assert t_d.metadata["root_failure"] == "TASK-A"

    # Unrelated task remains untouched
    assert t_unrelated.status == TaskStatus.PENDING

    # Invariant: downstream tasks are NEVER marked FAILED
    assert t_b.status != TaskStatus.FAILED
    assert t_c.status != TaskStatus.FAILED
    assert t_d.status != TaskStatus.FAILED


# =============================================================================
# 7. Graph Approval & Lifecycle State Machine
# =============================================================================

def test_graph_approval_lifecycle_state_machine():
    """Verifies legal graph status transitions: DRAFT -> APPROVED -> ACTIVE -> ARCHIVED."""
    graph = TaskGraph(project_id="proj-1")
    assert graph.status == GraphStatus.DRAFT

    # DRAFT -> APPROVED
    graph.set_status(GraphStatus.APPROVED)
    assert graph.status == GraphStatus.APPROVED

    # APPROVED -> ACTIVE
    graph.set_status(GraphStatus.ACTIVE)
    assert graph.status == GraphStatus.ACTIVE

    # ACTIVE -> ARCHIVED
    graph.set_status(GraphStatus.ARCHIVED)
    assert graph.status == GraphStatus.ARCHIVED

    # ARCHIVED cannot transition to anything
    with pytest.raises(InvalidGraphStateError, match="cannot transition from ARCHIVED"):
        graph.set_status(GraphStatus.ACTIVE)


def test_graph_illegal_status_transition_rejected():
    """Verifies direct illegal transitions (e.g. DRAFT -> ACTIVE) are rejected."""
    graph = TaskGraph(project_id="proj-1")
    assert graph.status == GraphStatus.DRAFT

    # Cannot skip approval (DRAFT -> ACTIVE is illegal)
    with pytest.raises(InvalidGraphStateError, match="cannot transition from DRAFT to ACTIVE"):
        graph.set_status(GraphStatus.ACTIVE)
