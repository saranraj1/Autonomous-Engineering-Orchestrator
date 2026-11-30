"""Comprehensive test suite for Phase 7 Auxiliary Reasoning Offline Benchmarking (TASK-7.1)."""

import asyncio
import json
from pathlib import Path
import pytest
import tempfile
import uuid

from src.benchmarking.datasets import _build_v1_cases, compute_dataset_hash, get_canonical_dataset
from src.benchmarking.engine import BenchmarkExecutionEngine
from src.benchmarking.evaluators import (
    DiagnosticAnalysisEvaluator,
    ExtractionSummaryEvaluator,
    LogCompressionEvaluator,
    get_evaluator_for_category,
)
from src.benchmarking.models import (
    BenchmarkCase,
    BenchmarkDataset,
    BenchmarkScorecard,
    CaseEvaluationScore,
    compute_canonical_scorecard_hash,
)
from src.diagnostics.redaction import SecretRedactor
from src.economics.budget_guard import BudgetGuard
from src.economics.meter import UsageMeter
from src.economics.models import MetricOrigin, TokenUsage
from src.economics.pricing import PricingRegistry
from src.project.models import Project
from src.tasks.run import Run, RunStatus
from src.persistence.repository import PersistenceRepository
from src.routing.models import RiskLevel, TaskCategory
from src.routing.policy import RoutingPolicyRegistry, build_canonical_v1_policy
from src.routing.router import ModelRouter
from src.runtime.executor import VerifiedModelExecutor
from src.runtime.provider_adapter import MockProviderRuntimeAdapter, ProviderRuntimeRegistry
from src.runtime.provider_models import (
    ModelExecutionRequest,
    ModelExecutionResult,
    ProviderExecutionError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)


from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository


@pytest.fixture
def temp_repo(tmp_path):
    db_path = str(tmp_path / "test_benchmarking.db")
    db = DatabaseManager(db_path=db_path)
    repo = PersistenceRepository(db)
    yield repo
    db.close()


@pytest.fixture
def sample_project(temp_repo):
    proj = Project(
        id="test-bench-proj",
        name="Benchmark Evaluation Project",
        specification="Auxiliary reasoning offline benchmarking workspace",
    )
    temp_repo.create_project(proj)
    return proj


@pytest.fixture
def mock_provider_registry():
    registry = ProviderRuntimeRegistry()
    mock_adapter = MockProviderRuntimeAdapter(
        provider_name="ollama",
        mock_output="Summary: FAILED tests/test_api.py::test_auth AssertionError: 401 != 200 response.status_code == 200",
    )
    registry.register_adapter(mock_adapter)
    return registry


@pytest.fixture
def mock_executor(temp_repo, mock_provider_registry):
    meter = UsageMeter()
    guard = BudgetGuard(temp_repo, meter)
    return VerifiedModelExecutor(budget_guard=guard, provider_registry=mock_provider_registry, usage_meter=meter)


# =============================================================================
# 1. DATASET TESTS
# =============================================================================

def test_canonical_dataset_loading():
    dataset = get_canonical_dataset("v1.0.0")
    assert dataset.version == "v1.0.0"
    assert len(dataset.cases) == 30
    assert len(dataset.dataset_hash) == 64

    # Verify composition: 10 log, 10 ext, 10 diag
    log_cases = [c for c in dataset.cases if c.category == TaskCategory.LOG_COMPRESSION]
    ext_cases = [c for c in dataset.cases if c.category == TaskCategory.EXTRACTION_SUMMARY]
    diag_cases = [c for c in dataset.cases if c.category == TaskCategory.DIAGNOSTIC_ANALYSIS]

    assert len(log_cases) == 10
    assert len(ext_cases) == 10
    assert len(diag_cases) == 10


def test_dataset_hash_reproducibility():
    d1 = get_canonical_dataset("v1.0.0")
    d2 = get_canonical_dataset("v1.0.0")
    assert d1.dataset_hash == d2.dataset_hash
    assert d1.dataset_hash == compute_dataset_hash(d1.cases)


def test_dataset_invalid_version_rejection():
    with pytest.raises(ValueError, match="Unknown benchmark dataset version"):
        get_canonical_dataset("v2.0.0-unreleased")


def test_dataset_case_serialization():
    dataset = get_canonical_dataset("v1.0.0")
    d_dict = dataset.to_dict()
    assert d_dict["version"] == "v1.0.0"
    assert len(d_dict["cases"]) == 30
    assert d_dict["dataset_hash"] == dataset.dataset_hash


# =============================================================================
# 2. EVALUATOR TESTS
# =============================================================================

def test_extraction_evaluator_correct():
    evaluator = ExtractionSummaryEvaluator()
    case = BenchmarkCase(
        id="CASE-EXT-TEST",
        category=TaskCategory.EXTRACTION_SUMMARY,
        risk_level=RiskLevel.LOW_RISK,
        prompt_text="Extract env vars",
        ground_truth={"env_vars": ["PORT", "DATABASE_URL"]},
    )
    output = '{"env_vars": ["PORT", "DATABASE_URL"]}'
    score = evaluator.evaluate_case(case, output)
    assert score.passed is True
    assert score.metrics["schema_valid"] == 1.0
    assert score.metrics["precision"] == 1.0
    assert score.metrics["recall"] == 1.0
    assert score.score > 0.9


def test_extraction_evaluator_invalid_json():
    evaluator = ExtractionSummaryEvaluator()
    case = BenchmarkCase(
        id="CASE-EXT-TEST",
        category=TaskCategory.EXTRACTION_SUMMARY,
        risk_level=RiskLevel.LOW_RISK,
        prompt_text="Extract env vars",
        ground_truth={"env_vars": ["PORT", "DATABASE_URL"]},
    )
    output = "This is not JSON: PORT, DATABASE_URL"
    score = evaluator.evaluate_case(case, output)
    assert score.passed is False
    assert score.error_type == "INVALID_JSON"
    assert score.score == 0.0


def test_log_compression_evaluator_correct():
    evaluator = LogCompressionEvaluator()
    case = BenchmarkCase(
        id="CASE-LOG-TEST",
        category=TaskCategory.LOG_COMPRESSION,
        risk_level=RiskLevel.LOW_RISK,
        prompt_text="Detailed log with 50 words " * 10,
        ground_truth={"required_substrings": ["CRITICAL_ERROR_101", "line 42"], "forbidden_substrings": ["noise_line"]},
    )
    output = "Summary: CRITICAL_ERROR_101 occurred at line 42."
    score = evaluator.evaluate_case(case, output)
    assert score.passed is True
    assert score.metrics["fidelity"] == 1.0
    assert score.metrics["noise_penalty"] == 0.0
    assert score.score > 0.7


def test_log_compression_evaluator_missing_required():
    evaluator = LogCompressionEvaluator()
    case = BenchmarkCase(
        id="CASE-LOG-TEST",
        category=TaskCategory.LOG_COMPRESSION,
        risk_level=RiskLevel.LOW_RISK,
        prompt_text="Detailed log with 50 words " * 10,
        ground_truth={"required_substrings": ["CRITICAL_ERROR_101", "line 42"]},
    )
    output = "Everything looked normal."
    score = evaluator.evaluate_case(case, output)
    assert score.passed is False
    assert "Missing critical failure lines" in (score.error_message or "")


def test_diagnostic_evaluator_correct():
    evaluator = DiagnosticAnalysisEvaluator()
    case = BenchmarkCase(
        id="CASE-DIAG-TEST",
        category=TaskCategory.DIAGNOSTIC_ANALYSIS,
        risk_level=RiskLevel.MEDIUM_RISK,
        prompt_text="Failure description",
        ground_truth={"expected_failure_class": "CLASS_B_CORRUPTED"},
    )
    output = '{"expected_failure_class": "CLASS_B_CORRUPTED", "remediation_action": "ROLLBACK"}'
    score = evaluator.evaluate_case(case, output)
    assert score.passed is True
    assert score.metrics["classification_accuracy"] == 1.0


def test_diagnostic_evaluator_incorrect():
    evaluator = DiagnosticAnalysisEvaluator()
    case = BenchmarkCase(
        id="CASE-DIAG-TEST",
        category=TaskCategory.DIAGNOSTIC_ANALYSIS,
        risk_level=RiskLevel.MEDIUM_RISK,
        prompt_text="Failure description",
        ground_truth={"expected_failure_class": "CLASS_B_CORRUPTED"},
    )
    output = '{"expected_failure_class": "CLASS_A_REPAIRABLE"}'
    score = evaluator.evaluate_case(case, output)
    assert score.passed is False
    assert score.metrics["classification_accuracy"] == 0.0


def test_evaluator_factory():
    assert isinstance(get_evaluator_for_category(TaskCategory.LOG_COMPRESSION), LogCompressionEvaluator)
    assert isinstance(get_evaluator_for_category(TaskCategory.EXTRACTION_SUMMARY), ExtractionSummaryEvaluator)
    assert isinstance(get_evaluator_for_category(TaskCategory.DIAGNOSTIC_ANALYSIS), DiagnosticAnalysisEvaluator)

    with pytest.raises(ValueError, match="No benchmark evaluator registered"):
        get_evaluator_for_category(TaskCategory.SECURITY_DECISION)


# =============================================================================
# 3. EXECUTION ENGINE & BUDGET INTEGRATION TESTS
# =============================================================================

@pytest.mark.asyncio
async def test_engine_sequential_benchmark_run(temp_repo, sample_project, mock_executor):
    with tempfile.TemporaryDirectory() as tmpdir:
        engine = BenchmarkExecutionEngine(
            repository=temp_repo,
            model_executor=mock_executor,
            artifacts_dir=tmpdir,
        )

        # Run only LOG_COMPRESSION (10 cases) for fast deterministic test
        scorecard = await engine.run_benchmark(
            project_id=sample_project.id,
            provider="ollama",
            model="qwen2.5-coder:7b",
            category=TaskCategory.LOG_COMPRESSION,
            dataset_version="v1.0.0",
        )

        assert scorecard.project_id == sample_project.id
        assert scorecard.total_cases == 10
        assert scorecard.provider == "ollama"
        assert scorecard.model == "qwen2.5-coder:7b"
        assert len(scorecard.evidence_hash) == 64
        assert scorecard.run_id.startswith("bench-")

        # Verify underlying execution recorded in SQLite
        invocations = temp_repo.get_model_invocations_for_project(sample_project.id, run_id=scorecard.run_id)
        assert len(invocations) == 10
        for inv in invocations:
            assert inv.task_id is None
            assert inv.category == TaskCategory.LOG_COMPRESSION.value
            assert inv.provider == "ollama"

        # Verify persisted artifact file
        scorecards_listed = engine.list_scorecards()
        assert len(scorecards_listed) == 1
        assert scorecards_listed[0].id == scorecard.id
        assert scorecards_listed[0].evidence_hash == scorecard.evidence_hash


@pytest.mark.asyncio
async def test_engine_all_categories_run(temp_repo, sample_project, mock_executor):
    with tempfile.TemporaryDirectory() as tmpdir:
        events = []
        engine = BenchmarkExecutionEngine(
            repository=temp_repo,
            model_executor=mock_executor,
            artifacts_dir=tmpdir,
            event_listener=lambda e: events.append(e),
        )

        scorecard = await engine.run_benchmark(
            project_id=sample_project.id,
            provider="ollama",
            model="qwen2.5-coder:7b",
            category=None,  # All 30 cases
            dataset_version="v1.0.0",
        )

        assert scorecard.total_cases == 30
        assert len(scorecard.case_results) == 30
        assert len(scorecard.category_scores) == 3
        assert "LOG_COMPRESSION" in scorecard.category_scores
        assert "EXTRACTION_SUMMARY" in scorecard.category_scores
        assert "DIAGNOSTIC_ANALYSIS" in scorecard.category_scores
        assert len(events) > 0


@pytest.mark.asyncio
async def test_engine_missing_project_fails(temp_repo, mock_executor):
    with tempfile.TemporaryDirectory() as tmpdir:
        engine = BenchmarkExecutionEngine(
            repository=temp_repo,
            model_executor=mock_executor,
            artifacts_dir=tmpdir,
        )
        with pytest.raises(ValueError, match="not found in persistence repository"):
            await engine.run_benchmark(
                project_id="non-existent-project-id",
                provider="ollama",
                model="qwen2.5-coder:7b",
            )


@pytest.mark.asyncio
async def test_engine_provider_unavailable_releases_reservation(temp_repo, sample_project):
    empty_registry = ProviderRuntimeRegistry()  # No adapters
    meter = UsageMeter()
    guard = BudgetGuard(temp_repo, meter)
    executor = VerifiedModelExecutor(budget_guard=guard, provider_registry=empty_registry, usage_meter=meter)

    with tempfile.TemporaryDirectory() as tmpdir:
        engine = BenchmarkExecutionEngine(
            repository=temp_repo,
            model_executor=executor,
            artifacts_dir=tmpdir,
        )

        scorecard = await engine.run_benchmark(
            project_id=sample_project.id,
            provider="mock",
            model="test-model",
            category=TaskCategory.LOG_COMPRESSION,
        )

        assert scorecard.passed_cases == 0
        assert scorecard.failed_cases == 10
        for cr in scorecard.case_results:
            assert cr.passed is False
            assert cr.error_type == "ProviderUnavailableError"

        # Verify all budget reservations were released cleanly
        reservations = temp_repo.get_budget_reservations_for_project(sample_project.id)
        assert len(reservations) == 10
        for r in reservations:
            assert r.status.value == "RELEASED"


# =============================================================================
# 4. EVIDENCE HASHING & IMMUTABILITY TESTS
# =============================================================================

def test_scorecard_evidence_hash_determinism():
    c1 = CaseEvaluationScore(
        case_id="CASE-01",
        category="LOG_COMPRESSION",
        passed=True,
        score=0.95,
        metrics={"fidelity": 1.0},
        raw_output="output text",
        cost_usd=0.000000,
        latency_ms=120.5,
    )
    aggregate = {
        "accuracy": 1.0,
        "avg_latency_ms": 120.5,
        "failed_cases": 0,
        "passed_cases": 1,
        "total_cases": 1,
        "total_input_tokens": 100,
        "total_output_tokens": 20,
        "total_spend_usd": 0.0,
    }

    hash1 = compute_canonical_scorecard_hash(
        dataset_version="v1.0.0",
        dataset_hash="dataset-hash-123",
        evaluator_version="v1.0.0",
        provider="ollama",
        model="qwen2.5-coder:7b",
        category="LOG_COMPRESSION",
        pricing_schedule_version="v1.0.0",
        case_results=[c1],
        aggregate_metrics=aggregate,
    )

    hash2 = compute_canonical_scorecard_hash(
        dataset_version="v1.0.0",
        dataset_hash="dataset-hash-123",
        evaluator_version="v1.0.0",
        provider="ollama",
        model="qwen2.5-coder:7b",
        category="LOG_COMPRESSION",
        pricing_schedule_version="v1.0.0",
        case_results=[c1],
        aggregate_metrics=aggregate,
    )

    assert hash1 == hash2
    assert len(hash1) == 64


def test_scorecard_evidence_hash_detects_tamper():
    c1 = CaseEvaluationScore(
        case_id="CASE-01",
        category="LOG_COMPRESSION",
        passed=True,
        score=0.95,
        metrics={"fidelity": 1.0},
        raw_output="output text",
        cost_usd=0.000000,
        latency_ms=120.5,
    )
    c1_tampered = CaseEvaluationScore(
        case_id="CASE-01",
        category="LOG_COMPRESSION",
        passed=True,
        score=0.95,
        metrics={"fidelity": 0.5},  # Tampered metric
        raw_output="output text",
        cost_usd=0.000000,
        latency_ms=120.5,
    )
    aggregate = {
        "accuracy": 1.0,
        "avg_latency_ms": 120.5,
        "failed_cases": 0,
        "passed_cases": 1,
        "total_cases": 1,
        "total_input_tokens": 100,
        "total_output_tokens": 20,
        "total_spend_usd": 0.0,
    }

    hash_original = compute_canonical_scorecard_hash(
        dataset_version="v1.0.0",
        dataset_hash="dataset-hash-123",
        evaluator_version="v1.0.0",
        provider="ollama",
        model="qwen2.5-coder:7b",
        category="LOG_COMPRESSION",
        pricing_schedule_version="v1.0.0",
        case_results=[c1],
        aggregate_metrics=aggregate,
    )

    hash_tampered = compute_canonical_scorecard_hash(
        dataset_version="v1.0.0",
        dataset_hash="dataset-hash-123",
        evaluator_version="v1.0.0",
        provider="ollama",
        model="qwen2.5-coder:7b",
        category="LOG_COMPRESSION",
        pricing_schedule_version="v1.0.0",
        case_results=[c1_tampered],
        aggregate_metrics=aggregate,
    )

    assert hash_original != hash_tampered


# =============================================================================
# 5. SECURITY & REDACTION TESTS
# =============================================================================

def test_secret_redaction_in_benchmark_evaluation():
    raw_leak = "Anthropic API key leaked sk-ant-api03-abcdefghijklmnopqrstuvwxyz in log output."
    redacted = SecretRedactor.redact(raw_leak)
    assert "sk-ant-api03-" not in redacted
    assert "[REDACTED_API_KEY]" in redacted


# =============================================================================
# 6. ROUTING POLICY & GOVERNANCE BOUNDARY INVARIANT TESTS
# =============================================================================

@pytest.mark.asyncio
async def test_benchmarking_does_not_mutate_routing_policy(temp_repo, sample_project, mock_executor):
    canonical_policy = build_canonical_v1_policy()
    policy_registry = RoutingPolicyRegistry()
    policy_registry.register_policy(canonical_policy)

    initial_sec_provider = canonical_policy.rules[TaskCategory.SECURITY_DECISION].primary_provider
    initial_code_provider = canonical_policy.rules[TaskCategory.CODE_GENERATION].primary_provider

    with tempfile.TemporaryDirectory() as tmpdir:
        engine = BenchmarkExecutionEngine(
            repository=temp_repo,
            model_executor=mock_executor,
            artifacts_dir=tmpdir,
        )

        scorecard = await engine.run_benchmark(
            project_id=sample_project.id,
            provider="ollama",
            model="qwen2.5-coder:7b",
            category=TaskCategory.LOG_COMPRESSION,
        )

        assert scorecard.total_cases == 10

    # Invariant: Routing policy in registry is completely unchanged
    current_policy = policy_registry.get_policy("v1.0.0")
    assert current_policy.rules[TaskCategory.SECURITY_DECISION].primary_provider == initial_sec_provider
    assert current_policy.rules[TaskCategory.CODE_GENERATION].primary_provider == initial_code_provider
    assert current_policy.version == "v1.0.0"


# =============================================================================
# 7. CLI INTEGRATION TESTS
# =============================================================================

from click.testing import CliRunner
from src.cli.main import cli


def test_cli_benchmark_run_list_show(sample_project, temp_repo, tmp_path):
    runner = CliRunner()
    db_file = temp_repo.db.db_path
    artifacts_path = str(tmp_path / "cli_benchmarks")

    # 1. Run benchmark via CLI
    res = runner.invoke(
        cli,
        [
            "--db-path", db_file,
            "benchmark", "run",
            "--project-id", sample_project.id,
            "--provider", "mock",
            "--model", "test-model",
            "--category", "LOG_COMPRESSION",
            "--artifacts-dir", artifacts_path,
        ],
    )
    assert res.exit_code == 0
    assert "AUXILIARY REASONING OFFLINE BENCHMARK SCORECARD" in res.output
    assert "LOG_COMPRESSION" in res.output

    # 2. List benchmarks via CLI
    res_list = runner.invoke(
        cli,
        [
            "--db-path", db_file,
            "benchmark", "list",
            "--artifacts-dir", artifacts_path,
        ],
    )
    assert res_list.exit_code == 0
    assert "mock" in res_list.output
    assert "test-model" in res_list.output

    # 3. List benchmarks with --json
    res_list_json = runner.invoke(
        cli,
        [
            "--db-path", db_file,
            "--json",
            "benchmark", "list",
            "--artifacts-dir", artifacts_path,
        ],
    )
    assert res_list_json.exit_code == 0
    data = json.loads(res_list_json.output)
    assert len(data) == 1
    sc_id = data[0]["id"]

    # 4. Show benchmark by ID via CLI
    res_show = runner.invoke(
        cli,
        [
            "--db-path", db_file,
            "benchmark", "show",
            sc_id,
            "--artifacts-dir", artifacts_path,
        ],
    )
    assert res_show.exit_code == 0
    assert sc_id in res_show.output
    assert "Scorecard ID:" in res_show.output


# =============================================================================
# 8. EXHAUSTIVE EVALUATOR & SCORECARD LOADING EDGE CASES
# =============================================================================

def test_all_canonical_extraction_cases():
    dataset = get_canonical_dataset("v1.0.0")
    evaluator = ExtractionSummaryEvaluator()

    for case in dataset.cases:
        if case.category == TaskCategory.EXTRACTION_SUMMARY:
            # Construct perfect output matching ground truth
            perfect_output = "```json\n" + json.dumps(case.ground_truth) + "\n```"
            score = evaluator.evaluate_case(case, perfect_output)
            assert score.passed is True, f"Failed on {case.id}: {score.error_message}"
            assert score.metrics["schema_valid"] == 1.0
            assert score.metrics["recall"] == 1.0


def test_all_canonical_log_compression_cases():
    dataset = get_canonical_dataset("v1.0.0")
    evaluator = LogCompressionEvaluator()

    for case in dataset.cases:
        if case.category == TaskCategory.LOG_COMPRESSION:
            # Construct perfect compressed output containing all required substrings
            perfect_output = "Summary: " + " ".join(case.ground_truth.get("required_substrings", []))
            score = evaluator.evaluate_case(case, perfect_output)
            assert score.passed is True, f"Failed on {case.id}: {score.error_message}"
            assert score.metrics["fidelity"] == 1.0


def test_all_canonical_diagnostic_cases():
    dataset = get_canonical_dataset("v1.0.0")
    evaluator = DiagnosticAnalysisEvaluator()

    for case in dataset.cases:
        if case.category == TaskCategory.DIAGNOSTIC_ANALYSIS:
            perfect_output = "```json\n" + json.dumps(case.ground_truth) + "\n```"
            score = evaluator.evaluate_case(case, perfect_output)
            assert score.passed is True, f"Failed on {case.id}: {score.error_message}"
            assert score.metrics["classification_accuracy"] == 1.0


def test_scorecard_loader_edge_cases(tmp_path, temp_repo, mock_executor):
    engine = BenchmarkExecutionEngine(
        repository=temp_repo,
        model_executor=mock_executor,
        artifacts_dir=tmp_path / "edge_cases",
    )
    # Non-existent scorecard
    assert engine.load_scorecard("non-existent-scorecard-id") is None
    assert engine.list_scorecards() == []


