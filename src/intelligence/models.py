"""Execution intelligence domain models, performance metrics, and recommendation contracts."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any
import uuid


def utc_now_iso() -> str:
    """Returns current UTC timestamp in ISO 8601 format."""
    return datetime.now(timezone.utc).isoformat()


class EvidenceConfidence(str, Enum):
    """Statistical confidence level of evidence-grounded analysis and recommendations."""

    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"  # Below minimum observation threshold
    LOW_CONFIDENCE = "LOW_CONFIDENCE"                # Conflicting or high-variance evidence
    CONFIDENT = "CONFIDENT"                          # Statistically consistent evidence above threshold
    HIGH_CONFIDENCE = "HIGH_CONFIDENCE"              # Extensive repeated trials with low variance


class InsufficientEvidenceError(Exception):
    """Raised when an analytical operation requires evidence above the minimum threshold."""
    pass


class InvalidAnalyticalPolicyError(Exception):
    """Raised when an analytical policy or version is malformed."""
    pass


class RecommendationAuthorityViolationError(Exception):
    """Raised when a recommendation attempts to bypass routing policy, BudgetGuard, or security controls."""
    pass


@dataclass(frozen=True)
class EvidenceWindow:
    """Configurable boundaries and sample requirements for execution analysis."""

    min_observations: int = 3
    time_window_seconds: float | None = None
    policy_version: str = "v1.0.0"


@dataclass(frozen=True)
class ProviderPerformanceStats:
    """Observed reliability, latency, cost, and telemetry statistics for a provider/model."""

    provider: str
    model: str
    total_invocations: int = 0
    successful_invocations: int = 0
    failed_invocations: int = 0
    provider_success_rate: float = 0.0
    avg_latency_ms: float = 0.0
    min_latency_ms: float = 0.0
    max_latency_ms: float = 0.0
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    estimated_cost_usd: float = 0.0
    actual_cost_usd: float | None = None
    metric_origin_counts: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "model": self.model,
            "total_invocations": self.total_invocations,
            "successful_invocations": self.successful_invocations,
            "failed_invocations": self.failed_invocations,
            "provider_success_rate": self.provider_success_rate,
            "avg_latency_ms": self.avg_latency_ms,
            "min_latency_ms": self.min_latency_ms,
            "max_latency_ms": self.max_latency_ms,
            "total_input_tokens": self.total_input_tokens,
            "total_output_tokens": self.total_output_tokens,
            "estimated_cost_usd": self.estimated_cost_usd,
            "actual_cost_usd": self.actual_cost_usd,
            "metric_origin_counts": self.metric_origin_counts,
        }


@dataclass(frozen=True)
class CategoryExecutionStats:
    """Observed execution economics, failure distributions, and recovery metrics by category."""

    category: str
    risk_level: str
    total_tasks: int = 0
    completed_tasks: int = 0
    task_success_rate: float = 0.0
    verification_failure_count: int = 0
    corrupted_state_failure_count: int = 0
    security_failure_count: int = 0
    infrastructure_failure_count: int = 0
    unknown_failure_count: int = 0
    total_retries: int = 0
    avg_retries_per_task: float = 0.0
    repair_attempts: int = 0
    repair_successes: int = 0
    repair_success_rate: float = 0.0
    total_cost_usd: float = 0.0
    avg_cost_per_completed_task: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "category": self.category,
            "risk_level": self.risk_level,
            "total_tasks": self.total_tasks,
            "completed_tasks": self.completed_tasks,
            "task_success_rate": self.task_success_rate,
            "verification_failure_count": self.verification_failure_count,
            "corrupted_state_failure_count": self.corrupted_state_failure_count,
            "security_failure_count": self.security_failure_count,
            "infrastructure_failure_count": self.infrastructure_failure_count,
            "unknown_failure_count": self.unknown_failure_count,
            "total_retries": self.total_retries,
            "avg_retries_per_task": self.avg_retries_per_task,
            "repair_attempts": self.repair_attempts,
            "repair_successes": self.repair_successes,
            "repair_success_rate": self.repair_success_rate,
            "total_cost_usd": self.total_cost_usd,
            "avg_cost_per_completed_task": self.avg_cost_per_completed_task,
        }


@dataclass(frozen=True)
class OptimizationRecommendation:
    """Immutable advisory recommendation grounded strictly in observed historical execution evidence."""

    recommendation_id: str = field(default_factory=lambda: f"REC-{uuid.uuid4().hex[:10]}")
    project_id: str = ""
    graph_version: int = 1
    task_id: str | None = None
    task_category: str = "UNKNOWN"
    risk_level: str = "HIGH_RISK"
    current_provider: str = ""
    current_model: str = ""
    proposed_provider: str | None = None
    proposed_model: str | None = None
    observation_count: int = 0
    observed_success_rate: float = 0.0
    observed_cost_usd: float = 0.0
    observed_avg_latency_ms: float = 0.0
    confidence: EvidenceConfidence = EvidenceConfidence.INSUFFICIENT_EVIDENCE
    rationale: str = ""
    constraints: tuple[str, ...] = ()
    routing_policy_version: str = "v1.0.0"
    is_advisory_only: bool = True
    created_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "recommendation_id": self.recommendation_id,
            "project_id": self.project_id,
            "graph_version": self.graph_version,
            "task_id": self.task_id,
            "task_category": self.task_category,
            "risk_level": self.risk_level,
            "current_provider": self.current_provider,
            "current_model": self.current_model,
            "proposed_provider": self.proposed_provider,
            "proposed_model": self.proposed_model,
            "observation_count": self.observation_count,
            "observed_success_rate": self.observed_success_rate,
            "observed_cost_usd": self.observed_cost_usd,
            "observed_avg_latency_ms": self.observed_avg_latency_ms,
            "confidence": self.confidence.value,
            "rationale": self.rationale,
            "constraints": list(self.constraints),
            "routing_policy_version": self.routing_policy_version,
            "is_advisory_only": self.is_advisory_only,
            "created_at": self.created_at,
        }


@dataclass(frozen=True)
class ExecutionIntelligenceReport:
    """Immutable comprehensive analytical report summarizing execution economics, reliability, and advisory guidance."""

    report_id: str = field(default_factory=lambda: f"REP-{uuid.uuid4().hex[:10]}")
    project_id: str = ""
    graph_version: int = 1
    analysis_policy_version: str = "v1.0.0"
    provider_stats: dict[str, ProviderPerformanceStats] = field(default_factory=dict)
    category_stats: dict[str, CategoryExecutionStats] = field(default_factory=dict)
    total_model_invocations: int = 0
    total_spend_usd: float = 0.0
    total_tokens: int = 0
    retry_spend_usd: float = 0.0
    repair_spend_usd: float = 0.0
    recommendations: tuple[OptimizationRecommendation, ...] = ()
    created_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "report_id": self.report_id,
            "project_id": self.project_id,
            "graph_version": self.graph_version,
            "analysis_policy_version": self.analysis_policy_version,
            "provider_stats": {k: v.to_dict() for k, v in self.provider_stats.items()},
            "category_stats": {k: v.to_dict() for k, v in self.category_stats.items()},
            "total_model_invocations": self.total_model_invocations,
            "total_spend_usd": self.total_spend_usd,
            "total_tokens": self.total_tokens,
            "retry_spend_usd": self.retry_spend_usd,
            "repair_spend_usd": self.repair_spend_usd,
            "recommendations": [r.to_dict() for r in self.recommendations],
            "created_at": self.created_at,
        }
