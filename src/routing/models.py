"""Domain models, category definitions, risk tiers, and routing decision contracts."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import json
from typing import Any
import uuid


def utc_now_iso() -> str:
    """Returns current UTC timestamp in ISO 8601 format."""
    return datetime.now(timezone.utc).isoformat()


class TaskCategory(str, Enum):
    """Canonical engineering task categories for deterministic model routing."""

    SECURITY_DECISION = "SECURITY_DECISION"
    ARCHITECTURE_DESIGN = "ARCHITECTURE_DESIGN"
    DATABASE_MIGRATION = "DATABASE_MIGRATION"
    CODE_GENERATION = "CODE_GENERATION"
    VERIFICATION_EVIDENCE = "VERIFICATION_EVIDENCE"
    DIAGNOSTIC_ANALYSIS = "DIAGNOSTIC_ANALYSIS"
    LOG_COMPRESSION = "LOG_COMPRESSION"
    EXTRACTION_SUMMARY = "EXTRACTION_SUMMARY"
    UNKNOWN = "UNKNOWN"


class RiskLevel(str, Enum):
    """Risk tier classification determining model routing and downgrade boundaries."""

    HIGH_RISK = "HIGH_RISK"
    MEDIUM_RISK = "MEDIUM_RISK"
    LOW_RISK = "LOW_RISK"


# Authoritative Category-to-Risk Mapping
CATEGORY_RISK_MAP: dict[TaskCategory, RiskLevel] = {
    TaskCategory.SECURITY_DECISION: RiskLevel.HIGH_RISK,
    TaskCategory.ARCHITECTURE_DESIGN: RiskLevel.HIGH_RISK,
    TaskCategory.DATABASE_MIGRATION: RiskLevel.HIGH_RISK,
    TaskCategory.CODE_GENERATION: RiskLevel.HIGH_RISK,
    TaskCategory.VERIFICATION_EVIDENCE: RiskLevel.HIGH_RISK,
    TaskCategory.UNKNOWN: RiskLevel.HIGH_RISK,
    TaskCategory.DIAGNOSTIC_ANALYSIS: RiskLevel.MEDIUM_RISK,
    TaskCategory.LOG_COMPRESSION: RiskLevel.LOW_RISK,
    TaskCategory.EXTRACTION_SUMMARY: RiskLevel.LOW_RISK,
}


def get_risk_level_for_category(category: TaskCategory | str) -> RiskLevel:
    """Deterministically returns the risk level for a task category. Unknowns fail closed to HIGH_RISK."""
    if isinstance(category, str):
        try:
            category = TaskCategory(category)
        except ValueError:
            return RiskLevel.HIGH_RISK
    return CATEGORY_RISK_MAP.get(category, RiskLevel.HIGH_RISK)


# -----------------------------------------------------------------------------
# Domain Exceptions
# -----------------------------------------------------------------------------

class RoutingError(Exception):
    """Base exception for model routing failures."""
    pass


class HighRiskDowngradeError(RoutingError):
    """Raised when an attempt is made to downgrade or delegate a HIGH_RISK task to an auxiliary or non-primary model."""
    pass


class UnsafeFallbackError(RoutingError):
    """Raised when fallback is attempted for a category where fallback is prohibited or fallback target is unsafe."""
    pass


class PolicyVersionMismatchError(RoutingError):
    """Raised when a requested or resumed execution routing policy version does not match authoritative policy."""
    pass


class MissingRoutingPolicyError(RoutingError):
    """Raised when a requested routing policy version cannot be found."""
    pass


class ProviderUnavailableError(RoutingError):
    """Raised when a required provider (e.g. primary provider for high-risk task) is unavailable."""
    pass


class MissingProviderCapabilityError(RoutingError):
    """Raised when a provider does not satisfy the required capability for a category."""
    pass


class RoutingInvariantViolationError(RoutingError):
    """Raised when a routing decision violates fundamental routing invariants."""
    pass


class InvalidRoutingPolicyError(RoutingError):
    """Raised when a routing policy structure is malformed or invalid."""
    pass


# -----------------------------------------------------------------------------
# Data Models
# -----------------------------------------------------------------------------

@dataclass(frozen=True)
class CategoryRule:
    """Authoritative routing rule for a specific TaskCategory."""

    category: TaskCategory
    risk_level: RiskLevel
    allowed_providers: tuple[str, ...]
    primary_provider: str
    primary_model: str
    fallback_provider: str | None = None
    fallback_model: str | None = None
    allow_downgrade: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        # High risk invariant: HIGH_RISK rules MUST NOT allow downgrade
        if self.risk_level == RiskLevel.HIGH_RISK and self.allow_downgrade:
            raise InvalidRoutingPolicyError(
                f"HIGH_RISK category '{self.category.value}' cannot set allow_downgrade=True."
            )
        if self.primary_provider not in self.allowed_providers:
            raise InvalidRoutingPolicyError(
                f"Primary provider '{self.primary_provider}' must be in allowed_providers for category '{self.category.value}'."
            )
        if self.fallback_provider and self.fallback_provider not in self.allowed_providers:
            raise InvalidRoutingPolicyError(
                f"Fallback provider '{self.fallback_provider}' must be in allowed_providers for category '{self.category.value}'."
            )


@dataclass(frozen=True)
class ProviderHealth:
    """Health and capability descriptor for a model provider."""

    provider: str
    model: str
    is_available: bool = True
    reason: str = "Provider healthy"
    supported_categories: tuple[TaskCategory, ...] = ()


@dataclass(frozen=True)
class RoutingDecision:
    """Authoritative immutable routing decision record."""

    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    project_id: str = ""
    graph_version: int = 1
    task_id: str | None = None
    run_id: str = ""
    category: str = TaskCategory.UNKNOWN.value
    risk_level: str = RiskLevel.HIGH_RISK.value
    selected_provider: str = ""
    selected_model: str = ""
    policy_version: str = "v1.0.0"
    decision_reason: str = ""
    is_override: bool = False
    is_fallback: bool = False
    created_at: str = field(default_factory=utc_now_iso)
    metadata: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "project_id": self.project_id,
            "graph_version": self.graph_version,
            "task_id": self.task_id,
            "run_id": self.run_id,
            "category": self.category,
            "risk_level": self.risk_level,
            "selected_provider": self.selected_provider,
            "selected_model": self.selected_model,
            "policy_version": self.policy_version,
            "decision_reason": self.decision_reason,
            "is_override": self.is_override,
            "is_fallback": self.is_fallback,
            "created_at": self.created_at,
            "metadata": self.metadata,
        }
