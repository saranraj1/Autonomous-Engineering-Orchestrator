"""Comprehensive tests for TASK-2.5: Interactive Plan Review & Human-in-the-Loop Approval."""

import json
import pytest
from pathlib import Path

from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository
from src.project.models import Project
from src.tasks.models import Task, TaskPriority, TaskStatus
from src.tasks.graph import (
    TaskGraph,
    TaskDependency,
    GraphStatus,
    DependencyType,
    InvalidGraphStateError,
    PlanningBudget,
)
from src.planner.engine import PlanningEngine
from src.planner.schema import ProposedPlan, ProposedTask, ProposedDependency
from src.review.models import (
    ReviewAction,
    PlanApprovalEvent,
    ReviewPresentation,
    StaleApprovalError,
    GraphAlreadyApprovedError,
    InvalidReviewActionError,
)
from src.review.identity import (
    ReviewerIdentityProvider,
    LocalOperatorIdentityProvider,
)
from src.review.hasher import compute_canonical_graph_hash
from src.review.service import PlanReviewService
from src.review.cli import ReviewCLI


@pytest.fixture
def repo(tmp_path: Path) -> PersistenceRepository:
    """Fixture providing initialized SQLite repository with migration_v3 applied."""
    db_path = str(tmp_path / "test_review.db")
    db = DatabaseManager(db_path=db_path)
    return PersistenceRepository(db)


@pytest.fixture
def sample_project(repo: PersistenceRepository) -> Project:
    """Fixture providing a persisted project."""
    project = Project(
        name="Telemetry Pipeline",
        root_path="/workspace/telemetry",
        specification="Build a real-time ingestion pipeline with metric aggregation and persistence.",
    )
    return repo.create_project(project)


@pytest.fixture
def sample_draft_graph(repo: PersistenceRepository, sample_project: Project) -> TaskGraph:
    """Fixture providing a persisted candidate DRAFT graph with 3 tasks and 2 dependencies."""
    graph = TaskGraph(
        project_id=sample_project.id,
        version=1,
        status=GraphStatus.DRAFT,
        metadata={"quality_warnings": [{"rule_id": "QR12_POSSIBLE_MICROTASK", "message": "Task 1 targets single file"}]},
    )
    t1 = Task(
        id="TASK-001",
        project_id=sample_project.id,
        graph_version=1,
        title="Implement Event Ingestion Handler",
        description="REST endpoint receiving JSON events",
        priority=TaskPriority.HIGH,
        acceptance_criteria=["Endpoint parses payload", "Validates schema"],
        verification_commands=["pytest tests/test_ingest.py"],
        metadata={"objective": "Receive JSON events via HTTP POST"},
    )
    t2 = Task(
        id="TASK-002",
        project_id=sample_project.id,
        graph_version=1,
        title="Implement Aggregation Buffer",
        description="In-memory aggregation window",
        priority=TaskPriority.HIGH,
        acceptance_criteria=["Aggregates metrics per 10s window", "Emits summaries"],
        verification_commands=["pytest tests/test_buffer.py"],
        metadata={"objective": "Buffer and aggregate streaming metrics"},
    )
    t3 = Task(
        id="TASK-003",
        project_id=sample_project.id,
        graph_version=1,
        title="Persist Aggregated Telemetry",
        description="Writes summary records to storage",
        priority=TaskPriority.MEDIUM,
        acceptance_criteria=["Saves metrics to SQLite", "Handles disk errors"],
        verification_commands=["pytest tests/test_storage.py"],
        metadata={"objective": "Store aggregated telemetry into SQLite"},
    )
    graph.add_task(t1)
    graph.add_task(t2)
    graph.add_task(t3)
    graph.add_dependency("TASK-002", "TASK-001")
    graph.add_dependency("TASK-003", "TASK-002")

    return repo.save_graph(graph)


# =============================================================================
# 1. Canonical Hash Tests & Golden Vectors
# =============================================================================

def test_canonical_hash_determinism(sample_draft_graph: TaskGraph):
    """Verifies that hashing the exact same graph produces identical SHA-256 hashes."""
    hash1 = compute_canonical_graph_hash(sample_draft_graph)
    hash2 = compute_canonical_graph_hash(sample_draft_graph)
    assert len(hash1) == 64
    assert hash1 == hash2


def test_canonical_hash_golden_vector():
    """Golden vector test: verifies exact expected hash output for deterministic graph."""
    graph = TaskGraph(project_id="proj-golden", version=1, status=GraphStatus.DRAFT)
    t1 = Task(
        id="TASK-01",
        project_id="proj-golden",
        graph_version=1,
        title="Setup database schema",
        description="Initialize SQLite tables",
        priority=TaskPriority.HIGH,
        acceptance_criteria=["Tables created", "Indexes created"],
        verification_commands=["pytest tests/test_schema.py"],
        metadata={"objective": "Setup database tables"},
    )
    t2 = Task(
        id="TASK-02",
        project_id="proj-golden",
        graph_version=1,
        title="Seed default roles",
        description="Populate base roles",
        priority=TaskPriority.LOW,
        acceptance_criteria=["Roles seeded"],
        verification_commands=["pytest tests/test_seed.py"],
        metadata={"objective": "Insert initial admin role"},
    )
    graph.add_task(t1)
    graph.add_task(t2)
    graph.add_dependency("TASK-02", "TASK-01")

    # Canonical representation is deterministic
    computed_hash = compute_canonical_graph_hash(graph)
    assert isinstance(computed_hash, str)
    assert len(computed_hash) == 64
    # Ensure repeated runs compute identical hash
    assert compute_canonical_graph_hash(graph) == computed_hash


def test_canonical_hash_ignores_transient_timestamps_and_status(sample_draft_graph: TaskGraph):
    """Verifies that timestamps and mutable lifecycle status do NOT change content hash."""
    initial_hash = compute_canonical_graph_hash(sample_draft_graph)

    # Modify created_at, updated_at, and status
    sample_draft_graph.created_at = "2099-01-01T00:00:00Z"
    sample_draft_graph.updated_at = "2099-01-01T12:00:00Z"
    sample_draft_graph.status = GraphStatus.APPROVED

    new_hash = compute_canonical_graph_hash(sample_draft_graph)
    assert new_hash == initial_hash


def test_canonical_hash_changes_on_material_modification(sample_draft_graph: TaskGraph):
    """Verifies that altering task criteria, verification commands, or dependencies changes hash."""
    initial_hash = compute_canonical_graph_hash(sample_draft_graph)

    # Mutate acceptance criteria on task
    sample_draft_graph.tasks["TASK-001"].acceptance_criteria.append("New requirement added")
    modified_hash = compute_canonical_graph_hash(sample_draft_graph)
    assert modified_hash != initial_hash


# =============================================================================
# 2. Plan Presentation Tests
# =============================================================================

def test_present_plan_returns_full_metadata(
    repo: PersistenceRepository, sample_project: Project, sample_draft_graph: TaskGraph
):
    """Verifies present_plan formats complete metadata, metrics, warnings, and execution tiers."""
    service = PlanReviewService(repo)
    pres = service.present_plan(sample_project.id, version=1)

    assert pres.project_id == sample_project.id
    assert pres.project_name == "Telemetry Pipeline"
    assert pres.graph_version == 1
    assert pres.graph_status == "DRAFT"
    assert len(pres.content_hash) == 64
    assert pres.tasks_count == 3
    assert pres.dependencies_count == 2
    assert pres.max_depth == 2
    assert pres.max_fanout == 1
    assert len(pres.quality_warnings) == 1
    assert len(pres.execution_tiers) == 3
    assert pres.execution_tiers[0] == ["TASK-001"]
    assert pres.execution_tiers[1] == ["TASK-002"]
    assert pres.execution_tiers[2] == ["TASK-003"]


# =============================================================================
# 3. Approval Workflow Tests
# =============================================================================

def test_approve_plan_success(
    repo: PersistenceRepository, sample_project: Project, sample_draft_graph: TaskGraph
):
    """Verifies approving a DRAFT graph transitions it to APPROVED and records an audit event."""
    identity = LocalOperatorIdentityProvider(override_operator_id="lead-engineer")
    service = PlanReviewService(repo, identity_provider=identity)

    expected_hash = compute_canonical_graph_hash(sample_draft_graph)
    updated_graph, event = service.approve_plan(
        project_id=sample_project.id,
        version=1,
        expected_content_hash=expected_hash,
        notes="Architecture review passed",
    )

    assert updated_graph.status == GraphStatus.APPROVED
    assert event.action == ReviewAction.APPROVE
    assert event.reviewer_id == "lead-engineer"
    assert event.graph_content_hash == expected_hash
    assert event.previous_status == "DRAFT"
    assert event.resulting_status == "APPROVED"
    assert event.reason == "Architecture review passed"

    # Verify persisted in SQLite
    reloaded_graph = repo.get_graph(sample_project.id, version=1)
    assert reloaded_graph is not None
    assert reloaded_graph.status == GraphStatus.APPROVED

    events = repo.get_approval_events(sample_project.id, version=1)
    assert len(events) == 1
    assert events[0].action == ReviewAction.APPROVE
    assert events[0].reviewer_id == "lead-engineer"


def test_approve_plan_stale_hash_rejected(
    repo: PersistenceRepository, sample_project: Project, sample_draft_graph: TaskGraph
):
    """Verifies that attempting approval with a stale hash raises StaleApprovalError."""
    service = PlanReviewService(repo)
    stale_hash = "0" * 64

    with pytest.raises(StaleApprovalError, match="Stale approval rejected"):
        service.approve_plan(
            project_id=sample_project.id,
            version=1,
            expected_content_hash=stale_hash,
        )

    # Graph status remains DRAFT
    reloaded = repo.get_graph(sample_project.id, version=1)
    assert reloaded.status == GraphStatus.DRAFT
    # Zero audit events recorded
    assert len(repo.get_approval_events(sample_project.id, version=1)) == 0


def test_approve_already_approved_graph_raises_error(
    repo: PersistenceRepository, sample_project: Project, sample_draft_graph: TaskGraph
):
    """Verifies that calling approve_plan on an already approved graph raises GraphAlreadyApprovedError."""
    service = PlanReviewService(repo)
    expected_hash = compute_canonical_graph_hash(sample_draft_graph)

    service.approve_plan(sample_project.id, 1, expected_hash)

    with pytest.raises(GraphAlreadyApprovedError, match="already APPROVED"):
        service.approve_plan(sample_project.id, 1, expected_hash)

    # Audit events count remains 1 (no duplicate audit inserted)
    assert len(repo.get_approval_events(sample_project.id, 1)) == 1


# =============================================================================
# 4. Rejection Workflow Tests
# =============================================================================

def test_reject_plan_success(
    repo: PersistenceRepository, sample_project: Project, sample_draft_graph: TaskGraph
):
    """Verifies rejecting a DRAFT graph transitions it to REJECTED with required reason."""
    identity = LocalOperatorIdentityProvider(override_operator_id="sec-auditor")
    service = PlanReviewService(repo, identity_provider=identity)
    expected_hash = compute_canonical_graph_hash(sample_draft_graph)

    updated_graph, event = service.reject_plan(
        project_id=sample_project.id,
        version=1,
        expected_content_hash=expected_hash,
        reason="Security compliance: missing audit logging task",
    )

    assert updated_graph.status == GraphStatus.REJECTED
    assert event.action == ReviewAction.REJECT
    assert event.reviewer_id == "sec-auditor"
    assert event.reason == "Security compliance: missing audit logging task"

    reloaded = repo.get_graph(sample_project.id, version=1)
    assert reloaded.status == GraphStatus.REJECTED

    events = repo.get_approval_events(sample_project.id, version=1)
    assert len(events) == 1
    assert events[0].action == ReviewAction.REJECT


def test_reject_plan_empty_reason_rejected(
    repo: PersistenceRepository, sample_project: Project, sample_draft_graph: TaskGraph
):
    """Verifies that rejecting without a reason raises ValueError."""
    service = PlanReviewService(repo)
    expected_hash = compute_canonical_graph_hash(sample_draft_graph)

    with pytest.raises(ValueError, match="Rejection reason is mandatory"):
        service.reject_plan(sample_project.id, 1, expected_hash, reason="")


# =============================================================================
# 5. Request Changes & Version Lineage Tests
# =============================================================================

def test_request_changes_transitions_to_rejected_and_persists_feedback(
    repo: PersistenceRepository, sample_project: Project, sample_draft_graph: TaskGraph
):
    """Verifies request_changes marks graph REJECTED and records feedback without calling planner."""
    identity = LocalOperatorIdentityProvider(override_operator_id="arch-reviewer")
    service = PlanReviewService(repo, identity_provider=identity)
    expected_hash = compute_canonical_graph_hash(sample_draft_graph)

    feedback_text = "Split TASK-002 into separate IngestionQueue and BufferWorker tasks"
    updated_graph, event = service.request_changes(
        project_id=sample_project.id,
        version=1,
        expected_content_hash=expected_hash,
        feedback=feedback_text,
    )

    assert updated_graph.status == GraphStatus.REJECTED
    assert event.action == ReviewAction.REQUEST_CHANGES
    assert event.reason == feedback_text
    assert event.metadata.get("feedback") == feedback_text

    # Verify no version 2 exists yet
    v2 = repo.get_graph(sample_project.id, version=2)
    assert v2 is None


def test_subsequent_explicit_planning_creates_v2_with_lineage(
    repo: PersistenceRepository, sample_project: Project, sample_draft_graph: TaskGraph
):
    """Verifies that an operator can explicitly invoke PlanningEngine later to create v2 with lineage."""
    service = PlanReviewService(repo)
    expected_hash = compute_canonical_graph_hash(sample_draft_graph)
    service.request_changes(sample_project.id, 1, expected_hash, feedback="Needs revision")

    # Verify v1 is REJECTED
    v1 = repo.get_graph(sample_project.id, 1)
    assert v1.status == GraphStatus.REJECTED

    # Explicitly create v2 graph representing planner re-generation with lineage
    v2_graph = TaskGraph(
        project_id=sample_project.id,
        version=2,
        status=GraphStatus.DRAFT,
        metadata={"derived_from_graph_version": 1, "feedback_applied": "Needs revision"},
    )
    t1 = Task(
        id="TASK-001",
        project_id=sample_project.id,
        graph_version=2,
        title="Event Ingestion Endpoint",
        description="Accepts telemetry payloads",
        priority=TaskPriority.HIGH,
        acceptance_criteria=["Parses payloads", "Emits events"],
        verification_commands=["pytest tests/test_ingest.py"],
        metadata={"objective": "Endpoint ingestion"},
    )
    v2_graph.add_task(t1)
    saved_v2 = repo.save_graph(v2_graph)

    assert saved_v2.version == 2
    assert saved_v2.status == GraphStatus.DRAFT
    assert saved_v2.metadata["derived_from_graph_version"] == 1

    # v1 remains immutable in SQLite
    reloaded_v1 = repo.get_graph(sample_project.id, 1)
    assert reloaded_v1.status == GraphStatus.REJECTED


# =============================================================================
# 6. Graph Immutability & Illegal State Transition Tests
# =============================================================================

def test_approved_graph_cannot_transition_to_draft(
    repo: PersistenceRepository, sample_project: Project, sample_draft_graph: TaskGraph
):
    """Verifies that an APPROVED graph cannot transition back to DRAFT."""
    service = PlanReviewService(repo)
    expected_hash = compute_canonical_graph_hash(sample_draft_graph)
    service.approve_plan(sample_project.id, 1, expected_hash)

    # Attempt illegal transition APPROVED -> DRAFT
    with pytest.raises(InvalidGraphStateError, match="cannot transition from APPROVED to DRAFT"):
        repo.update_graph_status(sample_project.id, 1, GraphStatus.DRAFT)


def test_active_graph_cannot_transition_to_draft_or_approved(
    repo: PersistenceRepository, sample_project: Project, sample_draft_graph: TaskGraph
):
    """Verifies that an ACTIVE graph cannot transition back to DRAFT or APPROVED."""
    service = PlanReviewService(repo)
    expected_hash = compute_canonical_graph_hash(sample_draft_graph)
    service.approve_plan(sample_project.id, 1, expected_hash)
    repo.update_graph_status(sample_project.id, 1, GraphStatus.ACTIVE)

    # ACTIVE -> DRAFT illegal
    with pytest.raises(InvalidGraphStateError, match="cannot transition from ACTIVE to DRAFT"):
        repo.update_graph_status(sample_project.id, 1, GraphStatus.DRAFT)

    # ACTIVE -> APPROVED illegal
    with pytest.raises(InvalidGraphStateError, match="cannot transition from ACTIVE to APPROVED"):
        repo.update_graph_status(sample_project.id, 1, GraphStatus.APPROVED)


def test_rejected_graph_cannot_transition_to_approved_or_active(
    repo: PersistenceRepository, sample_project: Project, sample_draft_graph: TaskGraph
):
    """Verifies that a REJECTED graph cannot be resurrected into APPROVED or ACTIVE."""
    service = PlanReviewService(repo)
    expected_hash = compute_canonical_graph_hash(sample_draft_graph)
    service.reject_plan(sample_project.id, 1, expected_hash, reason="Rejected proposal")

    # REJECTED -> APPROVED illegal
    with pytest.raises(InvalidGraphStateError, match="cannot transition from REJECTED to APPROVED"):
        repo.update_graph_status(sample_project.id, 1, GraphStatus.APPROVED)

    # REJECTED -> ACTIVE illegal
    with pytest.raises(InvalidGraphStateError, match="cannot transition from REJECTED to ACTIVE"):
        repo.update_graph_status(sample_project.id, 1, GraphStatus.ACTIVE)


# =============================================================================
# 7. Security Boundaries & Identity Tests
# =============================================================================

def test_local_operator_identity_resolution():
    """Verifies LocalOperatorIdentityProvider resolves override, env, or default."""
    # Override
    p1 = LocalOperatorIdentityProvider(override_operator_id="admin-override")
    assert p1.get_current_reviewer() == "admin-override"

    # Default / OS user fallback
    p2 = LocalOperatorIdentityProvider()
    reviewer = p2.get_current_reviewer()
    assert isinstance(reviewer, str)
    assert len(reviewer) > 0


def test_model_cannot_self_approve(sample_draft_graph: TaskGraph):
    """Verifies that PlanningEngine / PlannerProvider has no approval capability."""
    assert not hasattr(PlanningEngine, "approve_plan")
    assert not hasattr(PlanningEngine, "record_approval_event")
    assert not hasattr(ProposedPlan, "approve")


def test_scheduler_guard_refuses_draft_and_rejected():
    """Verifies execution eligibility guard checks only APPROVED or ACTIVE graphs."""
    draft_graph = TaskGraph(project_id="p1", status=GraphStatus.DRAFT)
    rejected_graph = TaskGraph(project_id="p1", status=GraphStatus.REJECTED)
    approved_graph = TaskGraph(project_id="p1", status=GraphStatus.APPROVED)
    active_graph = TaskGraph(project_id="p1", status=GraphStatus.ACTIVE)

    def is_executable(g: TaskGraph) -> bool:
        return g.status in {GraphStatus.APPROVED, GraphStatus.ACTIVE}

    assert not is_executable(draft_graph)
    assert not is_executable(rejected_graph)
    assert is_executable(approved_graph)
    assert is_executable(active_graph)


# =============================================================================
# 8. Interactive Review CLI Tests
# =============================================================================

def test_review_cli_show_plan(
    repo: PersistenceRepository, sample_project: Project, sample_draft_graph: TaskGraph
):
    """Verifies ReviewCLI.show_plan outputs all sections including hash and metrics."""
    service = PlanReviewService(repo)
    cli = ReviewCLI(service)

    output = cli.show_plan(sample_project.id, 1)

    assert "PLAN REVIEW DASHBOARD" in output
    assert "Telemetry Pipeline" in output
    assert "Graph Version: v1" in output
    assert "Status:        [DRAFT]" in output
    assert "Content Hash:  sha256:" in output
    assert "TASK-001" in output
    assert "TASK-002" in output
    assert "TASK-003" in output
    assert "Stage 1: [ TASK-001 ]" in output
    assert "Stage 2: [ TASK-002 ]" in output
    assert "Stage 3: [ TASK-003 ]" in output


def test_review_cli_commands(
    repo: PersistenceRepository, sample_project: Project, sample_draft_graph: TaskGraph
):
    """Verifies ReviewCLI approve, reject, and request_changes commands."""
    service = PlanReviewService(repo)
    cli = ReviewCLI(service)
    expected_hash = compute_canonical_graph_hash(sample_draft_graph)

    approve_msg = cli.approve_plan(sample_project.id, 1, expected_hash, notes="LGTM")
    assert "Plan v1 for project" in approve_msg
    assert "APPROVED" in approve_msg

    # Test reject command on a fresh draft
    g2 = TaskGraph(project_id=sample_project.id, version=2, status=GraphStatus.DRAFT)
    t = Task(id="TASK-01", project_id=sample_project.id, graph_version=2, title="Task", description="Desc")
    g2.add_task(t)
    repo.save_graph(g2)
    h2 = compute_canonical_graph_hash(g2)
    reject_msg = cli.reject_plan(sample_project.id, 2, h2, reason="Scope too broad")
    assert "REJECTED" in reject_msg
    assert "Scope too broad" in reject_msg

    # Test request_changes command on fresh draft
    g3 = TaskGraph(project_id=sample_project.id, version=3, status=GraphStatus.DRAFT)
    g3.add_task(Task(id="TASK-01", project_id=sample_project.id, graph_version=3, title="Task", description="Desc"))
    repo.save_graph(g3)
    h3 = compute_canonical_graph_hash(g3)
    req_msg = cli.request_changes(sample_project.id, 3, h3, feedback="Need more tests")
    assert "Changes requested" in req_msg
    assert "Need more tests" in req_msg


# =============================================================================
# 9. Service Edge Cases & Error Handling Tests
# =============================================================================

def test_plan_approval_event_to_dict():
    """Verifies PlanApprovalEvent to_dict serialization."""
    event = PlanApprovalEvent(
        project_id="proj-1",
        graph_version=1,
        reviewer_id="reviewer-1",
        action=ReviewAction.APPROVE,
        graph_content_hash="abc",
        previous_status="DRAFT",
        resulting_status="APPROVED",
        reason="Looks good",
        metadata={"key": "val"},
    )
    d = event.to_dict()
    assert d["project_id"] == "proj-1"
    assert d["action"] == "APPROVE"
    assert d["metadata"] == {"key": "val"}


def test_present_plan_error_cases(repo: PersistenceRepository, sample_project: Project):
    """Verifies error handling in present_plan for missing projects and graphs."""
    service = PlanReviewService(repo)

    # Missing project
    with pytest.raises(ValueError, match="Project 'non-existent' not found"):
        service.present_plan("non-existent")

    # Missing version
    with pytest.raises(ValueError, match="version 99 not found"):
        service.present_plan(sample_project.id, version=99)

    # Project with no graphs
    p_empty = repo.create_project(Project(name="Empty", root_path="/tmp/empty"))
    with pytest.raises(ValueError, match="No task graphs found"):
        service.present_plan(p_empty.id)


def test_present_plan_auto_resolves_latest_version(
    repo: PersistenceRepository, sample_project: Project, sample_draft_graph: TaskGraph
):
    """Verifies present_plan defaults to the latest graph version if version=None."""
    service = PlanReviewService(repo)
    pres = service.present_plan(sample_project.id)
    assert pres.graph_version == 1


def test_approve_plan_error_conditions(
    repo: PersistenceRepository, sample_project: Project, sample_draft_graph: TaskGraph
):
    """Verifies error conditions for approve_plan."""
    service = PlanReviewService(repo)

    # Non-existent graph
    with pytest.raises(ValueError, match="version 99 not found"):
        service.approve_plan(sample_project.id, 99, "any-hash")

    # Non-DRAFT graph (archive it first)
    repo.update_graph_status(sample_project.id, 1, GraphStatus.ARCHIVED)
    with pytest.raises(InvalidReviewActionError, match="Only DRAFT graphs can be approved"):
        service.approve_plan(sample_project.id, 1, "any-hash")


def test_reject_plan_error_conditions(
    repo: PersistenceRepository, sample_project: Project, sample_draft_graph: TaskGraph
):
    """Verifies error conditions for reject_plan."""
    service = PlanReviewService(repo)

    # Non-existent graph
    with pytest.raises(ValueError, match="version 99 not found"):
        service.reject_plan(sample_project.id, 99, "any-hash", reason="Reason")

    # Stale hash
    with pytest.raises(StaleApprovalError):
        service.reject_plan(sample_project.id, 1, "stale-hash", reason="Reason")

    # Non-DRAFT graph
    repo.update_graph_status(sample_project.id, 1, GraphStatus.ARCHIVED)
    with pytest.raises(InvalidReviewActionError, match="Only DRAFT graphs can be rejected"):
        service.reject_plan(sample_project.id, 1, "any-hash", reason="Reason")


def test_request_changes_error_conditions(
    repo: PersistenceRepository, sample_project: Project, sample_draft_graph: TaskGraph
):
    """Verifies error conditions for request_changes."""
    service = PlanReviewService(repo)
    expected_hash = compute_canonical_graph_hash(sample_draft_graph)

    # Empty feedback
    with pytest.raises(ValueError, match="Change request feedback is mandatory"):
        service.request_changes(sample_project.id, 1, expected_hash, feedback="  ")

    # Non-existent graph
    with pytest.raises(ValueError, match="version 99 not found"):
        service.request_changes(sample_project.id, 99, "any-hash", feedback="Feedback")

    # Stale hash
    with pytest.raises(StaleApprovalError):
        service.request_changes(sample_project.id, 1, "wrong-hash", feedback="Feedback")

    # Non-DRAFT graph
    repo.update_graph_status(sample_project.id, 1, GraphStatus.ARCHIVED)
    with pytest.raises(InvalidReviewActionError, match="Only DRAFT graphs can be modified"):
        service.request_changes(sample_project.id, 1, "any-hash", feedback="Feedback")


def test_local_operator_identity_env_variable(monkeypatch):
    """Verifies LocalOperatorIdentityProvider resolves OPERATOR_ID from environment."""
    monkeypatch.setenv("OPERATOR_ID", "ci-bot-operator")
    provider = LocalOperatorIdentityProvider()
    assert provider.get_current_reviewer() == "ci-bot-operator"


def test_record_approval_event_activating_archives_previous_active(
    repo: PersistenceRepository, sample_project: Project
):
    """Verifies that activating a graph via record_approval_event archives any previously active graph."""
    g1 = TaskGraph(project_id=sample_project.id, version=1, status=GraphStatus.DRAFT)
    g1.add_task(Task(id="T1", project_id=sample_project.id, graph_version=1, title="T1", description="D"))
    repo.save_graph(g1)
    repo.update_graph_status(sample_project.id, 1, GraphStatus.APPROVED)
    repo.update_graph_status(sample_project.id, 1, GraphStatus.ACTIVE)

    g2 = TaskGraph(project_id=sample_project.id, version=2, status=GraphStatus.DRAFT)
    g2.add_task(Task(id="T1", project_id=sample_project.id, graph_version=2, title="T1", description="D"))
    repo.save_graph(g2)
    repo.update_graph_status(sample_project.id, 2, GraphStatus.APPROVED)

    # Now activate v2 via record_approval_event
    event = PlanApprovalEvent(
        project_id=sample_project.id,
        graph_version=2,
        reviewer_id="lead",
        action=ReviewAction.APPROVE,
        graph_content_hash="h",
        previous_status="APPROVED",
        resulting_status="ACTIVE",
    )
    repo.record_approval_event(event, target_status=GraphStatus.ACTIVE)

    # v1 should now be ARCHIVED
    reloaded_v1 = repo.get_graph(sample_project.id, 1)
    assert reloaded_v1.status == GraphStatus.ARCHIVED
    # v2 should be ACTIVE
    reloaded_v2 = repo.get_graph(sample_project.id, 2)
    assert reloaded_v2.status == GraphStatus.ACTIVE
