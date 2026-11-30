"""Unit and integration tests for TaskGraph persistence, schema migration v2, and graph versioning."""

import os
import pytest
from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository
from src.project.models import Project
from src.tasks.models import Task, TaskStatus, TaskPriority
from src.tasks.graph import (
    TaskGraph,
    TaskDependency,
    GraphStatus,
    DependencyType,
    InvalidGraphStateError,
)


@pytest.fixture
def repo_setup(tmp_path):
    """Sets up an isolated SQLite database and repository."""
    db_path = str(tmp_path / "test_persistence.db")
    db = DatabaseManager(db_path=db_path)
    repo = PersistenceRepository(db)
    yield {
        "db": db,
        "db_path": db_path,
        "repo": repo,
    }
    db.close()


# =============================================================================
# 1. Graph Persistence Round-Trip Tests
# =============================================================================

def test_create_and_get_graph_round_trip(repo_setup):
    """Verifies atomic creation and reconstruction of a full TaskGraph with tasks and dependencies."""
    repo = repo_setup["repo"]
    proj = Project(id="proj-100", name="Project 100", root_path="/test", specification="Spec 100")
    repo.create_project(proj)

    graph = TaskGraph(
        id="graph-100-v1",
        project_id="proj-100",
        version=1,
        status=GraphStatus.DRAFT,
        metadata={"planner": "antigravity", "estimated_hours": 40},
    )

    t1 = Task(id="TASK-001", title="Database Setup", description="Setup DB schema", priority=TaskPriority.HIGH)
    t2 = Task(id="TASK-002", title="Repository Layer", description="Implement repos", priority=TaskPriority.MEDIUM)
    graph.add_task(t1)
    graph.add_task(t2)
    graph.add_dependency("TASK-002", "TASK-001")

    saved_graph = repo.create_graph(graph)
    assert saved_graph.id == "graph-100-v1"

    # Reload from persistence
    loaded_graph = repo.get_graph("proj-100", version=1)
    assert loaded_graph is not None
    assert loaded_graph.id == "graph-100-v1"
    assert loaded_graph.project_id == "proj-100"
    assert loaded_graph.version == 1
    assert loaded_graph.status == GraphStatus.DRAFT
    assert loaded_graph.metadata == {"planner": "antigravity", "estimated_hours": 40}

    # Verify tasks round-trip
    assert len(loaded_graph.tasks) == 2
    assert loaded_graph.tasks["TASK-001"].title == "Database Setup"
    assert loaded_graph.tasks["TASK-001"].priority == TaskPriority.HIGH
    assert loaded_graph.tasks["TASK-001"].graph_version == 1
    assert loaded_graph.tasks["TASK-002"].title == "Repository Layer"
    assert loaded_graph.tasks["TASK-002"].graph_version == 1

    # Verify dependencies round-trip
    assert len(loaded_graph.dependencies) == 1
    dep = loaded_graph.dependencies[0]
    assert dep.task_id == "TASK-002"
    assert dep.depends_on_task_id == "TASK-001"
    assert dep.dependency_type == DependencyType.BLOCKING
    assert dep.graph_version == 1

    # Reconstructed graph must validate and sort cleanly
    assert loaded_graph.validate().is_valid is True
    assert loaded_graph.topological_sort() == ["TASK-001", "TASK-002"]


def test_save_graph_updates_draft_structure(repo_setup):
    """Verifies save_graph successfully updates tasks and dependencies for a DRAFT graph."""
    repo = repo_setup["repo"]
    proj = Project(id="proj-101", name="P101", root_path="/test", specification="Spec")
    repo.create_project(proj)

    graph = TaskGraph(id="g-101", project_id="proj-101", version=1, status=GraphStatus.DRAFT)
    graph.add_task(Task(id="TASK-001", title="Task 1"))
    repo.create_graph(graph)

    # Mutate draft graph: add task 2 and dependency
    graph.add_task(Task(id="TASK-002", title="Task 2"))
    graph.add_dependency("TASK-002", "TASK-001")
    graph.metadata["updated_by"] = "reviewer"

    repo.save_graph(graph)

    loaded = repo.get_graph("proj-101", version=1)
    assert loaded is not None
    assert len(loaded.tasks) == 2
    assert len(loaded.dependencies) == 1
    assert loaded.metadata["updated_by"] == "reviewer"


# =============================================================================
# 2. Identity & Relational Constraint Tests
# =============================================================================

def test_duplicate_graph_version_rejected(repo_setup):
    """Verifies creating a duplicate (project_id, version) graph is rejected."""
    repo = repo_setup["repo"]
    proj = Project(id="proj-102", name="P102", root_path="/test", specification="Spec")
    repo.create_project(proj)

    g1 = TaskGraph(id="g-1", project_id="proj-102", version=1)
    repo.create_graph(g1)

    g2 = TaskGraph(id="g-2", project_id="proj-102", version=1)
    with pytest.raises(ValueError, match="already exists"):
        repo.create_graph(g2)


def test_same_task_id_in_different_graph_versions_allowed(repo_setup):
    """Verifies that task IDs (e.g. TASK-001) can cleanly exist in both v1 and v2 of the same project."""
    repo = repo_setup["repo"]
    proj = Project(id="proj-103", name="P103", root_path="/test", specification="Spec")
    repo.create_project(proj)

    # Version 1
    g1 = TaskGraph(id="g-103-v1", project_id="proj-103", version=1)
    g1.add_task(Task(id="TASK-001", title="V1 Architecture"))
    repo.create_graph(g1)

    # Version 2
    g2 = TaskGraph(id="g-103-v2", project_id="proj-103", version=2)
    g2.add_task(Task(id="TASK-001", title="V2 Revised Architecture"))
    repo.create_graph(g2)

    loaded_v1 = repo.get_graph("proj-103", version=1)
    loaded_v2 = repo.get_graph("proj-103", version=2)

    assert loaded_v1.tasks["TASK-001"].title == "V1 Architecture"
    assert loaded_v1.tasks["TASK-001"].graph_version == 1

    assert loaded_v2.tasks["TASK-001"].title == "V2 Revised Architecture"
    assert loaded_v2.tasks["TASK-001"].graph_version == 2


def test_save_dependency_rejects_cross_project_or_cross_version(repo_setup):
    """Verifies that foreign key and version constraints prevent dependencies crossing versions or projects."""
    repo = repo_setup["repo"]
    p1 = Project(id="proj-A", name="A", root_path="/test", specification="Spec")
    p2 = Project(id="proj-B", name="B", root_path="/test", specification="Spec")
    repo.create_project(p1)
    repo.create_project(p2)

    # Project A Version 1
    g_a1 = TaskGraph(id="g-a1", project_id="proj-A", version=1)
    g_a1.add_task(Task(id="TASK-A1"))
    repo.create_graph(g_a1)

    # Project A Version 2
    g_a2 = TaskGraph(id="g-a2", project_id="proj-A", version=2)
    g_a2.add_task(Task(id="TASK-A2"))
    repo.create_graph(g_a2)

    # Project B Version 1
    g_b1 = TaskGraph(id="g-b1", project_id="proj-B", version=1)
    g_b1.add_task(Task(id="TASK-B1"))
    repo.create_graph(g_b1)

    # 1. Cross-version dependency (TASK-A2 in v2 depends on TASK-A1 in v1) -> REJECTED
    dep_cross_version = TaskDependency(
        project_id="proj-A",
        graph_version=2,
        task_id="TASK-A2",
        depends_on_task_id="TASK-A1",  # TASK-A1 does not exist in v2
    )
    with pytest.raises(ValueError, match="does not exist in project 'proj-A' graph version 2"):
        repo.save_task_dependency(dep_cross_version)

    # 2. Cross-project dependency (TASK-A1 in proj-A depends on TASK-B1 in proj-B) -> REJECTED
    dep_cross_project = TaskDependency(
        project_id="proj-A",
        graph_version=1,
        task_id="TASK-A1",
        depends_on_task_id="TASK-B1",  # TASK-B1 does not exist in proj-A
    )
    with pytest.raises(ValueError, match="does not exist in project 'proj-A' graph version 1"):
        repo.save_task_dependency(dep_cross_project)


# =============================================================================
# 3. Version Isolation Tests (Mandatory Acceptance Category)
# =============================================================================

def test_graph_version_isolation_coexistence(repo_setup):
    """Mandatory test: Version 1 (A -> B) and Version 2 (A -> C) coexist with 0 contamination."""
    repo = repo_setup["repo"]
    proj = Project(id="proj-iso", name="Isolation Proj", root_path="/test", specification="Spec")
    repo.create_project(proj)

    # 1. Create and persist Version 1: A -> B
    g1 = TaskGraph(id="g-iso-v1", project_id="proj-iso", version=1)
    g1.add_task(Task(id="TASK-A", title="Task A (v1)"))
    g1.add_task(Task(id="TASK-B", title="Task B (v1)"))
    g1.add_dependency("TASK-B", "TASK-A")  # B depends on A
    repo.create_graph(g1)

    # 2. Create and persist Version 2: A -> C
    g2 = TaskGraph(id="g-iso-v2", project_id="proj-iso", version=2)
    g2.add_task(Task(id="TASK-A", title="Task A (v2)"))
    g2.add_task(Task(id="TASK-C", title="Task C (v2)"))
    g2.add_dependency("TASK-C", "TASK-A")  # C depends on A
    repo.create_graph(g2)

    # 3. Load Version 1 and verify strictly isolated topology
    v1 = repo.get_graph("proj-iso", version=1)
    assert v1 is not None
    assert set(v1.tasks.keys()) == {"TASK-A", "TASK-B"}
    assert len(v1.dependencies) == 1
    assert v1.dependencies[0].task_id == "TASK-B"
    assert v1.dependencies[0].depends_on_task_id == "TASK-A"
    assert v1.topological_sort() == ["TASK-A", "TASK-B"]

    # 4. Load Version 2 and verify strictly isolated topology
    v2 = repo.get_graph("proj-iso", version=2)
    assert v2 is not None
    assert set(v2.tasks.keys()) == {"TASK-A", "TASK-C"}
    assert len(v2.dependencies) == 1
    assert v2.dependencies[0].task_id == "TASK-C"
    assert v2.dependencies[0].depends_on_task_id == "TASK-A"
    assert v2.topological_sort() == ["TASK-A", "TASK-C"]

    # List all versions
    all_versions = repo.list_graph_versions("proj-iso")
    assert len(all_versions) == 2
    assert [v.version for v in all_versions] == [1, 2]


# =============================================================================
# 4. Graph Lifecycle & Immutability Tests
# =============================================================================

def test_graph_lifecycle_transitions_and_activation(repo_setup):
    """Verifies DRAFT -> APPROVED -> ACTIVE -> ARCHIVED and automatic archiving of prior ACTIVE graph."""
    repo = repo_setup["repo"]
    proj = Project(id="proj-life", name="Lifecycle Proj", root_path="/test", specification="Spec")
    repo.create_project(proj)

    g1 = TaskGraph(id="g-life-v1", project_id="proj-life", version=1, status=GraphStatus.DRAFT)
    repo.create_graph(g1)

    # 1. DRAFT -> APPROVED
    repo.update_graph_status("proj-life", version=1, target_status=GraphStatus.APPROVED)
    assert repo.get_graph("proj-life", version=1).status == GraphStatus.APPROVED

    # 2. APPROVED -> ACTIVE
    repo.update_graph_status("proj-life", version=1, target_status=GraphStatus.ACTIVE)
    active_g = repo.get_active_graph("proj-life")
    assert active_g is not None
    assert active_g.version == 1
    assert active_g.status == GraphStatus.ACTIVE

    # 3. Create v2, approve, and activate v2 -> v1 should become ARCHIVED automatically
    g2 = TaskGraph(id="g-life-v2", project_id="proj-life", version=2, status=GraphStatus.DRAFT)
    repo.create_graph(g2)
    repo.update_graph_status("proj-life", version=2, target_status=GraphStatus.APPROVED)
    repo.update_graph_status("proj-life", version=2, target_status=GraphStatus.ACTIVE)

    # v2 is active
    assert repo.get_active_graph("proj-life").version == 2

    # v1 transitioned to ARCHIVED
    assert repo.get_graph("proj-life", version=1).status == GraphStatus.ARCHIVED


def test_invalid_lifecycle_transition_fails_atomically(repo_setup):
    """Verifies invalid transitions (e.g. DRAFT -> ACTIVE) fail and preserve existing status."""
    repo = repo_setup["repo"]
    proj = Project(id="proj-inv", name="Inv Proj", root_path="/test", specification="Spec")
    repo.create_project(proj)

    g = TaskGraph(id="g-inv", project_id="proj-inv", version=1, status=GraphStatus.DRAFT)
    repo.create_graph(g)

    # DRAFT -> ACTIVE is illegal (must go through APPROVED)
    with pytest.raises(InvalidGraphStateError, match="cannot transition from DRAFT to ACTIVE"):
        repo.update_graph_status("proj-inv", version=1, target_status=GraphStatus.ACTIVE)

    assert repo.get_graph("proj-inv", version=1).status == GraphStatus.DRAFT


def test_active_graph_immutability_enforced(repo_setup):
    """Verifies that attempting to mutate tasks or dependencies on an ACTIVE graph is strictly rejected."""
    repo = repo_setup["repo"]
    proj = Project(id="proj-imm", name="Imm Proj", root_path="/test", specification="Spec")
    repo.create_project(proj)

    g = TaskGraph(id="g-imm", project_id="proj-imm", version=1, status=GraphStatus.DRAFT)
    g.add_task(Task(id="TASK-001"))
    g.add_task(Task(id="TASK-002"))
    g.add_dependency("TASK-002", "TASK-001")
    repo.create_graph(g)

    # Approve and activate
    repo.update_graph_status("proj-imm", version=1, target_status=GraphStatus.APPROVED)
    repo.update_graph_status("proj-imm", version=1, target_status=GraphStatus.ACTIVE)

    active_graph = repo.get_graph("proj-imm", version=1)
    assert active_graph.status == GraphStatus.ACTIVE

    # Attempt to mutate structure via save_graph -> REJECTED
    active_graph.add_task(Task(id="TASK-003"))
    with pytest.raises(InvalidGraphStateError, match="Cannot mutate structure of an ACTIVE task graph"):
        repo.save_graph(active_graph)

    # Attempt to add single dependency to active graph -> REJECTED
    dep = TaskDependency(project_id="proj-imm", graph_version=1, task_id="TASK-001", depends_on_task_id="TASK-002")
    with pytest.raises(InvalidGraphStateError, match="Cannot add dependency to an ACTIVE task graph"):
        repo.save_task_dependency(dep)


# =============================================================================
# 5. Transaction Safety & Rollback Tests
# =============================================================================

def test_atomic_graph_persistence_rollback_on_error(repo_setup):
    """Verifies that if any task or dependency fails during creation, the entire graph is rolled back."""
    repo = repo_setup["repo"]
    proj = Project(id="proj-tx", name="Tx Proj", root_path="/test", specification="Spec")
    repo.create_project(proj)

    graph = TaskGraph(id="g-tx", project_id="proj-tx", version=1)
    graph.add_task(Task(id="TASK-001"))
    # Add dependency referencing a non-existent task inside the graph object
    graph.dependencies.append(
        TaskDependency(project_id="proj-tx", graph_version=1, task_id="TASK-001", depends_on_task_id="NONEXISTENT")
    )

    with pytest.raises(ValueError, match="both tasks must exist within graph version 1"):
        repo.create_graph(graph)

    # Assert entire transaction rolled back: no graph, no tasks in DB
    assert repo.get_graph("proj-tx", version=1) is None
    assert repo.get_task("TASK-001") is None


# =============================================================================
# 6. Process Restart Reconstruction Test
# =============================================================================

def test_graph_persistence_survives_process_restart(repo_setup):
    """Simulates Process A creating graph in SQLite, exiting, and Process B reloading & validating."""
    db_path = repo_setup["db_path"]
    repo_a = repo_setup["repo"]

    # --- PROCESS A ---
    proj = Project(id="proj-restart", name="Restart Proj", root_path="/test", specification="Spec")
    repo_a.create_project(proj)

    g = TaskGraph(id="g-restart", project_id="proj-restart", version=1, status=GraphStatus.DRAFT)
    t1 = Task(id="TASK-001", priority=TaskPriority.HIGH, status=TaskStatus.COMPLETED)
    t2 = Task(id="TASK-002", priority=TaskPriority.CRITICAL, status=TaskStatus.PENDING)
    t3 = Task(id="TASK-003", priority=TaskPriority.LOW, status=TaskStatus.PENDING)
    g.add_task(t1)
    g.add_task(t2)
    g.add_task(t3)
    g.add_dependency("TASK-002", "TASK-001")
    g.add_dependency("TASK-003", "TASK-002")
    repo_a.create_graph(g)
    repo_a.update_graph_status("proj-restart", version=1, target_status=GraphStatus.APPROVED)
    repo_a.update_graph_status("proj-restart", version=1, target_status=GraphStatus.ACTIVE)

    # Process A exits: database closed
    repo_setup["db"].close()

    # --- PROCESS B ---
    db_b = DatabaseManager(db_path=db_path)
    repo_b = PersistenceRepository(db_b)

    reconstructed = repo_b.get_active_graph("proj-restart")
    assert reconstructed is not None
    assert reconstructed.id == "g-restart"
    assert reconstructed.status == GraphStatus.ACTIVE
    assert len(reconstructed.tasks) == 3
    assert len(reconstructed.dependencies) == 2

    # Verify DAG algorithms on reconstructed graph
    val = reconstructed.validate()
    assert val.is_valid is True

    # Topological order: 1 -> 2 -> 3
    assert reconstructed.topological_sort() == ["TASK-001", "TASK-002", "TASK-003"]

    # Ready tasks: TASK-001 is COMPLETED, so TASK-002 is unlocked and READY!
    ready_tasks = reconstructed.get_ready_tasks()
    assert len(ready_tasks) == 1
    assert ready_tasks[0].id == "TASK-002"

    db_b.close()


def test_duplicate_dependency_edge_rejected_in_db(repo_setup):
    """Verifies that inserting a duplicate dependency edge into SQLite is rejected by the UNIQUE constraint."""
    repo = repo_setup["repo"]
    proj = Project(id="proj-dup", name="Dup Proj", root_path="/test", specification="Spec")
    repo.create_project(proj)

    g = TaskGraph(id="g-dup", project_id="proj-dup", version=1)
    g.add_task(Task(id="TASK-001"))
    g.add_task(Task(id="TASK-002"))
    repo.create_graph(g)

    dep1 = TaskDependency(project_id="proj-dup", graph_version=1, task_id="TASK-002", depends_on_task_id="TASK-001")
    repo.save_task_dependency(dep1)

    dep2 = TaskDependency(project_id="proj-dup", graph_version=1, task_id="TASK-002", depends_on_task_id="TASK-001")
    with pytest.raises(Exception):  # SQLite IntegrityError: UNIQUE constraint failed
        repo.save_task_dependency(dep2)


def test_self_dependency_edge_rejected_in_db(repo_setup):
    """Verifies that inserting a self-dependency edge is rejected by CHECK constraint / repository validation."""
    repo = repo_setup["repo"]
    proj = Project(id="proj-self", name="Self Proj", root_path="/test", specification="Spec")
    repo.create_project(proj)

    g = TaskGraph(id="g-self", project_id="proj-self", version=1)
    g.add_task(Task(id="TASK-001"))
    repo.create_graph(g)

    dep_self = TaskDependency(project_id="proj-self", graph_version=1, task_id="TASK-001", depends_on_task_id="TASK-001")
    with pytest.raises(ValueError, match="cannot depend on itself"):
        repo.save_task_dependency(dep_self)


def test_migration_v1_to_v2_upgrades_existing_data_cleanly(tmp_path):
    """Verifies that a database with existing Phase 1 data (schema v1) upgrades cleanly to v2 without data loss."""
    import sqlite3
    from src.persistence.migrations import migration_v1, migration_v2

    db_path = str(tmp_path / "v1_legacy.db")
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    # 1. Apply only migration v1 and record schema version 1
    migration_v1(conn)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS schema_versions (
            version INTEGER PRIMARY KEY,
            description TEXT NOT NULL,
            applied_at DATETIME DEFAULT CURRENT_TIMESTAMP
        );
    """)
    cur.execute("INSERT INTO schema_versions (version, description) VALUES (1, 'Initial schema')")
    cur.execute(
        "INSERT INTO projects (id, name, root_path, specification, created_at, updated_at) VALUES ('p-old', 'Old', '/tmp', 'Spec', '2026-01-01', '2026-01-01')"
    )
    cur.execute(
        "INSERT INTO tasks (id, project_id, title, description, status, priority, created_at, updated_at) VALUES ('t-old', 'p-old', 'Old Task', 'Desc', 'PENDING', 'HIGH', '2026-01-01', '2026-01-01')"
    )
    cur.execute(
        "INSERT INTO runs (id, project_id, status, target_task_id, started_at, created_at, updated_at) VALUES ('r-old', 'p-old', 'ACTIVE', 't-old', '2026-01-01', '2026-01-01', '2026-01-01')"
    )
    conn.commit()
    conn.close()

    # 2. Open via DatabaseManager (which applies all pending migrations)
    db = DatabaseManager(db_path=db_path)
    repo = PersistenceRepository(db)

    assert db.get_schema_version() >= 2

    # Verify old data exists and is accessible
    proj = repo.get_project("p-old")
    assert proj is not None
    assert proj.name == "Old"

    task = repo.get_task("t-old")
    assert task is not None
    assert task.title == "Old Task"
    assert task.graph_version == 1

    run = repo.get_run("r-old")
    assert run is not None
    assert run.target_task_id == "t-old"

    # Now verify new TaskGraph features can be used on this upgraded DB
    g = TaskGraph(id="g-new", project_id="p-old", version=1)
    g.add_task(task)
    repo.create_graph(g)

    loaded_g = repo.get_graph("p-old", version=1)
    assert loaded_g is not None
    assert loaded_g.tasks["t-old"].title == "Old Task"

    db.close()

