"""Domain models, evaluation scores, dataset bindings, and scorecard contracts for auxiliary benchmarking."""

from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
from typing import Any
import uuid

from src.economics.models import MetricOrigin
from src.routing.models import RiskLevel, TaskCategory, get_risk_level_for_category


def utc_now_iso() -> str:
    """Returns current UTC timestamp in ISO 8601 format."""
    return datetime.now(timezone.utc).isoformat()


class EvaluationMetricName(str, Enum):
    """Canonical evaluation metrics measured across benchmark tasks."""

    SCHEMA_VALIDITY = "SCHEMA_VALIDITY"
    EXTRACTION_PRECISION = "EXTRACTION_PRECISION"
    EXTRACTION_RECALL = "EXTRACTION_RECALL"
    COMPRESSION_FIDELITY = "COMPRESSION_FIDELITY"
    COMPRESSION_RATIO = "COMPRESSION_RATIO"
    DIAGNOSTIC_ACCURACY = "DIAGNOSTIC_ACCURACY"
    LATENCY_MS = "LATENCY_MS"
    INPUT_TOKENS = "INPUT_TOKENS"
    OUTPUT_TOKENS = "OUTPUT_TOKENS"
    COST_USD = "COST_USD"


@dataclass(frozen=True)
class BenchmarkCase:
    """Deterministic, immutable benchmark test case fixture."""

    id: str
    category: TaskCategory
    risk_level: RiskLevel
    prompt_text: str
    ground_truth: dict[str, Any]
    description: str = ""
    evaluator_version: str = "v1.0.0"
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "category": self.category.value if hasattr(self.category, "value") else str(self.category),
            "risk_level": self.risk_level.value if hasattr(self.risk_level, "value") else str(self.risk_level),
            "prompt_text": self.prompt_text,
            "ground_truth": self.ground_truth,
            "description": self.description,
            "evaluator_version": self.evaluator_version,
            "metadata": self.metadata,
        }


@dataclass(frozen=True)
class BenchmarkDataset:
    """Versioned immutable collection of benchmark cases with cryptographic dataset hash."""

    version: str
    description: str
    cases: tuple[BenchmarkCase, ...]
    dataset_hash: str
    created_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "description": self.description,
            "cases": [c.to_dict() for c in self.cases],
            "dataset_hash": self.dataset_hash,
            "created_at": self.created_at,
        }


@dataclass(frozen=True)
class CaseEvaluationScore:
    """Deterministic scoring result for an individual evaluated benchmark case."""

    case_id: str
    category: str
    passed: bool
    score: float
    metrics: dict[str, float]
    raw_output: str
    error_type: str | None = None
    error_message: str | None = None
    latency_ms: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    metric_origin: MetricOrigin = MetricOrigin.DIRECTLY_MEASURED
    cost_usd: float = 0.0
    invocation_id: str | None = None
    reservation_id: str | None = None
    evaluator_version: str = "v1.0.0"
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "category": self.category,
            "passed": self.passed,
            "score": round(self.score, 4),
            "metrics": {k: round(v, 4) for k, v in sorted(self.metrics.items())},
            "raw_output": self.raw_output,
            "error_type": self.error_type,
            "error_message": self.error_message,
            "latency_ms": round(self.latency_ms, 2),
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "metric_origin": self.metric_origin.value if hasattr(self.metric_origin, "value") else str(self.metric_origin),
            "cost_usd": round(self.cost_usd, 6),
            "invocation_id": self.invocation_id,
            "reservation_id": self.reservation_id,
            "evaluator_version": self.evaluator_version,
            "metadata": self.metadata,
        }


def compute_canonical_scorecard_hash(
    dataset_version: str,
    dataset_hash: str,
    evaluator_version: str,
    provider: str,
    model: str,
    category: str,
    pricing_schedule_version: str,
    case_results: list[CaseEvaluationScore],
    aggregate_metrics: dict[str, Any],
) -> str:
    """Computes a deterministic SHA-256 evidence hash over the normalized canonical evaluation payload."""
    canonical_cases = []
    for c in sorted(case_results, key=lambda x: x.case_id):
        case_dict = {
            "case_id": c.case_id,
            "category": c.category,
            "cost_usd": f"{c.cost_usd:.6f}",
            "error_type": c.error_type,
            "evaluator_version": c.evaluator_version,
            "input_tokens": c.input_tokens,
            "invocation_id": c.invocation_id,
            "latency_ms": f"{c.latency_ms:.2f}",
            "metric_origin": c.metric_origin.value if hasattr(c.metric_origin, "value") else str(c.metric_origin),
            "metrics": {k: f"{v:.4f}" for k, v in sorted(c.metrics.items())},
            "output_tokens": c.output_tokens,
            "passed": c.passed,
            "reservation_id": c.reservation_id,
            "score": f"{c.score:.4f}",
        }
        canonical_cases.append(case_dict)

    normalized_aggregate = {
        "accuracy": f"{float(aggregate_metrics.get('accuracy', 0.0)):.4f}",
        "avg_latency_ms": f"{float(aggregate_metrics.get('avg_latency_ms', 0.0)):.2f}",
        "failed_cases": int(aggregate_metrics.get("failed_cases", 0)),
        "passed_cases": int(aggregate_metrics.get("passed_cases", 0)),
        "total_cases": int(aggregate_metrics.get("total_cases", 0)),
        "total_input_tokens": int(aggregate_metrics.get("total_input_tokens", 0)),
        "total_output_tokens": int(aggregate_metrics.get("total_output_tokens", 0)),
        "total_spend_usd": f"{float(aggregate_metrics.get('total_spend_usd', 0.0)):.6f}",
    }

    canonical_payload = {
        "aggregate_metrics": normalized_aggregate,
        "cases": canonical_cases,
        "category": category,
        "dataset_hash": dataset_hash,
        "dataset_version": dataset_version,
        "evaluator_version": evaluator_version,
        "model": model,
        "pricing_schedule_version": pricing_schedule_version,
        "provider": provider,
    }

    canonical_json = json.dumps(canonical_payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class BenchmarkScorecard:
    """Authoritative, immutable benchmark evaluation summary artifact."""

    id: str
    run_id: str
    project_id: str
    dataset_version: str
    dataset_hash: str
    provider: str
    model: str
    category: str
    evaluator_version: str
    pricing_schedule_version: str
    total_cases: int
    passed_cases: int
    failed_cases: int
    accuracy: float
    avg_latency_ms: float
    total_input_tokens: int
    total_output_tokens: int
    total_spend_usd: float
    case_results: tuple[CaseEvaluationScore, ...]
    category_scores: dict[str, dict[str, float]]
    evidence_hash: str
    created_at: str = field(default_factory=utc_now_iso)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "run_id": self.run_id,
            "project_id": self.project_id,
            "dataset_version": self.dataset_version,
            "dataset_hash": self.dataset_hash,
            "provider": self.provider,
            "model": self.model,
            "category": self.category,
            "evaluator_version": self.evaluator_version,
            "pricing_schedule_version": self.pricing_schedule_version,
            "total_cases": self.total_cases,
            "passed_cases": self.passed_cases,
            "failed_cases": self.failed_cases,
            "accuracy": round(self.accuracy, 4),
            "avg_latency_ms": round(self.avg_latency_ms, 2),
            "total_input_tokens": self.total_input_tokens,
            "total_output_tokens": self.total_output_tokens,
            "total_spend_usd": round(self.total_spend_usd, 6),
            "case_results": [c.to_dict() for c in self.case_results],
            "category_scores": self.category_scores,
            "evidence_hash": self.evidence_hash,
            "created_at": self.created_at,
            "metadata": self.metadata,
        }
