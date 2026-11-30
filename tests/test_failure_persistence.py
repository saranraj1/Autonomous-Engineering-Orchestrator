"""Persistence tests for FailureRecord entities, composite identity isolation, and remediation lifecycles."""

import pytest
from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository
from src.project.models import Project
from src.tasks.models import Task, TaskPriority, TaskStatus
from src.tasks.graph import TaskGraph, GraphStatus
from src.diagnostics.models import (
    FailureRecord,
    FailureClass,
    RemediationStatus,
    DiagnosticDetail,
    DiagnosticConfidence,
)


@pytest.fixture
def repo(tmp_path):
    db_path = str(tmp_path / "test_failures.db")
    db = DatabaseManager(db_path)
    return PersistenceRepository(db)


def test_failure_persistence_and_composite_identity(repo):
    """Verifies that failures persist with graph-scoped composite identity (project_id, graph_version, task_id)."""
    # Create project and graph version 1 and 2
    proj = Project(name="Fail Proj", root_path="/test", specification="Spec")
    repo.create_project(proj)

    t1 = Task(id="TASK-1", project_id=proj.id, title="Task 1", description="D", status=TaskStatus.READY, priority=TaskPriority.HIGH)
    g1 = TaskGraph(project_id=proj.id, version=1, status=GraphStatus.ACTIVE, tasks={"TASK-1": t1})
    repo.save_graph(g1)

    t1_v2 = Task(id="TASK-1", project_id=proj.id, title="Task 1 v2", description="D2", status=TaskStatus.READY, priority=TaskPriority.HIGH)
    g2 = TaskGraph(project_id=proj.id, version=2, status=GraphStatus.ACTIVE, tasks={"TASK-1": t1_v2})
    repo.save_graph(g2)

    # Persist failure in Version 1
    fail_v1 = FailureRecord(
        project_id=proj.id,
        graph_version=1,
        task_id="TASK-1",
        failure_class=FailureClass.CLASS_A_REPAIRABLE,
        diagnostic=DiagnosticDetail(
            error_type="AssertionError",
            error_message="Test failed in v1",
            suspect_files=("test_v1.py",),
            confidence=DiagnosticConfidence.HIGH,
        ),
        remediation_status=RemediationStatus.DETECTED,
        attempt_number=1,
        classification_reason="Assertion failed",
    )
    repo.create_failure_record(fail_v1)

    # Persist failure in Version 2
    fail_v2 = FailureRecord(
        project_id=proj.id,
        graph_version=2,
        task_id="TASK-1",
        failure_class=FailureClass.CLASS_B_CORRUPTED,
        diagnostic=DiagnosticDetail(
            error_type="GitError",
            error_message="Worktree corrupt in v2",
            confidence=DiagnosticConfidence.MEDIUM,
        ),
        remediation_status=RemediationStatus.DETECTED,
        attempt_number=1,
        classification_reason="Corrupt state",
    )
    repo.create_failure_record(fail_v2)

    # Verify version isolation
    v1_fails = repo.get_failures_for_task(proj.id, "TASK-1", graph_version=1)
    assert len(v1_fails) == 1
    assert v1_fails[0].failure_class == FailureClass.CLASS_A_REPAIRABLE
    assert v1_fails[0].diagnostic.error_message == "Test failed in v1"

    v2_fails = repo.get_failures_for_task(proj.id, "TASK-1", graph_version=2)
    assert len(v2_fails) == 1
    assert v2_fails[0].failure_class == FailureClass.CLASS_B_CORRUPTED

    # Verify latest failure lookup
    latest = repo.get_latest_failure_for_task(proj.id, "TASK-1", graph_version=1)
    assert latest is not None
    assert latest.id == fail_v1.id


def test_remediation_status_transitions(repo):
    """Verifies legal and illegal remediation status lifecycle transitions."""
    proj = Project(name="Lifecycle Proj", root_path="/test", specification="Spec")
    repo.create_project(proj)
    t = Task(id="TASK-LIFE", project_id=proj.id, title="T", description="D", status=TaskStatus.READY, priority=TaskPriority.HIGH)
    g = TaskGraph(project_id=proj.id, version=1, status=GraphStatus.ACTIVE, tasks={"TASK-LIFE": t})
    repo.save_graph(g)

    fail = FailureRecord(
        project_id=proj.id,
        graph_version=1,
        task_id="TASK-LIFE",
        failure_class=FailureClass.CLASS_A_REPAIRABLE,
        diagnostic=DiagnosticDetail(error_type="AssertionError", error_message="Fail"),
        remediation_status=RemediationStatus.DETECTED,
    )
    repo.create_failure_record(fail)

    # 1. Legal: DETECTED -> PENDING_RETRY
    repo.update_failure_remediation_status(fail.id, RemediationStatus.PENDING_RETRY)
    updated = repo.get_latest_failure_for_task(proj.id, "TASK-LIFE", 1)
    assert updated.remediation_status == RemediationStatus.PENDING_RETRY

    # 2. Legal: PENDING_RETRY -> REPAIRED
    repo.update_failure_remediation_status(fail.id, RemediationStatus.REPAIRED)
    updated = repo.get_latest_failure_for_task(proj.id, "TASK-LIFE", 1)
    assert updated.remediation_status == RemediationStatus.REPAIRED

    # 3. Illegal: REPAIRED -> PENDING_RETRY (Terminal state)
    with pytest.raises(ValueError, match="Illegal remediation status transition"):
        repo.update_failure_remediation_status(fail.id, RemediationStatus.PENDING_RETRY)


def test_mark_task_failures_repaired(repo):
    """Verifies bulk transition of all active failures to REPAIRED upon task completion."""
    proj = Project(name="Bulk Proj", root_path="/test", specification="Spec")
    repo.create_project(proj)
    t = Task(id="TASK-BULK", project_id=proj.id, title="T", description="D", status=TaskStatus.READY, priority=TaskPriority.HIGH)
    g = TaskGraph(project_id=proj.id, version=1, status=GraphStatus.ACTIVE, tasks={"TASK-BULK": t})
    repo.save_graph(g)

    for att in (1, 2):
        fail = FailureRecord(
            project_id=proj.id,
            graph_version=1,
            task_id="TASK-BULK",
            failure_class=FailureClass.CLASS_A_REPAIRABLE,
            diagnostic=DiagnosticDetail(error_type="AssertionError", error_message=f"Attempt {att}"),
            remediation_status=RemediationStatus.PENDING_RETRY,
            attempt_number=att,
        )
        repo.create_failure_record(fail)

    repaired_count = repo.mark_task_failures_repaired(proj.id, "TASK-BULK", 1)
    assert repaired_count == 2

    all_fails = repo.get_failures_for_task(proj.id, "TASK-BULK", 1)
    assert all(f.remediation_status == RemediationStatus.REPAIRED for f in all_fails)
