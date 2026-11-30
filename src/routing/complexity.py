"""Task complexity analysis and multi-factor difficulty prediction for dynamic routing."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import re
from typing import Any, Dict, List, Optional

from src.tasks.models import Task, TaskPriority


class ComplexityTier(str, Enum):
    """Normalized complexity tiers for engineering tasks."""

    TRIVIAL = "TRIVIAL"      # 0.0 <= score < 0.25 (e.g., typos, formatting, docstrings, single constant)
    STANDARD = "STANDARD"    # 0.25 <= score < 0.60 (e.g., unit test addition, standard CRUD method)
    COMPLEX = "COMPLEX"      # 0.60 <= score < 0.85 (e.g., multi-file refactor, state machine logic)
    CRITICAL = "CRITICAL"    # 0.85 <= score <= 1.00 (e.g., distributed consensus, crypto, auth boundary, schema change)


@dataclass(frozen=True)
class ComplexityAssessment:
    """Detailed complexity evaluation breakdown for a task."""

    score: float
    tier: ComplexityTier
    factors: Dict[str, float] = field(default_factory=dict)
    rationale: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "score": round(self.score, 4),
            "tier": self.tier.value,
            "factors": {k: round(v, 4) for k, v in self.factors.items()},
            "rationale": self.rationale,
        }


class TaskComplexityAnalyzer:
    """Evaluates task difficulty using lexical analysis, structural depth, token volume, and failure history."""

    # Lexical patterns for difficulty tiers
    _CRITICAL_KEYWORDS = re.compile(
        r"\b(distributed|concurrency|race condition|deadlock|crypto|hmac|signature|"
        r"consensus|lease|skip locked|transactional|migration|schema|auth|security|"
        r"sandbox|isolation|quarantine|token gate|reparse point|kernel)\b",
        re.IGNORECASE,
    )
    _COMPLEX_KEYWORDS = re.compile(
        r"\b(refactor|state machine|orchestration|protocol|parser|ast|pipeline|"
        r"lifecycle|watchdog|reconciliation|adapter|multi-node|clustering|circuit breaker)\b",
        re.IGNORECASE,
    )
    _TRIVIAL_KEYWORDS = re.compile(
        r"\b(typo|formatting|docstring|comment|readme|rename variable|clean imports|"
        r"bump version|license|todo comment|lint)\b",
        re.IGNORECASE,
    )

    def analyze_task(self, task: Task, context: Optional[Dict[str, Any]] = None) -> ComplexityAssessment:
        """Computes continuous complexity score in [0.0, 1.0] and categorizes into ComplexityTier."""
        factors: Dict[str, float] = {}
        rationale_parts: List[str] = []

        # 1. Lexical difficulty analysis
        combined_text = f"{task.title} {task.description}"
        if task.acceptance_criteria:
            combined_text += " " + " ".join(task.acceptance_criteria)

        critical_matches = len(self._CRITICAL_KEYWORDS.findall(combined_text))
        complex_matches = len(self._COMPLEX_KEYWORDS.findall(combined_text))
        trivial_matches = len(self._TRIVIAL_KEYWORDS.findall(combined_text))

        if critical_matches > 0:
            lexical_score = min(1.0, 0.70 + (critical_matches * 0.10))
            rationale_parts.append(f"Matched {critical_matches} critical engineering keyword(s)")
        elif complex_matches > 0:
            lexical_score = min(0.80, 0.45 + (complex_matches * 0.08))
            rationale_parts.append(f"Matched {complex_matches} complex architectural keyword(s)")
        elif trivial_matches > 0:
            lexical_score = max(0.05, 0.20 - (trivial_matches * 0.05))
            rationale_parts.append(f"Matched {trivial_matches} trivial maintenance keyword(s)")
        else:
            lexical_score = 0.40  # Neutral baseline
            rationale_parts.append("Neutral lexical density")

        factors["lexical"] = lexical_score

        # 2. Scope & target files factor
        target_files = []
        if task.metadata:
            target_files = task.metadata.get("target_files") or task.metadata.get("suspect_files") or []
        file_count = len(target_files) if isinstance(target_files, list) else 1

        if file_count > 5:
            scope_score = 0.90
            rationale_parts.append(f"Broad file blast-radius ({file_count} target files)")
        elif file_count > 2:
            scope_score = 0.65
            rationale_parts.append(f"Multi-file blast-radius ({file_count} target files)")
        elif file_count == 1:
            scope_score = 0.35
        else:
            scope_score = 0.30
        factors["scope"] = scope_score

        # 3. Dependency depth & priority factor
        depth = getattr(task, "discovery_depth", 0)
        prio_weight = {
            TaskPriority.CRITICAL: 0.95,
            TaskPriority.HIGH: 0.75,
            TaskPriority.MEDIUM: 0.45,
            TaskPriority.LOW: 0.20,
        }.get(task.priority, 0.45)

        depth_score = min(1.0, 0.30 + (depth * 0.15))
        factors["depth_and_priority"] = (prio_weight * 0.6) + (depth_score * 0.4)

        # 4. Attempt / failure penalty
        attempt_count = getattr(task, "attempt_count", 0)
        if attempt_count > 0:
            failure_penalty = min(0.30, attempt_count * 0.15)
            factors["failure_penalty"] = failure_penalty
            rationale_parts.append(f"Prior failed attempts ({attempt_count}) elevated difficulty")
        else:
            factors["failure_penalty"] = 0.0

        # Weighted composite score calculation
        # Base weights: Lexical 40%, Scope 30%, Priority/Depth 30% + Failure penalty
        base_score = (
            factors["lexical"] * 0.40
            + factors["scope"] * 0.30
            + factors["depth_and_priority"] * 0.30
            + factors["failure_penalty"]
        )
        final_score = max(0.0, min(1.0, base_score))

        # Explicit priority-keyword boost for critical engineering initiatives
        if task.priority == TaskPriority.CRITICAL and critical_matches >= 2:
            final_score = max(final_score, 0.88)

        # Assign ComplexityTier
        if final_score >= 0.85:
            tier = ComplexityTier.CRITICAL
        elif final_score >= 0.60:
            tier = ComplexityTier.COMPLEX
        elif final_score >= 0.25:
            tier = ComplexityTier.STANDARD
        else:
            tier = ComplexityTier.TRIVIAL

        return ComplexityAssessment(
            score=final_score,
            tier=tier,
            factors=factors,
            rationale="; ".join(rationale_parts),
        )
