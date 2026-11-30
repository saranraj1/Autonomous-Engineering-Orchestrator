"""Domain models, criteria, verdicts, proposals, and cryptographic identity for routing governance."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
from typing import Any, Sequence
import uuid

from src.review.models import ReviewAction
from src.routing.models import (
    CATEGORY_RISK_MAP,
    CategoryRule,
    HighRiskDowngradeError,
    RiskLevel,
    RoutingError,
    TaskCategory,
)


def utc_now_iso() -> str:
    """Returns current UTC timestamp in ISO 8601 format."""
    return datetime.now(timezone.utc).isoformat()


# -----------------------------------------------------------------------------
# Evidence Confidence
# -----------------------------------------------------------------------------

class EvidenceConfidence(str, Enum):
    """Statistical confidence level of evidence-grounded analysis and recommendations."""

    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    LOW_CONFIDENCE = "LOW_CONFIDENCE"
    CONFIDENT = "CONFIDENT"
    HIGH_CONFIDENCE = "HIGH_CONFIDENCE"


# -----------------------------------------------------------------------------
# Domain Exceptions
# -----------------------------------------------------------------------------

class GovernanceModelError(RoutingError):
    """Base exception for governance domain model validation failures."""
    pass


class InvalidPromotionCriteriaError(GovernanceModelError):
    """Raised when promotion criteria configuration is malformed or violates risk tier safety."""
    pass


class InvalidPolicyProposalError(GovernanceModelError):
    """Raised when a policy proposal structure is invalid, incomplete, or contains illegal rule changes."""
    pass


class InvalidPolicyApprovalEventError(GovernanceModelError):
    """Raised when an approval event payload is missing required cryptographic bindings or operator identity."""
    pass


class ProposalHashMismatchError(GovernanceModelError):
    """Raised when a proposal's calculated canonical hash does not match its declared hash."""
    pass


# -----------------------------------------------------------------------------
# Governance Verdict Status
# -----------------------------------------------------------------------------

class VerdictStatus(str, Enum):
    """Exhaustive status outcome of a governance evaluation."""

    ELIGIBLE_FOR_FALLBACK_PROMOTION = "ELIGIBLE_FOR_FALLBACK_PROMOTION"
    ELIGIBLE_FOR_PRIMARY_PROMOTION = "ELIGIBLE_FOR_PRIMARY_PROMOTION"
    INELIGIBLE_LOW_ACCURACY = "INELIGIBLE_LOW_ACCURACY"
    INELIGIBLE_HIGH_LATENCY = "INELIGIBLE_HIGH_LATENCY"
    INELIGIBLE_LOW_SAVINGS = "INELIGIBLE_LOW_SAVINGS"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    HIGH_RISK_PROHIBITED = "HIGH_RISK_PROHIBITED"
    APPROVAL_REQUIRED = "APPROVAL_REQUIRED"
    BLOCKED = "BLOCKED"
    DEMOTION_RECOMMENDED = "DEMOTION_RECOMMENDED"


# -----------------------------------------------------------------------------
# Promotion Criteria
# -----------------------------------------------------------------------------

@dataclass(frozen=True)
class PromotionCriteria:
    """Immutable governance criteria establishing minimum empirical bars for category promotion."""

    category: TaskCategory
    risk_level: RiskLevel
    min_observations: int = 10
    min_accuracy: float = 0.90
    max_latency_ms: float | None = 2500.0
    min_cost_savings_pct: float | None = 0.50
    required_confidence: EvidenceConfidence = EvidenceConfidence.CONFIDENT
    allow_fallback_promotion: bool = True
    allow_primary_promotion: bool = False
    description: str = ""

    def __post_init__(self) -> None:
        expected_risk = CATEGORY_RISK_MAP.get(self.category, RiskLevel.HIGH_RISK)
        if self.risk_level != expected_risk:
            raise InvalidPromotionCriteriaError(
                f"Risk level mismatch for category '{self.category.value}': expected '{expected_risk.value}', got '{self.risk_level.value}'."
            )

        if self.min_observations <= 0:
            raise InvalidPromotionCriteriaError(
                f"min_observations must be strictly positive, got {self.min_observations}."
            )

        if not (0.0 <= self.min_accuracy <= 1.0):
            raise InvalidPromotionCriteriaError(
                f"min_accuracy must be in range [0.0, 1.0], got {self.min_accuracy}."
            )

        if self.max_latency_ms is not None and self.max_latency_ms <= 0:
            raise InvalidPromotionCriteriaError(
                f"max_latency_ms must be strictly positive when provided, got {self.max_latency_ms}."
            )

        if self.min_cost_savings_pct is not None and not (0.0 <= self.min_cost_savings_pct <= 1.0):
            raise InvalidPromotionCriteriaError(
                f"min_cost_savings_pct must be in range [0.0, 1.0], got {self.min_cost_savings_pct}."
            )

        # High-Risk non-downgrade and non-promotion invariant
        if self.risk_level == RiskLevel.HIGH_RISK:
            if self.allow_fallback_promotion or self.allow_primary_promotion:
                raise InvalidPromotionCriteriaError(
                    f"HIGH_RISK category '{self.category.value}' cannot allow fallback or primary promotion."
                )

    def to_dict(self) -> dict[str, Any]:
        """Returns a deterministic dictionary representation."""
        return {
            "category": self.category.value,
            "risk_level": self.risk_level.value,
            "min_observations": self.min_observations,
            "min_accuracy": round(self.min_accuracy, 4),
            "max_latency_ms": round(self.max_latency_ms, 2) if self.max_latency_ms is not None else None,
            "min_cost_savings_pct": round(self.min_cost_savings_pct, 4) if self.min_cost_savings_pct is not None else None,
            "required_confidence": self.required_confidence.value,
            "allow_fallback_promotion": self.allow_fallback_promotion,
            "allow_primary_promotion": self.allow_primary_promotion,
            "description": self.description,
        }


# -----------------------------------------------------------------------------
# Governance Verdict
# -----------------------------------------------------------------------------

@dataclass(frozen=True)
class GovernanceVerdict:
    """Immutable evaluation outcome expressing candidate model eligibility based on evidence."""

    category: str
    risk_level: str
    candidate_provider: str
    candidate_model: str
    status: VerdictStatus
    confidence: EvidenceConfidence = EvidenceConfidence.INSUFFICIENT_EVIDENCE
    observed_accuracy: float = 0.0
    observed_latency_ms: float = 0.0
    observed_cost_savings_pct: float = 0.0
    evidence_scorecard_ids: tuple[str, ...] = field(default_factory=tuple)
    evidence_hashes: tuple[str, ...] = field(default_factory=tuple)
    rationale: str = ""
    constraints: tuple[str, ...] = field(default_factory=tuple)
    is_eligible: bool = False
    verdict_id: str = field(default_factory=lambda: f"VERD-{uuid.uuid4().hex[:10]}")
    created_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        """Returns a deterministic dictionary representation."""
        return {
            "verdict_id": self.verdict_id,
            "category": self.category,
            "risk_level": self.risk_level,
            "candidate_provider": self.candidate_provider,
            "candidate_model": self.candidate_model,
            "status": self.status.value,
            "confidence": self.confidence.value,
            "observed_accuracy": round(self.observed_accuracy, 4),
            "observed_latency_ms": round(self.observed_latency_ms, 2),
            "observed_cost_savings_pct": round(self.observed_cost_savings_pct, 4),
            "evidence_scorecard_ids": list(self.evidence_scorecard_ids),
            "evidence_hashes": list(self.evidence_hashes),
            "rationale": self.rationale,
            "constraints": list(self.constraints),
            "is_eligible": self.is_eligible,
            "created_at": self.created_at,
        }


# -----------------------------------------------------------------------------
# Canonical Proposal Hashing
# -----------------------------------------------------------------------------

def compute_canonical_proposal_hash(
    parent_policy_version: str,
    target_policy_version: str,
    affected_categories: Sequence[str | TaskCategory],
    proposed_rules: Sequence[CategoryRule | dict[str, Any]],
    evidence_scorecard_ids: Sequence[str] = (),
    evidence_hashes: Sequence[str] = (),
    rationale: str = "",
    governance_verdicts: Sequence[GovernanceVerdict | dict[str, Any]] = (),
) -> str:
    """Computes a deterministic SHA-256 hash over canonical proposal content.
    
    Canonicalization rules:
    - Top-level keys sorted lexicographically.
    - Category lists sorted alphabetically.
    - Rules formatted and sorted by canonical category name.
    - Evidence lists sorted alphabetically.
    - Volatile runtime timestamps excluded.
    - Compact JSON serialization (separators (',', ':')).
    """
    norm_affected = sorted([c.value if hasattr(c, "value") else str(c) for c in affected_categories])
    norm_scorecards = sorted(list(evidence_scorecard_ids))
    norm_evidence_hashes = sorted(list(evidence_hashes))

    norm_rules = []
    for r in proposed_rules:
        if isinstance(r, CategoryRule):
            rule_dict = {
                "category": r.category.value,
                "risk_level": r.risk_level.value,
                "allowed_providers": sorted(list(r.allowed_providers)),
                "primary_provider": r.primary_provider,
                "primary_model": r.primary_model,
                "fallback_provider": r.fallback_provider,
                "fallback_model": r.fallback_model,
                "allow_downgrade": r.allow_downgrade,
            }
        else:
            cat = r.get("category", "")
            cat_str = cat.value if hasattr(cat, "value") else str(cat)
            risk = r.get("risk_level", "")
            risk_str = risk.value if hasattr(risk, "value") else str(risk)
            rule_dict = {
                "category": cat_str,
                "risk_level": risk_str,
                "allowed_providers": sorted(list(r.get("allowed_providers", ()))),
                "primary_provider": r.get("primary_provider", ""),
                "primary_model": r.get("primary_model", ""),
                "fallback_provider": r.get("fallback_provider"),
                "fallback_model": r.get("fallback_model"),
                "allow_downgrade": bool(r.get("allow_downgrade", False)),
            }
        norm_rules.append(rule_dict)

    norm_rules.sort(key=lambda x: x["category"])

    norm_verdicts = []
    for v in governance_verdicts:
        if isinstance(v, GovernanceVerdict):
            v_dict = {
                "category": v.category,
                "candidate_provider": v.candidate_provider,
                "candidate_model": v.candidate_model,
                "status": v.status.value,
                "observed_accuracy": f"{float(v.observed_accuracy):.4f}",
                "is_eligible": v.is_eligible,
            }
        else:
            status = v.get("status", "")
            status_str = status.value if hasattr(status, "value") else str(status)
            v_dict = {
                "category": str(v.get("category", "")),
                "candidate_provider": str(v.get("candidate_provider", "")),
                "candidate_model": str(v.get("candidate_model", "")),
                "status": status_str,
                "observed_accuracy": f"{float(v.get('observed_accuracy', 0.0)):.4f}",
                "is_eligible": bool(v.get("is_eligible", False)),
            }
        norm_verdicts.append(v_dict)

    norm_verdicts.sort(key=lambda x: (x["category"], x["candidate_provider"], x["candidate_model"]))

    canonical_payload = {
        "parent_policy_version": parent_policy_version.strip(),
        "target_policy_version": target_policy_version.strip(),
        "affected_categories": norm_affected,
        "proposed_rules": norm_rules,
        "evidence_scorecard_ids": norm_scorecards,
        "evidence_hashes": norm_evidence_hashes,
        "rationale": rationale.strip(),
        "verdicts": norm_verdicts,
    }

    raw_bytes = json.dumps(canonical_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw_bytes).hexdigest()


# -----------------------------------------------------------------------------
# Policy Proposal
# -----------------------------------------------------------------------------

@dataclass(frozen=True)
class PolicyProposal:
    """Immutable policy change candidate backed by benchmark evidence and governance verdicts."""

    proposal_id: str
    parent_policy_version: str
    target_policy_version: str
    affected_categories: tuple[str, ...]
    proposed_rules: tuple[CategoryRule, ...]
    evidence_scorecard_ids: tuple[str, ...] = field(default_factory=tuple)
    evidence_hashes: tuple[str, ...] = field(default_factory=tuple)
    governance_verdicts: tuple[GovernanceVerdict, ...] = field(default_factory=tuple)
    rationale: str = ""
    created_at: str = field(default_factory=utc_now_iso)
    proposal_hash: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.proposal_id or not self.proposal_id.strip():
            raise InvalidPolicyProposalError("proposal_id cannot be empty.")

        if not self.parent_policy_version or not self.parent_policy_version.strip():
            raise InvalidPolicyProposalError("parent_policy_version cannot be empty.")

        if not self.target_policy_version or not self.target_policy_version.strip():
            raise InvalidPolicyProposalError("target_policy_version cannot be empty.")

        if self.parent_policy_version == self.target_policy_version:
            raise InvalidPolicyProposalError(
                f"target_policy_version '{self.target_policy_version}' cannot be identical to parent_policy_version."
            )

        if not self.proposed_rules:
            raise InvalidPolicyProposalError("PolicyProposal must contain at least one proposed rule.")

        # Data-level high-risk safety invariant: fail closed on illegal high-risk mutations
        for rule in self.proposed_rules:
            try:
                cat_enum = TaskCategory(rule.category)
            except ValueError:
                cat_enum = TaskCategory.UNKNOWN

            expected_risk = CATEGORY_RISK_MAP.get(cat_enum, RiskLevel.HIGH_RISK)
            if expected_risk == RiskLevel.HIGH_RISK:
                if rule.allow_downgrade:
                    raise HighRiskDowngradeError(
                        f"PolicyProposal contains illegal allow_downgrade=True for HIGH_RISK category '{rule.category.value}'."
                    )
                if rule.fallback_provider is not None or rule.fallback_model is not None:
                    raise HighRiskDowngradeError(
                        f"PolicyProposal cannot specify fallback provider/model for HIGH_RISK category '{rule.category.value}'."
                    )

        # Compute and bind canonical proposal hash
        computed_hash = compute_canonical_proposal_hash(
            parent_policy_version=self.parent_policy_version,
            target_policy_version=self.target_policy_version,
            affected_categories=self.affected_categories,
            proposed_rules=self.proposed_rules,
            evidence_scorecard_ids=self.evidence_scorecard_ids,
            evidence_hashes=self.evidence_hashes,
            rationale=self.rationale,
            governance_verdicts=self.governance_verdicts,
        )

        if self.proposal_hash and self.proposal_hash != computed_hash:
            raise ProposalHashMismatchError(
                f"Declared proposal_hash '{self.proposal_hash}' does not match computed hash '{computed_hash}'."
            )

        if not self.proposal_hash:
            object.__setattr__(self, "proposal_hash", computed_hash)

    def to_dict(self) -> dict[str, Any]:
        """Returns a deterministic dictionary representation."""
        return {
            "proposal_id": self.proposal_id,
            "parent_policy_version": self.parent_policy_version,
            "target_policy_version": self.target_policy_version,
            "affected_categories": list(self.affected_categories),
            "proposed_rules": [
                {
                    "category": r.category.value,
                    "risk_level": r.risk_level.value,
                    "allowed_providers": list(r.allowed_providers),
                    "primary_provider": r.primary_provider,
                    "primary_model": r.primary_model,
                    "fallback_provider": r.fallback_provider,
                    "fallback_model": r.fallback_model,
                    "allow_downgrade": r.allow_downgrade,
                }
                for r in self.proposed_rules
            ],
            "evidence_scorecard_ids": list(self.evidence_scorecard_ids),
            "evidence_hashes": list(self.evidence_hashes),
            "governance_verdicts": [v.to_dict() for v in self.governance_verdicts],
            "rationale": self.rationale,
            "created_at": self.created_at,
            "proposal_hash": self.proposal_hash,
            "metadata": dict(self.metadata),
        }


# -----------------------------------------------------------------------------
# Policy Approval Event
# -----------------------------------------------------------------------------

@dataclass(frozen=True)
class PolicyApprovalEvent:
    """Immutable record of human-in-the-loop policy review and authorization."""

    proposal_id: str
    proposal_hash: str
    operator_id: str
    action: ReviewAction = ReviewAction.APPROVE
    reason: str = ""
    event_id: str = field(default_factory=lambda: f"APPR-{uuid.uuid4().hex[:10]}")
    timestamp: str = field(default_factory=utc_now_iso)
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.proposal_id or not self.proposal_id.strip():
            raise InvalidPolicyApprovalEventError("proposal_id cannot be empty.")

        if not self.proposal_hash or not self.proposal_hash.strip():
            raise InvalidPolicyApprovalEventError("proposal_hash cannot be empty.")

        if not self.operator_id or not self.operator_id.strip():
            raise InvalidPolicyApprovalEventError("operator_id cannot be empty.")

        if not isinstance(self.action, ReviewAction):
            try:
                action_enum = ReviewAction(self.action)
                object.__setattr__(self, "action", action_enum)
            except ValueError:
                raise InvalidPolicyApprovalEventError(f"Invalid approval action: '{self.action}'.")

    def to_dict(self) -> dict[str, Any]:
        """Returns a deterministic dictionary representation."""
        return {
            "event_id": self.event_id,
            "proposal_id": self.proposal_id,
            "proposal_hash": self.proposal_hash,
            "operator_id": self.operator_id,
            "action": self.action.value,
            "reason": self.reason,
            "timestamp": self.timestamp,
            "metadata": dict(self.metadata),
        }
