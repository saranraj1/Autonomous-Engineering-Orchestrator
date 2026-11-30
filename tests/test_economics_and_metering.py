"""Comprehensive test suite for Phase 4 TASK-4.1 Execution Economics, Token Metering & Cost Ledger."""

import os
import pytest
import sqlite3
import tempfile
from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository
from src.persistence.migrations import apply_migrations, MIGRATIONS
from src.project.models import Project
from src.tasks.models import Task, TaskStatus, TaskPriority
from src.tasks.graph import TaskGraph
from src.budgets.models import ExecutionBudget
from src.verification.models import VerificationResult, VerificationStatus
from src.diagnostics.models import FailureRecord, FailureClass
from src.economics.models import (
    MetricOrigin,
    BudgetReservationStatus,
    PricingSchedule,
    TokenUsage,
    ReservationTicket,
    ModelInvocationRecord,
    BudgetLimitMutationRecord,
    ReservationReconciliationRecord,
    UnboundedPricingError,
    InsufficientBudgetError,
    InvalidReservationStateError,
    ImmutableEvidenceViolationError,
    UnauthorizedBudgetMutationError,
    TasklessInvocationPurposeError,
)
from src.economics.pricing import PricingRegistry
from src.economics.meter import UsageMeter
from src.economics.budget_guard import BudgetGuard


@pytest.fixture
def temp_db(tmp_path):
    db_path = str(tmp_path / "test_econ.db")
    db = DatabaseManager(db_path=db_path)
    yield db
    db.close()


@pytest.fixture
def repo(temp_db):
    return PersistenceRepository(temp_db)


@pytest.fixture
def project_setup(repo):
    p = Project(name="Economics Test Project", root_path="/tmp/econ", specification="Build economics ledger")
    repo.create_project(p)

    g = TaskGraph(project_id=p.id, version=1)
    repo.create_graph(g)

    t1 = Task(id="TASK-1", project_id=p.id, graph_version=1, title="Task 1", acceptance_criteria=("AC1",), verification_commands=("pytest",))
    t2 = Task(id="TASK-2", project_id=p.id, graph_version=1, title="Task 2", acceptance_criteria=("AC2",), verification_commands=("pytest",))
    repo.create_task(t1)
    repo.create_task(t2)

    b = ExecutionBudget(project_id=p.id, max_model_spend_usd=10.0, max_tokens_total=1000000)
    repo.create_budget(b)

    return p, g, [t1, t2]


# -----------------------------------------------------------------------------
# 1. Migration & Schema Tests
# -----------------------------------------------------------------------------

def test_migration_v7_applies_cleanly(temp_db):
    conn = temp_db.get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name;")
        tables = {row[0] for row in cur.fetchall()}
        assert "model_invocations" in tables
        assert "routing_decisions" in tables
        assert "budget_reservations" in tables
        assert "budget_limit_mutations" in tables
        assert "reservation_reconciliations" in tables

        # Migration 7 must be recorded as applied
        cur.execute("SELECT COUNT(*) FROM schema_versions WHERE version = 7;")
        assert cur.fetchone()[0] == 1

        # Latest schema version must match the highest registered migration
        cur.execute("SELECT version FROM schema_versions ORDER BY version DESC LIMIT 1;")
        assert cur.fetchone()[0] == max(m[0] for m in MIGRATIONS)
    finally:
        conn.close()


def test_migration_v7_is_idempotent(temp_db):
    conn = temp_db.get_connection()
    try:
        # Applying migrations again must be clean without duplicate errors
        apply_migrations(conn)
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM schema_versions WHERE version = 7;")
        assert cur.fetchone()[0] == 1
    finally:
        conn.close()


def test_composite_foreign_keys_are_enforced(repo, project_setup):
    p, g, tasks = project_setup

    # Valid task-scoped invocation
    inv = ModelInvocationRecord(
        project_id=p.id,
        graph_version=1,
        task_id=tasks[0].id,
        run_id="RUN-1",
        provider="anthropic",
        model="claude-3-5-sonnet",
        category="CODE_GENERATION",
        input_tokens=100,
        output_tokens=50,
        estimated_cost_usd=0.001,
        latency_ms=250.0,
        pricing_schedule_version="2026.08.19-v1",
    )
    repo.create_model_invocation(inv)
    fetched = repo.get_model_invocation(inv.id)
    assert fetched is not None
    assert fetched.task_id == tasks[0].id

    # Foreign key rejection on non-existent task under composite key
    invalid_inv = ModelInvocationRecord(
        project_id=p.id,
        graph_version=1,
        task_id="NON_EXISTENT_TASK",
        run_id="RUN-1",
        provider="anthropic",
        model="claude-3-5-sonnet",
        category="CODE_GENERATION",
        input_tokens=100,
        output_tokens=50,
        estimated_cost_usd=0.001,
        latency_ms=250.0,
        pricing_schedule_version="2026.08.19-v1",
    )
    with pytest.raises(sqlite3.IntegrityError):
        repo.create_model_invocation(invalid_inv)


def test_nullable_task_id_works_only_for_valid_run_level_records(repo, project_setup):
    p, g, tasks = project_setup
    pricing = PricingRegistry()
    guard = BudgetGuard(repo, pricing_registry=pricing)

    # Valid run-level invocation with explicit system purpose
    ticket = guard.request_reservation(
        project_id=p.id,
        graph_version=1,
        run_id="RUN-SYS-1",
        provider="google",
        model="gemini-1.5-flash",
        prompt_text="System-level global planning",
        max_output_tokens=1024,
        task_id=None,
        category="RUN_LEVEL_PLANNING",
    )
    assert ticket.task_id is None
    assert ticket.status == BudgetReservationStatus.PENDING

    # Attempting taskless invocation without explicit purpose fails closed
    with pytest.raises(TasklessInvocationPurposeError):
        guard.request_reservation(
            project_id=p.id,
            graph_version=1,
            run_id="RUN-SYS-1",
            provider="google",
            model="gemini-1.5-flash",
            prompt_text="System-level global planning",
            max_output_tokens=1024,
            task_id=None,
            category="",
        )


# -----------------------------------------------------------------------------
# 2. Pricing Registry & Cost Derivation Tests
# -----------------------------------------------------------------------------

def test_unbounded_cost_fails_closed():
    pricing = PricingRegistry()
    with pytest.raises(UnboundedPricingError):
        pricing.get_schedule(provider="unknown_provider", model="unknown_model")


def test_missing_pricing_fails_closed():
    pricing = PricingRegistry()
    with pytest.raises(UnboundedPricingError):
        pricing.get_schedule(provider="anthropic", model="non-existent-model")


def test_pricing_versions_are_immutable():
    pricing = PricingRegistry(default_version="2026.08.19-v1")
    s1 = pricing.get_schedule("anthropic", "claude-3-5-sonnet")
    assert s1.version == "2026.08.19-v1"
    assert s1.input_cost_per_1k_tokens == 0.003
    assert s1.output_cost_per_1k_tokens == 0.015

    # Register a new version without mutating the old one
    s2 = PricingSchedule(
        version="2026.09.01-v2",
        provider="anthropic",
        model="claude-3-5-sonnet",
        input_cost_per_1k_tokens=0.002,
        output_cost_per_1k_tokens=0.010,
    )
    pricing.register_schedule(s2)

    assert pricing.get_schedule("anthropic", "claude-3-5-sonnet", version="2026.08.19-v1").input_cost_per_1k_tokens == 0.003
    assert pricing.get_schedule("anthropic", "claude-3-5-sonnet", version="2026.09.01-v2").input_cost_per_1k_tokens == 0.002


def test_historical_cost_reproducibility():
    meter = UsageMeter()
    usage = TokenUsage(input_tokens=10000, output_tokens=2000, origin=MetricOrigin.PROVIDER_REPORTED)

    # Calculate cost with v1
    est_cost_v1, act_cost_v1, ver_v1 = meter.derive_invocation_cost("anthropic", "claude-3-5-sonnet", usage, pricing_version="2026.08.19-v1")
    # input: 10 * 0.003 = 0.03, output: 2 * 0.015 = 0.03 -> total: 0.06
    assert est_cost_v1 == 0.06
    assert act_cost_v1 == 0.06
    assert ver_v1 == "2026.08.19-v1"


def test_actual_provider_telemetry_does_not_overwrite_provenance_incorrectly():
    meter = UsageMeter()
    estimated_usage = TokenUsage(input_tokens=500, output_tokens=100, origin=MetricOrigin.ESTIMATED)
    est_cost, act_cost, _ = meter.derive_invocation_cost("google", "gemini-1.5-flash", estimated_usage)
    assert act_cost is None  # actual_cost is None when estimated
    assert est_cost > 0.0

    reported_usage = TokenUsage(input_tokens=500, output_tokens=100, origin=MetricOrigin.PROVIDER_REPORTED)
    est_cost2, act_cost2, _ = meter.derive_invocation_cost("google", "gemini-1.5-flash", reported_usage)
    assert act_cost2 is not None  # actual_cost is populated when provider reported
    assert act_cost2 == est_cost2


# -----------------------------------------------------------------------------
# 3. BudgetGuard & Reservation Lifecycle Tests
# -----------------------------------------------------------------------------

def test_reservation_links_to_invocation(repo, project_setup):
    p, g, tasks = project_setup
    guard = BudgetGuard(repo)

    # 1. Request preflight reservation
    ticket = guard.request_reservation(
        project_id=p.id,
        graph_version=1,
        run_id="RUN-100",
        provider="anthropic",
        model="claude-3-5-sonnet",
        prompt_text="Write quicksort in python",
        max_output_tokens=2048,
        task_id=tasks[0].id,
        category="CODE_GENERATION",
    )
    assert ticket.status == BudgetReservationStatus.PENDING
    assert ticket.reserved_cost_usd > 0.0

    # 2. Complete invocation outside DB transaction
    usage = TokenUsage(input_tokens=120, output_tokens=450, origin=MetricOrigin.PROVIDER_REPORTED)
    inv = guard.usage_meter.create_invocation_record(
        project_id=p.id,
        graph_version=1,
        run_id="RUN-100",
        provider="anthropic",
        model="claude-3-5-sonnet",
        category="CODE_GENERATION",
        usage=usage,
        latency_ms=450.0,
        task_id=tasks[0].id,
        reservation_id=ticket.id,
    )

    # 3. Commit reservation
    persisted_inv = guard.commit_reservation(ticket.id, inv)
    assert persisted_inv.reservation_id == ticket.id

    # 4. Verify reservation is COMMITTED and links to invocation_id
    updated_ticket = repo.get_budget_reservation(ticket.id)
    assert updated_ticket.status == BudgetReservationStatus.COMMITTED
    assert updated_ticket.invocation_id == persisted_inv.id


def test_insufficient_remaining_budget_fails_before_dispatch(repo, project_setup):
    p, g, tasks = project_setup
    guard = BudgetGuard(repo)

    # Update budget limit to a very small amount (e.g. 0.0001 USD)
    budget = repo.get_budget_by_project(p.id)
    budget.max_model_spend_usd = 0.0001
    repo.record_budget_limit_mutation(
        BudgetLimitMutationRecord(
            project_id=p.id,
            operator_id="ADMIN",
            previous_max_spend_usd=10.0,
            new_max_spend_usd=0.0001,
            reason="Tight test limit",
        )
    )

    # Attempting an expensive prompt must fail closed before dispatch
    with pytest.raises(InsufficientBudgetError):
        guard.request_reservation(
            project_id=p.id,
            graph_version=1,
            run_id="RUN-1",
            provider="anthropic",
            model="claude-3-5-sonnet",
            prompt_text="A" * 10000,
            max_output_tokens=4096,
            task_id=tasks[0].id,
            category="CODE_GENERATION",
        )


def test_confirmed_non_dispatch_releases_reservation(repo, project_setup):
    p, g, tasks = project_setup
    guard = BudgetGuard(repo)

    ticket = guard.request_reservation(
        project_id=p.id,
        graph_version=1,
        run_id="RUN-1",
        provider="mock",
        model="test-model",
        prompt_text="Test prompt",
        max_output_tokens=100,
        task_id=tasks[0].id,
        category="LOG_COMPRESSION",
    )
    assert repo.get_project_pending_reserved_spend(p.id) > 0.0

    # Non-dispatch confirmation
    guard.release_reservation(ticket.id, reason="Network interface unavailable")
    updated = repo.get_budget_reservation(ticket.id)
    assert updated.status == BudgetReservationStatus.RELEASED
    assert repo.get_project_pending_reserved_spend(p.id) == 0.0


def test_ambiguous_reservation_enters_reconciliation_required(repo, project_setup):
    p, g, tasks = project_setup
    guard = BudgetGuard(repo)

    ticket = guard.request_reservation(
        project_id=p.id,
        graph_version=1,
        run_id="RUN-1",
        provider="anthropic",
        model="claude-3-5-sonnet",
        prompt_text="Test prompt",
        max_output_tokens=1000,
        task_id=tasks[0].id,
        category="DIAGNOSTIC_ANALYSIS",
    )

    # Process crashes or times out ambiguously
    guard.mark_reconciliation_required(ticket.id, reason="Process terminated during external call")
    updated = repo.get_budget_reservation(ticket.id)
    assert updated.status == BudgetReservationStatus.RECONCILIATION_REQUIRED

    # Conservative invariant: pending reserved spend is RETAINED and not released
    assert repo.get_project_pending_reserved_spend(p.id) > 0.0


def test_crash_after_external_dispatch_does_not_release_reservation(repo, project_setup):
    p, g, tasks = project_setup
    guard = BudgetGuard(repo)

    ticket = guard.request_reservation(
        project_id=p.id,
        graph_version=1,
        run_id="RUN-CRASH",
        provider="google",
        model="gemini-1.5-pro",
        prompt_text="Evaluate code",
        max_output_tokens=2048,
        task_id=tasks[0].id,
        category="CODE_GENERATION",
    )

    # Simulate startup reconciliation
    reconciled = guard.reconcile_stale_reservations(p.id, run_id="RUN-CRASH")
    assert len(reconciled) == 1
    # Because no invocation was committed, must enter RECONCILIATION_REQUIRED, not RELEASED
    assert reconciled[0].status == BudgetReservationStatus.RECONCILIATION_REQUIRED


def test_stale_reservation_reconciliation_with_existing_invocation(repo, project_setup):
    p, g, tasks = project_setup
    guard = BudgetGuard(repo)

    ticket = guard.request_reservation(
        project_id=p.id,
        graph_version=1,
        run_id="RUN-REC",
        provider="anthropic",
        model="claude-3-5-haiku",
        prompt_text="Summarize logs",
        max_output_tokens=500,
        task_id=tasks[0].id,
        category="LOG_COMPRESSION",
    )

    # Manually create invocation record referencing reservation
    inv = ModelInvocationRecord(
        project_id=p.id,
        graph_version=1,
        task_id=tasks[0].id,
        run_id="RUN-REC",
        provider="anthropic",
        model="claude-3-5-haiku",
        category="LOG_COMPRESSION",
        input_tokens=100,
        output_tokens=50,
        estimated_cost_usd=0.00035,
        actual_cost_usd=0.00035,
        latency_ms=120.0,
        pricing_schedule_version="2026.08.19-v1",
        reservation_id=ticket.id,
    )
    repo.create_model_invocation(inv)

    # Reconciliation detects the invocation and commits the reservation
    reconciled = guard.reconcile_stale_reservations(p.id, run_id="RUN-REC")
    assert len(reconciled) == 1
    assert reconciled[0].status == BudgetReservationStatus.COMMITTED
    assert reconciled[0].invocation_id == inv.id


def test_human_reconciliation_requires_authorization(repo, project_setup):
    p, g, tasks = project_setup
    guard = BudgetGuard(repo)

    ticket = guard.request_reservation(
        project_id=p.id,
        graph_version=1,
        run_id="RUN-1",
        provider="mock",
        model="test-model",
        prompt_text="Test prompt",
        max_output_tokens=100,
        task_id=tasks[0].id,
        category="LOG_COMPRESSION",
    )
    guard.mark_reconciliation_required(ticket.id)

    # Unauthorized attempt (missing operator_id) fails closed
    with pytest.raises(UnauthorizedBudgetMutationError):
        guard.human_reconcile(ticket.id, operator_id="", action="RELEASE", reason="Clean up")

    # Authorized release
    reconciled_ticket = guard.human_reconcile(
        reservation_id=ticket.id,
        operator_id="OPERATOR-42",
        action="RELEASE",
        reason="Verified provider telemetry logs show no dispatch occurred",
        evidence_reference="LOGS-2026-08-19.txt",
    )
    assert reconciled_ticket.status == BudgetReservationStatus.RELEASED

    # Verify audit record is stored
    audit_records = repo.get_reservation_reconciliations(ticket.id)
    assert len(audit_records) == 1
    assert audit_records[0].operator_id == "OPERATOR-42"
    assert audit_records[0].resulting_status == BudgetReservationStatus.RELEASED


# -----------------------------------------------------------------------------
# 4. Multi-Provider Shared Authority & Cost Overrun Tests
# -----------------------------------------------------------------------------

def test_primary_and_auxiliary_invocations_share_budget_authority(repo, project_setup):
    p, g, tasks = project_setup
    guard = BudgetGuard(repo)

    # 1. Primary Antigravity SDK reservation
    ticket1 = guard.request_reservation(
        project_id=p.id,
        graph_version=1,
        run_id="RUN-SHARED",
        provider="antigravity",
        model="primary-sdk",
        prompt_text="Primary coding task",
        max_output_tokens=1000,
        task_id=tasks[0].id,
        category="CODE_GENERATION",
    )

    # 2. Local Ollama Auxiliary reservation (0 cost)
    ticket2 = guard.request_reservation(
        project_id=p.id,
        graph_version=1,
        run_id="RUN-SHARED",
        provider="ollama",
        model="qwen2.5-coder:7b",
        prompt_text="Local log compression",
        max_output_tokens=1000,
        task_id=tasks[1].id,
        category="LOG_COMPRESSION",
    )

    assert ticket1.reserved_cost_usd > 0.0
    assert ticket2.reserved_cost_usd == 0.0

    # Both share the same total spend tracking
    total_pending = repo.get_project_pending_reserved_spend(p.id)
    assert total_pending == ticket1.reserved_cost_usd


def test_cost_overrun_reconciles_before_scheduler_continues(repo, project_setup):
    p, g, tasks = project_setup
    guard = BudgetGuard(repo)

    ticket = guard.request_reservation(
        project_id=p.id,
        graph_version=1,
        run_id="RUN-OVERRUN",
        provider="anthropic",
        model="claude-3-5-sonnet",
        prompt_text="Short prompt",
        max_output_tokens=100,
        task_id=tasks[0].id,
        category="CODE_GENERATION",
    )

    # Provider returns much larger output than expected
    usage = TokenUsage(input_tokens=100, output_tokens=5000, origin=MetricOrigin.PROVIDER_REPORTED)
    inv = guard.usage_meter.create_invocation_record(
        project_id=p.id,
        graph_version=1,
        run_id="RUN-OVERRUN",
        provider="anthropic",
        model="claude-3-5-sonnet",
        category="CODE_GENERATION",
        usage=usage,
        latency_ms=1200.0,
        task_id=tasks[0].id,
        reservation_id=ticket.id,
    )

    guard.commit_reservation(ticket.id, inv)
    total_spend = repo.get_project_total_spend(p.id)
    # Committed actual cost is reflected in project total spend
    assert total_spend == inv.actual_cost_usd


# -----------------------------------------------------------------------------
# 5. Raw Evidence Immutability Tests
# -----------------------------------------------------------------------------

def test_raw_evidence_update_is_rejected(repo, project_setup):
    p, g, tasks = project_setup
    res = VerificationResult(
        task_id=tasks[0].id,
        passed=True,
        status=VerificationStatus.PASS,
        summary="All tests passed",
    )
    repo.create_verification_result(res)

    with pytest.raises(ImmutableEvidenceViolationError):
        repo.update_verification_result(res.id, summary="Hacked summary")


def test_raw_evidence_delete_is_rejected(repo, project_setup):
    p, g, tasks = project_setup
    res = VerificationResult(
        task_id=tasks[0].id,
        passed=True,
        status=VerificationStatus.PASS,
        summary="All tests passed",
    )
    repo.create_verification_result(res)

    with pytest.raises(ImmutableEvidenceViolationError):
        repo.delete_verification_result(res.id)

    with pytest.raises(ImmutableEvidenceViolationError):
        repo.delete_task_failure("fail-id-123")


def test_budget_limit_mutation_audited(repo, project_setup):
    p, g, tasks = project_setup

    mutation = BudgetLimitMutationRecord(
        project_id=p.id,
        operator_id="CHIEF_ARCHITECT",
        previous_max_spend_usd=10.0,
        new_max_spend_usd=25.0,
        previous_max_tokens=1000000,
        new_max_tokens=2500000,
        reason="Expanded scope for Phase 4 benchmarking",
    )
    repo.record_budget_limit_mutation(mutation)

    mutations = repo.get_budget_limit_mutations(p.id)
    assert len(mutations) == 1
    assert mutations[0].operator_id == "CHIEF_ARCHITECT"
    assert mutations[0].new_max_spend_usd == 25.0

    updated_budget = repo.get_budget_by_project(p.id)
    assert updated_budget.max_model_spend_usd == 25.0
    assert updated_budget.max_tokens_total == 2500000
