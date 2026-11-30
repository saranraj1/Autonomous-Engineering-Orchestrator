"""Auxiliary reasoning offline benchmarking and evaluation subsystem."""

from src.benchmarking.datasets import compute_dataset_hash, get_canonical_dataset
from src.benchmarking.engine import BenchmarkExecutionEngine
from src.benchmarking.evaluators import (
    BenchmarkEvaluator,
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
    EvaluationMetricName,
    compute_canonical_scorecard_hash,
)

__all__ = [
    "BenchmarkCase",
    "BenchmarkDataset",
    "BenchmarkScorecard",
    "CaseEvaluationScore",
    "EvaluationMetricName",
    "compute_canonical_scorecard_hash",
    "get_canonical_dataset",
    "compute_dataset_hash",
    "BenchmarkEvaluator",
    "ExtractionSummaryEvaluator",
    "LogCompressionEvaluator",
    "DiagnosticAnalysisEvaluator",
    "get_evaluator_for_category",
    "BenchmarkExecutionEngine",
]
