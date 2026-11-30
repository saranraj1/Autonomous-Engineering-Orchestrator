"""Execution intelligence, performance optimization, and evidence-grounded adaptation package."""

from src.intelligence.models import (
    EvidenceConfidence,
    EvidenceWindow,
    ProviderPerformanceStats,
    CategoryExecutionStats,
    OptimizationRecommendation,
    ExecutionIntelligenceReport,
    InsufficientEvidenceError,
    InvalidAnalyticalPolicyError,
    RecommendationAuthorityViolationError,
)
from src.intelligence.analyzer import ExecutionIntelligenceEngine

__all__ = [
    "EvidenceConfidence",
    "EvidenceWindow",
    "ProviderPerformanceStats",
    "CategoryExecutionStats",
    "OptimizationRecommendation",
    "ExecutionIntelligenceReport",
    "InsufficientEvidenceError",
    "InvalidAnalyticalPolicyError",
    "RecommendationAuthorityViolationError",
    "ExecutionIntelligenceEngine",
]
