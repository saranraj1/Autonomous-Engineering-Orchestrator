"""Comprehensive test suite for Phase 4 TASK-4.2 Category-Based Model Routing Engine & Safety Invariants."""

import pytest
import sqlite3
from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository
from src.project.models import Project
from src.tasks.models import Task, TaskPriority
from src.tasks.graph import TaskGraph
from src.routing.models import (
    TaskCategory,
    RiskLevel,
    CATEGORY_RISK_MAP,
    CategoryRule,
    RoutingDecision,
    ProviderHealth,
    get_risk_level_for_category,
    HighRiskDowngradeError,
    UnsafeFallbackError,
    PolicyVersionMismatchError,
    MissingRoutingPolicyError,
    ProviderUnavailableError,
    MissingProviderCapabilityError,
    RoutingInvariantViolationError,
    InvalidRoutingPolicyError,
)
from src.routing.classifier import DeterministicCategoryClassifier
from src.routing.policy import RoutingPolicy, RoutingPolicyRegistry, build_canonical_v1_policy
from src.routing.invariants import RoutingInvariantGuard
from src.routing.router import ModelRouter


@pytest.fixture
def temp_db(tmp_path):
    db_path = str(tmp_path / "test_routing.db")
    db = DatabaseManager(db_path=db_path)
    yield db
    db.close()


@pytest.fixture
def repo(temp_db):
    return PersistenceRepository(temp_db)


@pytest.fixture
def project_setup(repo):
    p = Project(name="Routing Test Project", root_path="/tmp/routing", specification="Build router")
    repo.create_project(p)

    g = TaskGraph(project_id=p.id, version=1)
    repo.create_graph(g)

    t1 = Task(id="TASK-SEC", project_id=p.id, graph_version=1, title="Implement sandbox security confinement", acceptance_criteria=("Sandbox checked",), verification_commands=("pytest",))
    t2 = Task(id="TASK-LOG", project_id=p.id, graph_version=1, title="Compress runtime stderr log stream", acceptance_criteria=("Logs compressed",), verification_commands=("pytest",))
    t3 = Task(id="TASK-DIAG", project_id=p.id, graph_version=1, title="Diagnostic failure analysis on traceback", acceptance_criteria=("Diagnostics extracted",), verification_commands=("pytest",))
    t4 = Task(id="TASK-UNK", project_id=p.id, graph_version=1, title="XYZ random arbitrary action", acceptance_criteria=("Done",), verification_commands=("pytest",))
    repo.create_task(t1)
    repo.create_task(t2)
    repo.create_task(t3)
    repo.create_task(t4)

    return p, g, [t1, t2, t3, t4]


# -----------------------------------------------------------------------------
# 1. Deterministic Category Classification & Risk Mapping Tests
# -----------------------------------------------------------------------------

def test_deterministic_classification_canonical_categories():
    classifier = DeterministicCategoryClassifier()

    cases = [
        ("Implement secret redaction and sandbox boundary", TaskCategory.SECURITY_DECISION),
        ("Apply sqlite table migration and schema DDL", TaskCategory.DATABASE_MIGRATION),
        ("Design architecture topology and system design doc", TaskCategory.ARCHITECTURE_DESIGN),
        ("Run pytest verification suite and assert evidence hash", TaskCategory.VERIFICATION_EVIDENCE),
        ("Diagnostic failure analysis and root cause stack trace", TaskCategory.DIAGNOSTIC_ANALYSIS),
        ("Log compression and summarize execution logs", TaskCategory.LOG_COMPRESSION),
        ("Extract summary from documents and parse metadata", TaskCategory.EXTRACTION_SUMMARY),
        ("Implement sorting algorithm function and class module", TaskCategory.CODE_GENERATION),
        ("Do unspecified work with no keywords", TaskCategory.UNKNOWN),
    ]

    for text, expected_cat in cases:
        assert classifier.classify_text(text) == expected_cat


def test_category_risk_mapping_integrity():
    for category in TaskCategory:
        risk = get_risk_level_for_category(category)
        if category in {
            TaskCategory.SECURITY_DECISION,
            TaskCategory.ARCHITECTURE_DESIGN,
            TaskCategory.DATABASE_MIGRATION,
            TaskCategory.CODE_GENERATION,
            TaskCategory.VERIFICATION_EVIDENCE,
            TaskCategory.UNKNOWN,
        }:
            assert risk == RiskLevel.HIGH_RISK
        elif category == TaskCategory.DIAGNOSTIC_ANALYSIS:
            assert risk == RiskLevel.MEDIUM_RISK
        elif category in {TaskCategory.LOG_COMPRESSION, TaskCategory.EXTRACTION_SUMMARY}:
            assert risk == RiskLevel.LOW_RISK


def test_unknown_category_fails_closed():
    classifier = DeterministicCategoryClassifier()
    # Ambiguous or unknown text must classify as UNKNOWN and map to HIGH_RISK
    cat = classifier.classify_text("foobar blabla non matching sentence")
    assert cat == TaskCategory.UNKNOWN
    assert get_risk_level_for_category(cat) == RiskLevel.HIGH_RISK


def test_task_metadata_explicit_category_override():
    classifier = DeterministicCategoryClassifier()
    task = Task(
        id="T1",
        title="Generic title",
        metadata={"category": "SECURITY_DECISION"},
    )
    assert classifier.classify_task(task) == TaskCategory.SECURITY_DECISION


# -----------------------------------------------------------------------------
# 2. Routing Policy & Registry Tests
# -----------------------------------------------------------------------------

def test_canonical_policy_v1_rules():
    registry = RoutingPolicyRegistry()
    policy = registry.get_policy("v1.0.0")
    assert policy.version == "v1.0.0"

    # Verify all 9 canonical categories are covered
    for cat in TaskCategory:
        rule = policy.get_rule(cat)
        assert rule.category == cat
        if rule.risk_level == RiskLevel.HIGH_RISK:
            assert rule.allow_downgrade is False
            assert rule.primary_provider == "antigravity"
            assert rule.fallback_provider is None


def test_missing_policy_version_fails_closed():
    registry = RoutingPolicyRegistry()
    with pytest.raises(MissingRoutingPolicyError):
        registry.get_policy("v99.99.99")


def test_malformed_policy_fails_closed():
    # Attempting to create high-risk rule with allow_downgrade=True must fail closed
    with pytest.raises(InvalidRoutingPolicyError):
        CategoryRule(
            category=TaskCategory.SECURITY_DECISION,
            risk_level=RiskLevel.HIGH_RISK,
            allowed_providers=("antigravity", "anthropic"),
            primary_provider="antigravity",
            primary_model="primary-sdk",
            allow_downgrade=True,  # Prohibited for HIGH_RISK
        )


def test_policy_missing_canonical_category_fails_closed():
    # Policy missing UNKNOWN category rule must fail closed
    rules = {
        TaskCategory.SECURITY_DECISION: CategoryRule(
            category=TaskCategory.SECURITY_DECISION,
            risk_level=RiskLevel.HIGH_RISK,
            allowed_providers=("antigravity",),
            primary_provider="antigravity",
            primary_model="primary-sdk",
        )
    }
    with pytest.raises(InvalidRoutingPolicyError):
        RoutingPolicy(version="v-bad", rules=rules)


# -----------------------------------------------------------------------------
# 3. ModelRouter & Non-Downgrade Invariant Tests
# -----------------------------------------------------------------------------

def test_high_risk_downgrade_blocked(repo, project_setup):
    p, g, tasks = project_setup
    router = ModelRouter(repository=repo)

    # TASK-SEC is SECURITY_DECISION -> HIGH_RISK
    sec_task = tasks[0]
    decision = router.route_task(
        task=sec_task,
        project_id=p.id,
        graph_version=1,
        run_id="RUN-1",
    )
    assert decision.category == TaskCategory.SECURITY_DECISION.value
    assert decision.risk_level == RiskLevel.HIGH_RISK.value
    assert decision.selected_provider == "antigravity"
    assert decision.is_fallback is False

    # Attempting to force an auxiliary downgrade for high-risk decision must be rejected by guard
    guard = RoutingInvariantGuard()
    policy = router.policy_registry.get_policy("v1.0.0")
    bad_decision = RoutingDecision(
        project_id=p.id,
        graph_version=1,
        task_id=sec_task.id,
        run_id="RUN-1",
        category=TaskCategory.SECURITY_DECISION.value,
        risk_level=RiskLevel.HIGH_RISK.value,
        selected_provider="ollama",  # Auxiliary provider attempted for HIGH_RISK
        selected_model="qwen2.5-coder:7b",
        policy_version="v1.0.0",
        is_fallback=True,
    )
    with pytest.raises(MissingProviderCapabilityError):
        guard.validate_decision(bad_decision, policy)


def test_primary_provider_unavailable_fails_closed(repo, project_setup):
    p, g, tasks = project_setup
    router = ModelRouter(repository=repo)

    # Mark primary provider unavailable
    router.set_provider_health(
        provider="antigravity",
        model="primary-sdk",
        is_available=False,
        reason="API connection refused",
    )

    # High-risk task routing must fail closed with ProviderUnavailableError (not silently fallback)
    sec_task = tasks[0]
    with pytest.raises(ProviderUnavailableError):
        router.route_task(
            task=sec_task,
            project_id=p.id,
            graph_version=1,
            run_id="RUN-FAIL",
        )


def test_unsafe_fallback_blocked(repo, project_setup):
    p, g, tasks = project_setup
    router = ModelRouter(repository=repo)
    guard = RoutingInvariantGuard()
    policy = router.policy_registry.get_policy("v1.0.0")

    # Creating a fallback decision for CODE_GENERATION (HIGH_RISK) must be blocked
    unsafe_fallback_decision = RoutingDecision(
        project_id=p.id,
        graph_version=1,
        task_id="T-CODE",
        run_id="RUN-1",
        category=TaskCategory.CODE_GENERATION.value,
        risk_level=RiskLevel.HIGH_RISK.value,
        selected_provider="google",
        selected_model="gemini-1.5-pro",
        policy_version="v1.0.0",
        is_fallback=True,
    )
    with pytest.raises(MissingProviderCapabilityError):
        guard.validate_decision(unsafe_fallback_decision, policy)


def test_policy_version_mismatch_on_resume_fails_closed(repo, project_setup):
    p, g, tasks = project_setup
    router = ModelRouter(repository=repo)

    # When resume requests historical policy version that doesn't exist
    with pytest.raises(MissingRoutingPolicyError):
        router.route_task(
            task=tasks[0],
            project_id=p.id,
            graph_version=1,
            run_id="RUN-RESUME",
            policy_version="v0.9.0-deprecated",
        )


def test_eligible_medium_and_low_risk_routing(repo, project_setup):
    p, g, tasks = project_setup
    router = ModelRouter(repository=repo)

    # Diagnostic task -> MEDIUM_RISK -> routes to anthropic claude-3-5-sonnet
    diag_task = tasks[2]
    diag_decision = router.route_task(
        task=diag_task,
        project_id=p.id,
        graph_version=1,
        run_id="RUN-1",
    )
    assert diag_decision.category == TaskCategory.DIAGNOSTIC_ANALYSIS.value
    assert diag_decision.risk_level == RiskLevel.MEDIUM_RISK.value
    assert diag_decision.selected_provider == "anthropic"
    assert diag_decision.selected_model == "claude-3-5-sonnet"

    # Log compression task -> LOW_RISK -> routes to anthropic claude-3-5-haiku
    log_task = tasks[1]
    log_decision = router.route_task(
        task=log_task,
        project_id=p.id,
        graph_version=1,
        run_id="RUN-1",
    )
    assert log_decision.category == TaskCategory.LOG_COMPRESSION.value
    assert log_decision.risk_level == RiskLevel.LOW_RISK.value
    assert log_decision.selected_provider == "anthropic"
    assert log_decision.selected_model == "claude-3-5-haiku"


def test_safe_fallback_when_explicitly_permitted(repo, project_setup):
    p, g, tasks = project_setup
    router = ModelRouter(repository=repo)

    # Mark anthropic unhealthy
    router.set_provider_health(
        provider="anthropic",
        model="claude-3-5-haiku",
        is_available=False,
        reason="Rate limit exceeded",
    )

    # Log compression is LOW_RISK with allow_downgrade=True -> safely routes to fallback (google gemini-1.5-flash)
    log_task = tasks[1]
    fallback_decision = router.route_task(
        task=log_task,
        project_id=p.id,
        graph_version=1,
        run_id="RUN-FALLBACK",
    )
    assert fallback_decision.is_fallback is True
    assert fallback_decision.selected_provider == "google"
    assert fallback_decision.selected_model == "gemini-1.5-flash"


def test_taskless_run_level_routing_records(repo, project_setup):
    p, g, tasks = project_setup
    router = ModelRouter(repository=repo)

    # System-level routing for extraction summary
    decision = router.route_system_invocation(
        category=TaskCategory.EXTRACTION_SUMMARY,
        project_id=p.id,
        graph_version=1,
        run_id="RUN-SYS",
        task_id=None,
    )
    assert decision.task_id is None
    assert decision.category == TaskCategory.EXTRACTION_SUMMARY.value
    assert decision.risk_level == RiskLevel.LOW_RISK.value

    # Verify persistence
    fetched = repo.get_routing_decision(decision.id)
    assert fetched is not None
    assert fetched.task_id is None
    assert fetched.run_id == "RUN-SYS"


def test_routing_decisions_persistence_and_composite_keys(repo, project_setup):
    p, g, tasks = project_setup
    router = ModelRouter(repository=repo)

    decision = router.route_task(
        task=tasks[0],
        project_id=p.id,
        graph_version=1,
        run_id="RUN-PERSIST",
    )

    # Query by project
    proj_decisions = repo.get_routing_decisions_for_project(p.id)
    assert len(proj_decisions) >= 1
    assert any(d.id == decision.id for d in proj_decisions)

    # Query by composite task
    task_decisions = repo.get_routing_decisions_for_task(p.id, 1, tasks[0].id)
    assert len(task_decisions) == 1
    assert task_decisions[0].id == decision.id

    # Foreign key rejection on invalid composite task reference
    invalid_decision = RoutingDecision(
        project_id=p.id,
        graph_version=1,
        task_id="NON_EXISTENT_TASK_ID",
        run_id="RUN-PERSIST",
        category=TaskCategory.CODE_GENERATION.value,
        risk_level=RiskLevel.HIGH_RISK.value,
        selected_provider="antigravity",
        selected_model="primary-sdk",
    )
    with pytest.raises(sqlite3.IntegrityError):
        repo.create_routing_decision(invalid_decision)


def test_invariant_guard_policy_and_risk_mismatch():
    guard = RoutingInvariantGuard()
    policy = build_canonical_v1_policy()

    # Policy version mismatch
    decision_bad_policy = RoutingDecision(
        category=TaskCategory.CODE_GENERATION.value,
        risk_level=RiskLevel.HIGH_RISK.value,
        selected_provider="antigravity",
        selected_model="primary-sdk",
        policy_version="v0.0.1-mismatch",
    )
    with pytest.raises(PolicyVersionMismatchError):
        guard.validate_decision(decision_bad_policy, policy)

    # Risk level mismatch (e.g. attempting to claim CODE_GENERATION is LOW_RISK)
    decision_bad_risk = RoutingDecision(
        category=TaskCategory.CODE_GENERATION.value,
        risk_level=RiskLevel.LOW_RISK.value,
        selected_provider="antigravity",
        selected_model="primary-sdk",
        policy_version="v1.0.0",
    )
    with pytest.raises(RoutingInvariantViolationError):
        guard.validate_decision(decision_bad_risk, policy)


def test_invariant_guard_high_risk_provider_model_validation():
    guard = RoutingInvariantGuard()
    policy = build_canonical_v1_policy()

    # High risk with non-primary model
    bad_model_decision = RoutingDecision(
        category=TaskCategory.SECURITY_DECISION.value,
        risk_level=RiskLevel.HIGH_RISK.value,
        selected_provider="antigravity",
        selected_model="wrong-model",
        policy_version="v1.0.0",
    )
    with pytest.raises(HighRiskDowngradeError):
        guard.validate_decision(bad_model_decision, policy)


def test_invariant_guard_fallback_validation():
    guard = RoutingInvariantGuard()
    policy = build_canonical_v1_policy()

    # Fallback with wrong fallback provider
    bad_fallback_provider = RoutingDecision(
        category=TaskCategory.LOG_COMPRESSION.value,
        risk_level=RiskLevel.LOW_RISK.value,
        selected_provider="mock",
        selected_model="gemini-1.5-flash",
        policy_version="v1.0.0",
        is_fallback=True,
    )
    with pytest.raises(UnsafeFallbackError):
        guard.validate_decision(bad_fallback_provider, policy)

    # Fallback with wrong fallback model
    bad_fallback_model = RoutingDecision(
        category=TaskCategory.LOG_COMPRESSION.value,
        risk_level=RiskLevel.LOW_RISK.value,
        selected_provider="google",
        selected_model="wrong-fallback-model",
        policy_version="v1.0.0",
        is_fallback=True,
    )
    with pytest.raises(UnsafeFallbackError):
        guard.validate_decision(bad_fallback_model, policy)


def test_classifier_explicit_purpose_and_fields():
    classifier = DeterministicCategoryClassifier()

    # Explicit purpose valid enum string
    assert classifier.classify_task(None, explicit_purpose="SECURITY_DECISION") == TaskCategory.SECURITY_DECISION

    # Explicit purpose text requiring matching
    assert classifier.classify_task(None, explicit_purpose="Run database schema migration") == TaskCategory.DATABASE_MIGRATION

    # Task with description
    t = Task(
        id="T-DESC",
        title="Generic task title",
        description="Write architecture RFC and design topology",
    )
    assert classifier.classify_task(t) == TaskCategory.ARCHITECTURE_DESIGN

    # Task with only acceptance criteria matching
    t_ac = Task(
        id="T-AC",
        title="Generic task title",
        acceptance_criteria=("Verify acceptance test suite passes",),
    )
    assert classifier.classify_task(t_ac) == TaskCategory.VERIFICATION_EVIDENCE


def test_category_rule_and_policy_edge_cases():
    # CategoryRule primary provider not in allowed
    with pytest.raises(InvalidRoutingPolicyError):
        CategoryRule(
            category=TaskCategory.LOG_COMPRESSION,
            risk_level=RiskLevel.LOW_RISK,
            allowed_providers=("anthropic",),
            primary_provider="google",  # not in allowed
            primary_model="gemini-1.5-flash",
        )

    # CategoryRule fallback provider not in allowed
    with pytest.raises(InvalidRoutingPolicyError):
        CategoryRule(
            category=TaskCategory.LOG_COMPRESSION,
            risk_level=RiskLevel.LOW_RISK,
            allowed_providers=("anthropic",),
            primary_provider="anthropic",
            primary_model="claude-3-5-haiku",
            fallback_provider="google",  # not in allowed
            fallback_model="gemini-1.5-flash",
            allow_downgrade=True,
        )

    # Policy with empty version
    with pytest.raises(InvalidRoutingPolicyError):
        RoutingPolicy(version="", rules=build_canonical_v1_policy().rules)


def test_system_invocation_fallback_and_to_dict():
    router = ModelRouter()
    router.set_provider_health(
        provider="anthropic",
        model="claude-3-5-haiku",
        is_available=False,
        reason="Unavailable",
    )

    decision = router.route_system_invocation(
        category="LOG_COMPRESSION",
        project_id="PROJ-1",
        graph_version=1,
        run_id="RUN-SYS-1",
    )
    assert decision.is_fallback is True
    assert decision.selected_provider == "google"

    # Test to_dict serialization
    d_dict = decision.to_dict()
    assert d_dict["category"] == TaskCategory.LOG_COMPRESSION.value
    assert d_dict["is_fallback"] is True
    assert d_dict["selected_provider"] == "google"

