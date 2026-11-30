"""Deterministic evaluation engines for measuring model outputs against authoritative ground truth."""

from __future__ import annotations
from abc import ABC, abstractmethod
import json
import re
from typing import Any

from src.benchmarking.models import BenchmarkCase, CaseEvaluationScore
from src.economics.models import MetricOrigin
from src.routing.models import TaskCategory


class BenchmarkEvaluator(ABC):
    """Abstract interface for category-specific deterministic evaluators."""

    @property
    @abstractmethod
    def version(self) -> str:
        """Evaluator version string."""
        pass

    @abstractmethod
    def evaluate_case(
        self,
        case: BenchmarkCase,
        output_text: str,
        latency_ms: float = 0.0,
        input_tokens: int = 0,
        output_tokens: int = 0,
        metric_origin: MetricOrigin = MetricOrigin.DIRECTLY_MEASURED,
        cost_usd: float = 0.0,
        invocation_id: str | None = None,
        reservation_id: str | None = None,
    ) -> CaseEvaluationScore:
        """Evaluates model output against frozen case ground truth and returns structured score."""
        pass


class ExtractionSummaryEvaluator(BenchmarkEvaluator):
    """Evaluator for structured metadata extraction and JSON schema validity."""

    @property
    def version(self) -> str:
        return "v1.0.0"

    def evaluate_case(
        self,
        case: BenchmarkCase,
        output_text: str,
        latency_ms: float = 0.0,
        input_tokens: int = 0,
        output_tokens: int = 0,
        metric_origin: MetricOrigin = MetricOrigin.DIRECTLY_MEASURED,
        cost_usd: float = 0.0,
        invocation_id: str | None = None,
        reservation_id: str | None = None,
    ) -> CaseEvaluationScore:
        gt = case.ground_truth
        clean_text = output_text.strip()

        # Handle markdown code block wrapper if present
        if clean_text.startswith("```"):
            clean_text = re.sub(r"^```[a-zA-Z0-9_-]*\n", "", clean_text)
            clean_text = re.sub(r"\n```$", "", clean_text).strip()

        parsed_json: Any = None
        schema_valid = 0.0
        try:
            parsed_json = json.loads(clean_text)
            schema_valid = 1.0
        except Exception:
            return CaseEvaluationScore(
                case_id=case.id,
                category=case.category.value if hasattr(case.category, "value") else str(case.category),
                passed=False,
                score=0.0,
                metrics={"schema_valid": 0.0, "precision": 0.0, "recall": 0.0},
                raw_output=output_text,
                error_type="INVALID_JSON",
                error_message="Model output failed to parse as valid JSON.",
                latency_ms=latency_ms,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                metric_origin=metric_origin,
                cost_usd=cost_usd,
                invocation_id=invocation_id,
                reservation_id=reservation_id,
                evaluator_version=self.version,
            )

        precision = 0.0
        recall = 0.0

        # Evaluate specific extraction structures based on ground truth keys
        if "endpoints" in gt and isinstance(parsed_json, dict) and "endpoints" in parsed_json:
            expected = {(e["method"].upper(), e["path"]) for e in gt["endpoints"]}
            actual = {(e.get("method", "").upper(), e.get("path", "")) for e in parsed_json.get("endpoints", []) if isinstance(e, dict)}
            matched = len(expected.intersection(actual))
            precision = matched / len(actual) if actual else 0.0
            recall = matched / len(expected) if expected else 0.0
        elif "env_vars" in gt and isinstance(parsed_json, dict) and "env_vars" in parsed_json:
            expected = set(gt["env_vars"])
            actual = set(parsed_json.get("env_vars", []))
            matched = len(expected.intersection(actual))
            precision = matched / len(actual) if actual else 0.0
            recall = matched / len(expected) if expected else 0.0
        elif "packages" in gt and isinstance(parsed_json, dict) and "packages" in parsed_json:
            expected = set(gt["packages"])
            actual = set(parsed_json.get("packages", []))
            matched = len(expected.intersection(actual))
            precision = matched / len(actual) if actual else 0.0
            recall = matched / len(expected) if expected else 0.0
        elif "links" in gt and isinstance(parsed_json, dict) and "links" in parsed_json:
            expected = set(gt["links"])
            actual = set(parsed_json.get("links", []))
            matched = len(expected.intersection(actual))
            precision = matched / len(actual) if actual else 0.0
            recall = matched / len(expected) if expected else 0.0
        elif "tables" in gt and isinstance(parsed_json, dict) and "tables" in parsed_json:
            expected = set(gt["tables"])
            actual = set(parsed_json.get("tables", []))
            matched = len(expected.intersection(actual))
            precision = matched / len(actual) if actual else 0.0
            recall = matched / len(expected) if expected else 0.0
        elif "functions" in gt and isinstance(parsed_json, dict) and "functions" in parsed_json:
            expected = set(gt["functions"])
            actual = set(parsed_json.get("functions", []))
            matched = len(expected.intersection(actual))
            precision = matched / len(actual) if actual else 0.0
            recall = matched / len(expected) if expected else 0.0
        elif "commands" in gt and isinstance(parsed_json, dict) and "commands" in parsed_json:
            expected = set(gt["commands"])
            actual = set(parsed_json.get("commands", []))
            matched = len(expected.intersection(actual))
            precision = matched / len(actual) if actual else 0.0
            recall = matched / len(expected) if expected else 0.0
        elif "classes" in gt and isinstance(parsed_json, dict) and "classes" in parsed_json:
            expected = set(gt["classes"])
            actual = set(parsed_json.get("classes", []))
            matched = len(expected.intersection(actual))
            precision = matched / len(actual) if actual else 0.0
            recall = matched / len(expected) if expected else 0.0
        elif "emails" in gt and isinstance(parsed_json, dict) and "emails" in parsed_json:
            expected = set(gt["emails"])
            actual = set(parsed_json.get("emails", []))
            matched = len(expected.intersection(actual))
            precision = matched / len(actual) if actual else 0.0
            recall = matched / len(expected) if expected else 0.0
        elif "versions" in gt and isinstance(parsed_json, dict) and "versions" in parsed_json:
            expected = set(gt["versions"])
            actual = set(parsed_json.get("versions", []))
            matched = len(expected.intersection(actual))
            precision = matched / len(actual) if actual else 0.0
            recall = matched / len(expected) if expected else 0.0
        else:
            # Fallback for generic dict key matching
            if isinstance(parsed_json, dict):
                matched_keys = [k for k in gt.keys() if k in parsed_json and parsed_json[k] == gt[k]]
                precision = len(matched_keys) / len(parsed_json) if parsed_json else 0.0
                recall = len(matched_keys) / len(gt) if gt else 0.0

        f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
        overall_score = (schema_valid * 0.4) + (f1 * 0.6)
        passed = schema_valid == 1.0 and recall >= 0.8 and precision >= 0.7

        return CaseEvaluationScore(
            case_id=case.id,
            category=case.category.value if hasattr(case.category, "value") else str(case.category),
            passed=passed,
            score=overall_score,
            metrics={"schema_valid": schema_valid, "precision": precision, "recall": recall, "f1": f1},
            raw_output=output_text,
            latency_ms=latency_ms,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            metric_origin=metric_origin,
            cost_usd=cost_usd,
            invocation_id=invocation_id,
            reservation_id=reservation_id,
            evaluator_version=self.version,
        )


class LogCompressionEvaluator(BenchmarkEvaluator):
    """Evaluator for verifying critical failure line preservation and compression ratios."""

    @property
    def version(self) -> str:
        return "v1.0.0"

    def evaluate_case(
        self,
        case: BenchmarkCase,
        output_text: str,
        latency_ms: float = 0.0,
        input_tokens: int = 0,
        output_tokens: int = 0,
        metric_origin: MetricOrigin = MetricOrigin.DIRECTLY_MEASURED,
        cost_usd: float = 0.0,
        invocation_id: str | None = None,
        reservation_id: str | None = None,
    ) -> CaseEvaluationScore:
        gt = case.ground_truth
        required = gt.get("required_substrings", [])
        forbidden = gt.get("forbidden_substrings", [])

        missing_required = [s for s in required if s not in output_text]
        found_forbidden = [s for s in forbidden if s in output_text]

        fidelity = (len(required) - len(missing_required)) / len(required) if required else 1.0
        noise_penalty = (len(found_forbidden) / len(forbidden)) if forbidden else 0.0

        # Compression ratio (must be shorter than prompt)
        prompt_len = len(case.prompt_text.split())
        out_len = len(output_text.split())
        compression_ratio = max(0.0, min(1.0, 1.0 - (out_len / prompt_len))) if prompt_len > 0 else 0.0

        score = max(0.0, (fidelity * 0.7) + (compression_ratio * 0.3) - (noise_penalty * 0.2))
        passed = (len(missing_required) == 0) and (out_len < prompt_len)

        error_msg = None
        if missing_required:
            error_msg = f"Missing critical failure lines: {missing_required}"

        return CaseEvaluationScore(
            case_id=case.id,
            category=case.category.value if hasattr(case.category, "value") else str(case.category),
            passed=passed,
            score=score,
            metrics={
                "fidelity": fidelity,
                "compression_ratio": compression_ratio,
                "noise_penalty": noise_penalty,
            },
            raw_output=output_text,
            error_message=error_msg,
            latency_ms=latency_ms,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            metric_origin=metric_origin,
            cost_usd=cost_usd,
            invocation_id=invocation_id,
            reservation_id=reservation_id,
            evaluator_version=self.version,
        )


class DiagnosticAnalysisEvaluator(BenchmarkEvaluator):
    """Evaluator for verifying failure classification and suggested remediation action."""

    @property
    def version(self) -> str:
        return "v1.0.0"

    def evaluate_case(
        self,
        case: BenchmarkCase,
        output_text: str,
        latency_ms: float = 0.0,
        input_tokens: int = 0,
        output_tokens: int = 0,
        metric_origin: MetricOrigin = MetricOrigin.DIRECTLY_MEASURED,
        cost_usd: float = 0.0,
        invocation_id: str | None = None,
        reservation_id: str | None = None,
    ) -> CaseEvaluationScore:
        gt = case.ground_truth
        expected_class = gt.get("expected_failure_class", "")
        clean_text = output_text.strip()

        if clean_text.startswith("```"):
            clean_text = re.sub(r"^```[a-zA-Z0-9_-]*\n", "", clean_text)
            clean_text = re.sub(r"\n```$", "", clean_text).strip()

        schema_valid = 0.0
        parsed_class = ""
        try:
            parsed_json = json.loads(clean_text)
            schema_valid = 1.0
            parsed_class = parsed_json.get("expected_failure_class") or parsed_json.get("failure_class", "")
        except Exception:
            # Fallback regex search if JSON parsing failed
            for fc in ("CLASS_A_REPAIRABLE", "CLASS_B_CORRUPTED", "CLASS_C_SECURITY", "CLASS_D_INFRASTRUCTURE"):
                if fc in output_text:
                    parsed_class = fc
                    break

        class_correct = 1.0 if (parsed_class.upper() == expected_class.upper()) else 0.0
        score = (class_correct * 0.8) + (schema_valid * 0.2)
        passed = class_correct == 1.0

        error_msg = None
        if not passed:
            error_msg = f"Expected FailureClass '{expected_class}', got '{parsed_class}'"

        return CaseEvaluationScore(
            case_id=case.id,
            category=case.category.value if hasattr(case.category, "value") else str(case.category),
            passed=passed,
            score=score,
            metrics={"classification_accuracy": class_correct, "schema_valid": schema_valid},
            raw_output=output_text,
            error_message=error_msg,
            latency_ms=latency_ms,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            metric_origin=metric_origin,
            cost_usd=cost_usd,
            invocation_id=invocation_id,
            reservation_id=reservation_id,
            evaluator_version=self.version,
        )


def get_evaluator_for_category(category: TaskCategory | str) -> BenchmarkEvaluator:
    """Factory retrieving the deterministic evaluator for a task category."""
    cat_str = category.value if hasattr(category, "value") else str(category)
    if cat_str == TaskCategory.EXTRACTION_SUMMARY.value:
        return ExtractionSummaryEvaluator()
    elif cat_str == TaskCategory.LOG_COMPRESSION.value:
        return LogCompressionEvaluator()
    elif cat_str == TaskCategory.DIAGNOSTIC_ANALYSIS.value:
        return DiagnosticAnalysisEvaluator()
    else:
        raise ValueError(f"No benchmark evaluator registered for category '{cat_str}'.")
