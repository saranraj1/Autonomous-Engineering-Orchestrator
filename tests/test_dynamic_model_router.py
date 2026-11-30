"""Unit and integration tests for Dynamic Model Router, Complexity Analyzer, and Circuit Breakers."""

from __future__ import annotations

import time
import pytest

from src.routing.complexity import (
    ComplexityAssessment,
    ComplexityTier,
    TaskComplexityAnalyzer,
)
from src.routing.telemetry import (
    CircuitState,
    ModelTelemetryTracker,
)
from src.routing.dynamic_scorer import (
    CandidateScore,
    DynamicModelScorer,
    ModelCapabilityTier,
)
from src.routing.dynamic_router import (
    DynamicModelRouter,
    DynamicRoutingDecision,
)
from src.routing.models import (
    HighRiskDowngradeError,
    RiskLevel,
    TaskCategory,
)
from src.tasks.models import Task, TaskPriority, TaskStatus


class TestTaskComplexityAnalyzer:
    """Verifies task difficulty classification and factor scoring."""

    def test_trivial_maintenance_task(self):
        analyzer = TaskComplexityAnalyzer()
        task = Task(
            id="T-001",
            project_id="P-1",
            graph_version=1,
            title="Fix typo in docstring",
            description="Fix minor typo in comments and format readme",
            status=TaskStatus.READY,
            priority=TaskPriority.LOW,
        )

        assessment = analyzer.analyze_task(task)
        assert assessment.tier == ComplexityTier.TRIVIAL
        assert assessment.score < 0.25
        assert "trivial" in assessment.rationale.lower()

    def test_standard_feature_task(self):
        analyzer = TaskComplexityAnalyzer()
        task = Task(
            id="T-002",
            project_id="P-1",
            graph_version=1,
            title="Implement user profile update endpoint",
            description="Add standard validation and update user database record",
            status=TaskStatus.READY,
            priority=TaskPriority.MEDIUM,
        )

        assessment = analyzer.analyze_task(task)
        assert assessment.tier in (ComplexityTier.STANDARD, ComplexityTier.COMPLEX)
        assert 0.25 <= assessment.score < 0.85

    def test_critical_concurrency_and_crypto_task(self):
        analyzer = TaskComplexityAnalyzer()
        task = Task(
            id="T-003",
            project_id="P-1",
            graph_version=1,
            title="Implement distributed consensus lease locking with HMAC crypto signatures",
            description="Solve race condition in PostgreSQL skip locked queue migration",
            status=TaskStatus.READY,
            priority=TaskPriority.CRITICAL,
            metadata={"target_files": ["db.py", "lock.py", "crypto.py", "worker.py", "queue.py", "pool.py"]},
        )

        assessment = analyzer.analyze_task(task)
        assert assessment.tier == ComplexityTier.CRITICAL
        assert assessment.score >= 0.85
        assert "critical" in assessment.rationale.lower()

    def test_prior_failures_elevate_complexity(self):
        analyzer = TaskComplexityAnalyzer()
        task_fresh = Task(
            id="T-004",
            project_id="P-1",
            graph_version=1,
            title="Standard service method",
            description="Add helper logic",
            status=TaskStatus.READY,
            priority=TaskPriority.MEDIUM,
            attempt_count=0,
        )
        task_failed = Task(
            id="T-004",
            project_id="P-1",
            graph_version=1,
            title="Standard service method",
            description="Add helper logic",
            status=TaskStatus.READY,
            priority=TaskPriority.MEDIUM,
            attempt_count=2,
        )

        score_fresh = analyzer.analyze_task(task_fresh).score
        score_failed = analyzer.analyze_task(task_failed).score
        assert score_failed > score_fresh


class TestModelTelemetryTrackerAndCircuitBreaker:
    """Verifies EWMA latency tracking and adaptive circuit tripping on rate limits."""

    def test_ewma_latency_updates(self):
        tracker = ModelTelemetryTracker(ewma_alpha=0.5)

        tracker.record_success("google", "gemini-2.5-pro", latency_ms=1000.0)
        m = tracker._metrics["google:gemini-2.5-pro"]
        assert m.ewma_latency_ms == 1000.0
        assert m.success_count == 1

        tracker.record_success("google", "gemini-2.5-pro", latency_ms=500.0)
        # EWMA: 0.5 * 500 + 0.5 * 1000 = 750.0
        assert m.ewma_latency_ms == 750.0
        assert m.call_count == 2

    def test_circuit_trips_on_3_consecutive_rate_limits(self):
        tracker = ModelTelemetryTracker()
        prov, mdl = "google", "gemini-2.5-pro"

        assert tracker.is_available(prov, mdl) is True

        # 1st 429
        tracker.record_failure(prov, mdl, is_rate_limit=True, error_message="HTTP 429 Quota Exceeded")
        assert tracker.is_available(prov, mdl) is True

        # 2nd 429
        tracker.record_failure(prov, mdl, is_rate_limit=True, error_message="HTTP 429 Quota Exceeded")
        assert tracker.is_available(prov, mdl) is True

        # 3rd consecutive 429: circuit opens!
        tracker.record_failure(prov, mdl, is_rate_limit=True, error_message="HTTP 429 Quota Exceeded")
        assert tracker.is_available(prov, mdl) is False
        m = tracker._metrics[f"{prov}:{mdl}"]
        assert m.circuit_state == CircuitState.OPEN

    def test_circuit_cooldown_and_recovery(self):
        tracker = ModelTelemetryTracker()
        prov, mdl = "google", "gemini-2.5-pro"

        # Force trip with 1-second cooldown for testing
        m = tracker._get_or_create(prov, mdl)
        m.cooldown_seconds = 0.1
        tracker.record_failure(prov, mdl, is_rate_limit=True)
        tracker.record_failure(prov, mdl, is_rate_limit=True)
        tracker.record_failure(prov, mdl, is_rate_limit=True)
        assert m.circuit_state == CircuitState.OPEN
        assert tracker.is_available(prov, mdl) is False

        # Wait for cooldown to expire
        time.sleep(0.15)
        # After cooldown, circuit becomes HALF_OPEN (available for probing)
        assert tracker.is_available(prov, mdl) is True
        assert m.circuit_state == CircuitState.HALF_OPEN

        # A successful probe recovers circuit to CLOSED
        tracker.record_success(prov, mdl, latency_ms=450.0)
        assert m.circuit_state == CircuitState.CLOSED
        assert tracker.is_available(prov, mdl) is True


class TestDynamicModelScorer:
    """Verifies multi-objective candidate scoring and safety constraints."""

    def test_high_risk_disqualifies_lightweight_models(self):
        scorer = DynamicModelScorer()
        telemetry = ModelTelemetryTracker()

        complexity = ComplexityAssessment(score=0.92, tier=ComplexityTier.CRITICAL)
        score = scorer.score_candidate(
            provider="google",
            model="gemini-2.5-flash",  # LIGHTWEIGHT
            complexity=complexity,
            risk_level=RiskLevel.HIGH_RISK,
            telemetry=telemetry,
        )

        assert score.is_eligible is False
        assert score.capability_tier == ModelCapabilityTier.LIGHTWEIGHT
        assert "prohibited from using LIGHTWEIGHT" in score.disqualification_reason
        assert score.total_score < -500.0

    def test_trivial_task_prefers_economical_fast_model(self):
        scorer = DynamicModelScorer()
        telemetry = ModelTelemetryTracker()

        complexity = ComplexityAssessment(score=0.10, tier=ComplexityTier.TRIVIAL)
        score_flash = scorer.score_candidate(
            provider="google",
            model="gemini-1.5-flash",
            complexity=complexity,
            risk_level=RiskLevel.LOW_RISK,
            telemetry=telemetry,
        )
        score_pro = scorer.score_candidate(
            provider="google",
            model="gemini-1.5-pro",
            complexity=complexity,
            risk_level=RiskLevel.LOW_RISK,
            telemetry=telemetry,
        )

        # For trivial tasks, Flash has much lower cost and faster latency, so it scores higher
        assert score_flash.is_eligible is True
        assert score_pro.is_eligible is True
        assert score_flash.cost_score < score_pro.cost_score
        assert score_flash.total_score > score_pro.total_score


class TestDynamicModelRouterIntegration:
    """Verifies end-to-end task routing, adaptive failover, and telemetry feedback."""

    def test_route_critical_task_selects_frontier_model(self):
        router = DynamicModelRouter()
        task = Task(
            id="T-CRIT",
            project_id="PRJ-1",
            graph_version=1,
            title="Implement distributed consensus locking protocol",
            description="Manage race condition and auth credential tokens",
            status=TaskStatus.READY,
            priority=TaskPriority.CRITICAL,
        )

        decision = router.route_task(task)
        assert isinstance(decision, DynamicRoutingDecision)
        assert decision.complexity_tier == ComplexityTier.CRITICAL.value
        assert decision.risk_level == RiskLevel.HIGH_RISK.value
        # Must select frontier model
        assert decision.selected_model in ("gemini-2.5-pro", "gemini-1.5-pro", "primary-sdk")

    def test_route_trivial_low_risk_task_selects_cost_efficient_model(self):
        router = DynamicModelRouter()
        task = Task(
            id="T-TRIV",
            project_id="PRJ-1",
            graph_version=1,
            title="Clean docstring formatting and typos",
            description="Update readme license notice",
            status=TaskStatus.READY,
            priority=TaskPriority.LOW,
            metadata={"category": TaskCategory.EXTRACTION_SUMMARY.value},
        )

        candidates = [
            ("google", "gemini-1.5-pro"),
            ("google", "gemini-1.5-flash"),
        ]
        decision = router.route_task(task, candidate_pool=candidates)
        # Should pick gemini-1.5-flash due to cost savings on trivial task
        assert decision.selected_model == "gemini-1.5-flash"
        assert decision.complexity_tier == ComplexityTier.TRIVIAL.value

    def test_circuit_breaker_triggers_automatic_fallback(self):
        router = DynamicModelRouter()
        task = Task(
            id="T-FAILOVER",
            project_id="PRJ-1",
            graph_version=1,
            title="Implement secure token authentication gate",
            description="Security check",
            status=TaskStatus.READY,
            priority=TaskPriority.HIGH,
            metadata={"category": TaskCategory.SECURITY_DECISION.value},
        )

        # Candidates: Primary is gemini-2.5-pro, fallback is dahl llama-3.3-70b
        candidates = [
            ("google", "gemini-2.5-pro"),
            ("dahl", "meta-llama/llama-3.3-70b-instruct"),
        ]

        # Normal run: selects primary
        dec1 = router.route_task(task, candidate_pool=candidates)
        assert dec1.selected_model == "gemini-2.5-pro"
        assert dec1.is_fallback is False

        # Simulate 3 consecutive rate limits on gemini-2.5-pro
        for _ in range(3):
            router.record_execution_outcome(
                provider="google",
                model="gemini-2.5-pro",
                latency_ms=1200.0,
                success=False,
                is_rate_limit=True,
                error_message="HTTP 429 Quota Exceeded",
            )

        # Subsequent routing: gemini-2.5-pro circuit is OPEN!
        # Router must automatically failover to dahl
        dec2 = router.route_task(task, candidate_pool=candidates)
        assert dec2.selected_model == "meta-llama/llama-3.3-70b-instruct"
        assert dec2.is_fallback is True
