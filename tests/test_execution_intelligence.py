"""Comprehensive test suite for Phase 4 TASK-4.4 Execution Intelligence, Optimization & Evidence-Grounded Adaptation."""

import pytest
from src.diagnostics.models import FailureClass, FailureRecord, RemediationStatus
from src.economics.models import MetricOrigin, ModelInvocationRecord
from src.intelligence.analyzer import ExecutionIntelligenceEngine
from src.intelligence.models import (
    EvidenceConfidence,
    ExecutionIntelligenceReport,
    OptimizationRecommendation,
)
from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository
from src.project.models import Project
from src.routing.models import TaskCategory
from src.tasks.graph import TaskGraph
from src.tasks.models import Task, TaskStatus


@pytest.fixture
def temp_db(tmp_path):
    db_path = str(tmp_path / "test_intelligence.db")
    db = DatabaseManager(db_path=db_path)
    yield db
    db.close()


@pytest.fixture
def repo(temp_db):
    return PersistenceRepository(temp_db)


@pytest.fixture
def setup_intelligence_project(repo):
    p = Project(name="Intelligence Project", root_path="/tmp/intel", specification="Test analytics")
    repo.create_project(p)

    g = TaskGraph(project_id=p.id, version=1)
    repo.create_graph(g)

    engine = ExecutionIntelligenceEngine(repository=repo)
    return p, g, engine


def test_insufficient_evidence_threshold_enforced(repo, setup_intelligence_project):
    p, g, engine = setup_intelligence_project

    # Create only 1 task in CODE_GENERATION (below min_observations = 3)
    t = Task(
        id="TASK-1",
        project_id=p.id,
        graph_version=1,
        title="Quicksort",
        status=TaskStatus.COMPLETED,
        metadata={"category": TaskCategory.CODE_GENERATION.value},
    )
    repo.create_task(t)

    report = engine.analyze_project(project_id=p.id, graph_version=1, min_observations=3)
    assert report.project_id == p.id
    assert len(report.recommendations) == 1

    rec = report.recommendations[0]
    assert rec.task_category == TaskCategory.CODE_GENERATION.value
    assert rec.confidence == EvidenceConfidence.INSUFFICIENT_EVIDENCE
    assert "MINIMUM_OBSERVATION_THRESHOLD_NOT_MET" in rec.constraints


def test_historical_invocations_and_provider_stats_computed(repo, setup_intelligence_project):
    p, g, engine = setup_intelligence_project

    # Create 3 invocations for antigravity/primary-sdk
    for i in range(3):
        inv = ModelInvocationRecord(
            project_id=p.id,
            graph_version=1,
            run_id="RUN-1",
            provider="antigravity",
            model="primary-sdk",
            category=TaskCategory.CODE_GENERATION.value,
            input_tokens=100 * (i + 1),
            output_tokens=50 * (i + 1),
            estimated_cost_usd=0.01 * (i + 1),
            actual_cost_usd=0.009 * (i + 1),
            latency_ms=100.0 * (i + 1),
            metric_origin=MetricOrigin.PROVIDER_REPORTED,
        )
        repo.create_model_invocation(inv)

    report = engine.analyze_project(project_id=p.id, graph_version=1)
    assert report.total_model_invocations == 3
    assert report.total_tokens == (100 + 200 + 300) + (50 + 100 + 150)
    assert report.total_spend_usd == pytest.approx(0.06, 0.0001)

    stats = report.provider_stats["antigravity/primary-sdk"]
    assert stats.total_invocations == 3
    assert stats.provider_success_rate == 1.0
    assert stats.avg_latency_ms == pytest.approx(200.0, 0.01)
    assert stats.estimated_cost_usd == pytest.approx(0.06, 0.0001)
    assert stats.actual_cost_usd == pytest.approx(0.054, 0.0001)
    assert stats.metric_origin_counts["PROVIDER_REPORTED"] == 3


def test_failure_classes_separated_from_provider_failures(repo, setup_intelligence_project):
    p, g, engine = setup_intelligence_project

    # 4 tasks in LOG_COMPRESSION
    for i in range(4):
        t = Task(
            id=f"TASK-LOG-{i}",
            project_id=p.id,
            graph_version=1,
            title=f"Log task {i}",
            status=TaskStatus.COMPLETED if i < 2 else TaskStatus.FAILED,
            attempt_count=2 if i == 1 else 1,
            metadata={"category": TaskCategory.LOG_COMPRESSION.value},
        )
        repo.create_task(t)

    # 1 Verification Failure (Class A)
    f1 = FailureRecord(
        project_id=p.id,
        graph_version=1,
        task_id="TASK-LOG-2",
        failure_class=FailureClass.CLASS_A_REPAIRABLE,
        remediation_status=RemediationStatus.REPAIRED,
    )
    # 1 Infrastructure Failure (Class D)
    f2 = FailureRecord(
        project_id=p.id,
        graph_version=1,
        task_id="TASK-LOG-3",
        failure_class=FailureClass.CLASS_D_INFRASTRUCTURE,
        remediation_status=RemediationStatus.UNRESOLVED,
    )
    repo.create_failure_record(f1)
    repo.create_failure_record(f2)

    report = engine.analyze_project(project_id=p.id, graph_version=1, min_observations=3)
    cat_stats = report.category_stats[TaskCategory.LOG_COMPRESSION.value]

    assert cat_stats.total_tasks == 4
    assert cat_stats.completed_tasks == 2
    assert cat_stats.task_success_rate == 0.50
    assert cat_stats.verification_failure_count == 1
    assert cat_stats.infrastructure_failure_count == 1
    assert cat_stats.repair_attempts == 2
    assert cat_stats.repair_successes == 1
    assert cat_stats.repair_success_rate == 0.50


def test_high_risk_routing_never_downgraded_by_recommendations(repo, setup_intelligence_project):
    p, g, engine = setup_intelligence_project

    # 5 tasks in ARCHITECTURE_DESIGN (High Risk)
    for i in range(5):
        t = Task(
            id=f"TASK-ARCH-{i}",
            project_id=p.id,
            graph_version=1,
            title=f"Arch task {i}",
            status=TaskStatus.COMPLETED,
            metadata={"category": TaskCategory.ARCHITECTURE_DESIGN.value},
        )
        repo.create_task(t)

    report = engine.analyze_project(project_id=p.id, graph_version=1, min_observations=3)
    rec = report.recommendations[0]

    assert rec.task_category == TaskCategory.ARCHITECTURE_DESIGN.value
    assert rec.risk_level == "HIGH_RISK"
    assert rec.proposed_provider is None  # Must NOT propose auxiliary or alternate provider
    assert rec.proposed_model is None
    assert "HIGH_RISK_LOCKED_TO_PRIMARY_RUNTIME" in rec.constraints
    assert "NON_DOWNGRADE_MANDATE" in rec.constraints
    assert rec.is_advisory_only is True


def test_low_risk_advisory_recommendation_on_high_failure_rate(repo, setup_intelligence_project):
    p, g, engine = setup_intelligence_project

    # 5 tasks in EXTRACTION_SUMMARY (Low Risk) with low success rate (20%)
    for i in range(5):
        t = Task(
            id=f"TASK-EXT-{i}",
            project_id=p.id,
            graph_version=1,
            title=f"Extract task {i}",
            status=TaskStatus.COMPLETED if i == 0 else TaskStatus.FAILED,
            metadata={"category": TaskCategory.EXTRACTION_SUMMARY.value},
        )
        repo.create_task(t)

    report = engine.analyze_project(project_id=p.id, graph_version=1, min_observations=3)
    rec = report.recommendations[0]

    assert rec.task_category == TaskCategory.EXTRACTION_SUMMARY.value
    assert rec.risk_level == "LOW_RISK"
    assert rec.proposed_provider == "google"
    assert rec.proposed_model == "gemini-1.5-flash"
    assert rec.confidence == EvidenceConfidence.CONFIDENT
    assert rec.is_advisory_only is True
    assert "OPERATOR_APPROVAL_REQUIRED" in rec.constraints


def test_recommendation_and_report_serialization():
    rec = OptimizationRecommendation(
        project_id="P-TEST",
        graph_version=1,
        task_category="LOG_COMPRESSION",
        risk_level="LOW_RISK",
        current_provider="anthropic",
        current_model="claude-3-5-haiku",
        confidence=EvidenceConfidence.CONFIDENT,
    )
    rec_dict = rec.to_dict()
    assert rec_dict["project_id"] == "P-TEST"
    assert rec_dict["confidence"] == "CONFIDENT"
    assert rec_dict["is_advisory_only"] is True

    rep = ExecutionIntelligenceReport(
        project_id="P-TEST",
        graph_version=1,
        recommendations=(rec,),
    )
    rep_dict = rep.to_dict()
    assert rep_dict["project_id"] == "P-TEST"
    assert len(rep_dict["recommendations"]) == 1


def test_retry_and_repair_spend_tracking(repo, setup_intelligence_project):
    p, g, engine = setup_intelligence_project

    t = Task(
        id="TASK-RETRY",
        project_id=p.id,
        graph_version=1,
        title="Retry Task",
        status=TaskStatus.COMPLETED,
        attempt_count=2,
        metadata={"category": TaskCategory.CODE_GENERATION.value},
    )
    repo.create_task(t)

    # Failure record Class A
    f = FailureRecord(
        project_id=p.id,
        graph_version=1,
        task_id="TASK-RETRY",
        failure_class=FailureClass.CLASS_A_REPAIRABLE,
        remediation_status=RemediationStatus.REPAIRED,
    )
    repo.create_failure_record(f)

    # Invocations
    inv = ModelInvocationRecord(
        project_id=p.id,
        graph_version=1,
        task_id="TASK-RETRY",
        run_id="RUN-R",
        provider="antigravity",
        model="primary-sdk",
        category=TaskCategory.CODE_GENERATION.value,
        estimated_cost_usd=0.05,
    )
    repo.create_model_invocation(inv)

    report = engine.analyze_project(project_id=p.id, graph_version=1, min_observations=1)
    assert report.retry_spend_usd == pytest.approx(0.05, 0.0001)
    assert report.repair_spend_usd == pytest.approx(0.05, 0.0001)
    assert report.total_spend_usd == pytest.approx(0.05, 0.0001)

