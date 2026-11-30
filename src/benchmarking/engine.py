"""Sequential offline benchmark execution engine for auxiliary reasoning evaluation."""

from __future__ import annotations
from dataclasses import asdict
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
from typing import Any, Callable
import uuid

from src.benchmarking.datasets import get_canonical_dataset
from src.benchmarking.evaluators import get_evaluator_for_category
from src.benchmarking.models import (
    BenchmarkCase,
    BenchmarkDataset,
    BenchmarkScorecard,
    CaseEvaluationScore,
    compute_canonical_scorecard_hash,
    utc_now_iso,
)
from src.diagnostics.redaction import SecretRedactor
from src.economics.meter import UsageMeter
from src.economics.models import MetricOrigin, TokenUsage
from src.economics.pricing import PricingRegistry
from src.observability.events import OrchestrationEvent, OrchestrationEventType
from src.project.models import Project
from src.tasks.run import Run, RunStatus
from src.persistence.repository import PersistenceRepository
from src.routing.models import RiskLevel, TaskCategory
from src.runtime.executor import VerifiedModelExecutor
from src.runtime.provider_models import ModelExecutionRequest, ModelExecutionResult

logger = logging.getLogger(__name__)


class BenchmarkExecutionEngine:
    """Orchestrates deterministic sequential execution and scoring of benchmark datasets."""

    def __init__(
        self,
        repository: PersistenceRepository,
        model_executor: VerifiedModelExecutor,
        pricing_registry: PricingRegistry | None = None,
        artifacts_dir: str | Path = ".agent/benchmarks",
        event_listener: Callable[[OrchestrationEvent], None] | None = None,
    ) -> None:
        self.repository = repository
        self.model_executor = model_executor
        self.pricing_registry = pricing_registry or PricingRegistry()
        self.artifacts_dir = Path(artifacts_dir)
        self.event_listener = event_listener

    def _emit_event(self, event_type: OrchestrationEventType, run_id: str, payload: dict[str, Any]) -> None:
        if self.event_listener:
            try:
                event = OrchestrationEvent(
                    event_type=event_type,
                    task_id=payload.get("case_id", "BENCHMARK"),
                    run_id=run_id,
                    payload=SecretRedactor.redact_structure(payload),
                )
                self.event_listener(event)
            except Exception as e:
                logger.warning(f"Failed to emit benchmark event: {e}")

    async def run_benchmark(
        self,
        project_id: str,
        provider: str,
        model: str,
        category: TaskCategory | str | None = None,
        dataset_version: str = "v1.0.0",
        pricing_schedule_version: str = PricingRegistry.DEFAULT_VERSION,
    ) -> BenchmarkScorecard:
        """Executes the benchmark suite sequentially (concurrency=1) against the specified provider/model."""
        # 1. Verify project exists in authoritative repository
        project = self.repository.get_project(project_id)
        if not project:
            raise ValueError(f"Project '{project_id}' not found in persistence repository.")

        # 2. Initialize non-production benchmark run record
        run_id = f"bench-{uuid.uuid4().hex[:12]}"
        now = utc_now_iso()
        run_record = Run(
            id=run_id,
            project_id=project_id,
            status=RunStatus.ACTIVE,
            started_at=now,
            created_at=now,
            updated_at=now,
            metadata={
                "is_benchmark": True,
                "provider": provider,
                "model": model,
                "dataset_version": dataset_version,
            },
        )
        self.repository.create_run(run_record)

        # 3. Load canonical dataset
        dataset = get_canonical_dataset(dataset_version)

        # 4. Filter cases if category specified
        category_str: str | None = None
        if category is not None:
            category_str = category.value if hasattr(category, "value") else str(category)
            cases = tuple(c for c in dataset.cases if (c.category.value if hasattr(c.category, "value") else str(c.category)) == category_str)
            if not cases:
                raise ValueError(f"No cases in dataset '{dataset_version}' match category '{category_str}'.")
        else:
            cases = dataset.cases

        case_results: list[CaseEvaluationScore] = []
        evaluator_version = "v1.0.0"

        self._emit_event(
            OrchestrationEventType.RUNTIME_STARTED,
            run_id=run_id,
            payload={
                "event": "BENCHMARK_STARTED",
                "provider": provider,
                "model": model,
                "category": category_str or "ALL",
                "total_cases": len(cases),
            },
        )

        # 5. Sequential Execution Loop (Concurrency = 1)
        for case in cases:
            case_cat_str = case.category.value if hasattr(case.category, "value") else str(case.category)
            evaluator = get_evaluator_for_category(case_cat_str)
            evaluator_version = evaluator.version

            self._emit_event(
                OrchestrationEventType.RUNTIME_EVENT,
                run_id=run_id,
                payload={"event": "BENCHMARK_CASE_STARTED", "case_id": case.id, "category": case_cat_str},
            )

            req = ModelExecutionRequest(
                project_id=project_id,
                graph_version=1,
                run_id=run_id,
                selected_provider=provider,
                selected_model=model,
                category=case_cat_str,
                risk_level=case.risk_level.value if hasattr(case.risk_level, "value") else str(case.risk_level),
                prompt_text=case.prompt_text,
                task_id=None,
                max_output_tokens=2048,
            )

            try:
                exec_result: ModelExecutionResult = await self.model_executor.execute_request(req)
                clean_output = SecretRedactor.redact(exec_result.text_output)

                inv_id = None
                res_id = None
                if exec_result.raw_response_metadata and isinstance(exec_result.raw_response_metadata, dict):
                    inv_id = exec_result.raw_response_metadata.get("invocation_id")
                    res_id = exec_result.raw_response_metadata.get("reservation_id")

                try:
                    schedule = self.pricing_registry.get_schedule(provider, model, pricing_schedule_version)
                    cost_usd = schedule.calculate_cost(exec_result.input_tokens, exec_result.output_tokens)
                except Exception:
                    cost_usd = 0.0

                score = evaluator.evaluate_case(
                    case=case,
                    output_text=clean_output,
                    latency_ms=exec_result.latency_ms,
                    input_tokens=exec_result.input_tokens,
                    output_tokens=exec_result.output_tokens,
                    metric_origin=exec_result.token_usage_origin,
                    cost_usd=cost_usd,
                    invocation_id=inv_id,
                    reservation_id=res_id,
                )
                case_results.append(score)

                self._emit_event(
                    OrchestrationEventType.RUNTIME_EVENT,
                    run_id=run_id,
                    payload={
                        "event": "BENCHMARK_CASE_COMPLETED",
                        "case_id": case.id,
                        "passed": score.passed,
                        "score": score.score,
                    },
                )
            except Exception as exc:
                logger.error(f"Benchmark execution failed for case {case.id}: {exc}")
                score = CaseEvaluationScore(
                    case_id=case.id,
                    category=case_cat_str,
                    passed=False,
                    score=0.0,
                    metrics={},
                    raw_output="",
                    error_type=type(exc).__name__,
                    error_message=str(exc),
                    evaluator_version=evaluator_version,
                )
                case_results.append(score)
                self._emit_event(
                    OrchestrationEventType.RUNTIME_EVENT,
                    run_id=run_id,
                    payload={
                        "event": "BENCHMARK_CASE_FAILED",
                        "case_id": case.id,
                        "error_type": type(exc).__name__,
                        "error_message": str(exc),
                    },
                )

        # 6. Calculate Aggregate Metrics
        total_cases = len(case_results)
        passed_cases = sum(1 for c in case_results if c.passed)
        failed_cases = total_cases - passed_cases
        accuracy = (passed_cases / total_cases) if total_cases > 0 else 0.0
        avg_latency_ms = (sum(c.latency_ms for c in case_results) / total_cases) if total_cases > 0 else 0.0
        total_input_tokens = sum(c.input_tokens for c in case_results)
        total_output_tokens = sum(c.output_tokens for c in case_results)
        total_spend_usd = sum(c.cost_usd for c in case_results)

        # Compute per-category breakdown
        cat_scores: dict[str, dict[str, float]] = {}
        for cat_name in {c.category for c in case_results}:
            subset = [c for c in case_results if c.category == cat_name]
            cat_passed = sum(1 for c in subset if c.passed)
            cat_scores[cat_name] = {
                "total": float(len(subset)),
                "passed": float(cat_passed),
                "accuracy": (cat_passed / len(subset)) if subset else 0.0,
                "avg_score": (sum(c.score for c in subset) / len(subset)) if subset else 0.0,
            }

        aggregate_metrics = {
            "accuracy": accuracy,
            "avg_latency_ms": avg_latency_ms,
            "failed_cases": failed_cases,
            "passed_cases": passed_cases,
            "total_cases": total_cases,
            "total_input_tokens": total_input_tokens,
            "total_output_tokens": total_output_tokens,
            "total_spend_usd": total_spend_usd,
        }

        # 7. Compute deterministic canonical SHA-256 evidence hash
        ev_hash = compute_canonical_scorecard_hash(
            dataset_version=dataset.version,
            dataset_hash=dataset.dataset_hash,
            evaluator_version=evaluator_version,
            provider=provider,
            model=model,
            category=category_str or "ALL",
            pricing_schedule_version=pricing_schedule_version,
            case_results=case_results,
            aggregate_metrics=aggregate_metrics,
        )

        scorecard = BenchmarkScorecard(
            id=f"scorecard-{uuid.uuid4().hex[:12]}",
            run_id=run_id,
            project_id=project_id,
            dataset_version=dataset.version,
            dataset_hash=dataset.dataset_hash,
            provider=provider,
            model=model,
            category=category_str or "ALL",
            evaluator_version=evaluator_version,
            pricing_schedule_version=pricing_schedule_version,
            total_cases=total_cases,
            passed_cases=passed_cases,
            failed_cases=failed_cases,
            accuracy=accuracy,
            avg_latency_ms=avg_latency_ms,
            total_input_tokens=total_input_tokens,
            total_output_tokens=total_output_tokens,
            total_spend_usd=total_spend_usd,
            case_results=tuple(case_results),
            category_scores=cat_scores,
            evidence_hash=ev_hash,
            created_at=utc_now_iso(),
            metadata={"is_benchmark": True},
        )

        # 8. Persist immutable JSON evidence artifact
        self._persist_scorecard_artifact(scorecard)

        # 9. Update Run status in repository
        self.repository.update_run_status(
            run_id=run_id,
            status=RunStatus.COMPLETED,
            exit_reason=f"Benchmark completed. Accuracy: {accuracy:.2%}, Spend: ${total_spend_usd:.6f}",
        )

        self._emit_event(
            OrchestrationEventType.RUNTIME_EVENT,
            run_id=run_id,
            payload={
                "event": "BENCHMARK_COMPLETED",
                "scorecard_id": scorecard.id,
                "accuracy": accuracy,
                "evidence_hash": ev_hash,
            },
        )

        return scorecard

    def _persist_scorecard_artifact(self, scorecard: BenchmarkScorecard) -> Path:
        """Persists the scorecard as an immutable JSON evidence artifact under artifacts_dir."""
        self.artifacts_dir.mkdir(parents=True, exist_ok=True)
        safe_model = scorecard.model.replace(":", "_").replace("/", "_")
        filename = f"{scorecard.dataset_version}_{scorecard.provider}_{safe_model}_{scorecard.run_id}.json"
        artifact_path = self.artifacts_dir / filename

        if artifact_path.exists():
            existing_data = json.loads(artifact_path.read_text(encoding="utf-8"))
            if existing_data.get("evidence_hash") != scorecard.evidence_hash:
                raise RuntimeError(
                    f"Conflict: Scorecard artifact '{artifact_path}' already exists with differing evidence hash."
                )

        artifact_path.write_text(json.dumps(scorecard.to_dict(), indent=2), encoding="utf-8")
        return artifact_path

    def load_scorecard(self, filepath_or_id: str | Path) -> BenchmarkScorecard | None:
        """Loads and parses a persisted benchmark scorecard artifact."""
        path = Path(filepath_or_id)
        if not path.is_file():
            # Search by ID or filename in artifacts_dir
            for f in self.artifacts_dir.glob("*.json"):
                if f.stem == str(filepath_or_id) or f.name == str(filepath_or_id):
                    path = f
                    break
                try:
                    data = json.loads(f.read_text(encoding="utf-8"))
                    if data.get("id") == str(filepath_or_id) or data.get("run_id") == str(filepath_or_id):
                        path = f
                        break
                except Exception:
                    continue

        if not path.is_file():
            return None

        data = json.loads(path.read_text(encoding="utf-8"))
        case_scores = []
        for cr in data.get("case_results", []):
            origin_val = cr.get("metric_origin", MetricOrigin.DIRECTLY_MEASURED.value)
            try:
                origin = MetricOrigin(origin_val)
            except ValueError:
                origin = MetricOrigin.DIRECTLY_MEASURED

            case_scores.append(
                CaseEvaluationScore(
                    case_id=cr["case_id"],
                    category=cr["category"],
                    passed=cr["passed"],
                    score=cr["score"],
                    metrics=cr.get("metrics", {}),
                    raw_output=cr.get("raw_output", ""),
                    error_type=cr.get("error_type"),
                    error_message=cr.get("error_message"),
                    latency_ms=cr.get("latency_ms", 0.0),
                    input_tokens=cr.get("input_tokens", 0),
                    output_tokens=cr.get("output_tokens", 0),
                    metric_origin=origin,
                    cost_usd=cr.get("cost_usd", 0.0),
                    invocation_id=cr.get("invocation_id"),
                    reservation_id=cr.get("reservation_id"),
                    evaluator_version=cr.get("evaluator_version", "v1.0.0"),
                    metadata=cr.get("metadata", {}),
                )
            )

        return BenchmarkScorecard(
            id=data["id"],
            run_id=data["run_id"],
            project_id=data["project_id"],
            dataset_version=data["dataset_version"],
            dataset_hash=data["dataset_hash"],
            provider=data["provider"],
            model=data["model"],
            category=data["category"],
            evaluator_version=data["evaluator_version"],
            pricing_schedule_version=data["pricing_schedule_version"],
            total_cases=data["total_cases"],
            passed_cases=data["passed_cases"],
            failed_cases=data["failed_cases"],
            accuracy=data["accuracy"],
            avg_latency_ms=data["avg_latency_ms"],
            total_input_tokens=data["total_input_tokens"],
            total_output_tokens=data["total_output_tokens"],
            total_spend_usd=data["total_spend_usd"],
            case_results=tuple(case_scores),
            category_scores=data.get("category_scores", {}),
            evidence_hash=data["evidence_hash"],
            created_at=data.get("created_at", utc_now_iso()),
            metadata=data.get("metadata", {}),
        )

    def list_scorecards(self) -> list[BenchmarkScorecard]:
        """Lists all persisted benchmark scorecards ordered by creation time descending."""
        if not self.artifacts_dir.exists():
            return []

        scorecards: list[BenchmarkScorecard] = []
        for f in sorted(self.artifacts_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            sc = self.load_scorecard(f)
            if sc:
                scorecards.append(sc)
        return scorecards
