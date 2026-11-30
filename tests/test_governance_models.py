"""Unit and invariant tests for TASK-7.2.1 Governance Domain Models and Cryptographic Identity."""

import pytest
from dataclasses import FrozenInstanceError

from src.intelligence.models import EvidenceConfidence
from src.review.models import ReviewAction
from src.routing.governance_models import (
    GovernanceModelError,
    GovernanceVerdict,
    InvalidPolicyApprovalEventError,
    InvalidPolicyProposalError,
    InvalidPromotionCriteriaError,
    PolicyApprovalEvent,
    PolicyProposal,
    PromotionCriteria,
    ProposalHashMismatchError,
    VerdictStatus,
    compute_canonical_proposal_hash,
)
from src.routing.models import (
    CategoryRule,
    HighRiskDowngradeError,
    RiskLevel,
    TaskCategory,
)


# =============================================================================
# 1. PROMOTION CRITERIA TESTS
# =============================================================================

def test_promotion_criteria_valid_low_risk():
    criteria = PromotionCriteria(
        category=TaskCategory.LOG_COMPRESSION,
        risk_level=RiskLevel.LOW_RISK,
        min_observations=10,
        min_accuracy=0.90,
        max_latency_ms=2500.0,
        min_cost_savings_pct=0.50,
        required_confidence=EvidenceConfidence.CONFIDENT,
        allow_fallback_promotion=True,
        allow_primary_promotion=True,
        description="Low risk log compression criteria",
    )
    assert criteria.category == TaskCategory.LOG_COMPRESSION
    assert criteria.risk_level == RiskLevel.LOW_RISK
    assert criteria.min_accuracy == 0.90
    assert criteria.min_cost_savings_pct == 0.50

    d = criteria.to_dict()
    assert d["category"] == "LOG_COMPRESSION"
    assert d["risk_level"] == "LOW_RISK"
    assert d["min_accuracy"] == 0.9
    assert d["required_confidence"] == "CONFIDENT"


def test_promotion_criteria_immutability():
    criteria = PromotionCriteria(
        category=TaskCategory.EXTRACTION_SUMMARY,
        risk_level=RiskLevel.LOW_RISK,
    )
    with pytest.raises(FrozenInstanceError):
        criteria.min_accuracy = 0.99  # type: ignore


def test_promotion_criteria_risk_mismatch_rejected():
    with pytest.raises(InvalidPromotionCriteriaError, match="Risk level mismatch"):
        PromotionCriteria(
            category=TaskCategory.SECURITY_DECISION,
            risk_level=RiskLevel.LOW_RISK,  # Security decision is HIGH_RISK
        )


def test_promotion_criteria_invalid_numerical_bounds():
    # Negative min_observations
    with pytest.raises(InvalidPromotionCriteriaError, match="min_observations must be strictly positive"):
        PromotionCriteria(
            category=TaskCategory.LOG_COMPRESSION,
            risk_level=RiskLevel.LOW_RISK,
            min_observations=0,
        )

    # Out-of-bounds accuracy
    with pytest.raises(InvalidPromotionCriteriaError, match="min_accuracy must be in range"):
        PromotionCriteria(
            category=TaskCategory.LOG_COMPRESSION,
            risk_level=RiskLevel.LOW_RISK,
            min_accuracy=1.5,
        )

    # Negative latency
    with pytest.raises(InvalidPromotionCriteriaError, match="max_latency_ms must be strictly positive"):
        PromotionCriteria(
            category=TaskCategory.LOG_COMPRESSION,
            risk_level=RiskLevel.LOW_RISK,
            max_latency_ms=-100.0,
        )


def test_promotion_criteria_high_risk_promotion_prohibited():
    with pytest.raises(InvalidPromotionCriteriaError, match="HIGH_RISK category 'SECURITY_DECISION' cannot allow fallback or primary promotion"):
        PromotionCriteria(
            category=TaskCategory.SECURITY_DECISION,
            risk_level=RiskLevel.HIGH_RISK,
            allow_fallback_promotion=True,
        )

    with pytest.raises(InvalidPromotionCriteriaError, match="HIGH_RISK category 'CODE_GENERATION' cannot allow fallback or primary promotion"):
        PromotionCriteria(
            category=TaskCategory.CODE_GENERATION,
            risk_level=RiskLevel.HIGH_RISK,
            allow_fallback_promotion=False,
            allow_primary_promotion=True,
        )


# =============================================================================
# 2. GOVERNANCE VERDICT TESTS
# =============================================================================

def test_governance_verdict_all_statuses():
    statuses = list(VerdictStatus)
    for status in statuses:
        verdict = GovernanceVerdict(
            category="LOG_COMPRESSION",
            risk_level="LOW_RISK",
            candidate_provider="ollama",
            candidate_model="qwen2.5-coder:7b",
            status=status,
            confidence=EvidenceConfidence.HIGH_CONFIDENCE,
            observed_accuracy=0.95,
            observed_latency_ms=1200.0,
            observed_cost_savings_pct=0.99,
            evidence_scorecard_ids=("SC-01", "SC-02"),
            evidence_hashes=("hash-a", "hash-b"),
            rationale="Cleared benchmark bar",
            is_eligible=(status in (VerdictStatus.ELIGIBLE_FOR_FALLBACK_PROMOTION, VerdictStatus.ELIGIBLE_FOR_PRIMARY_PROMOTION)),
        )
        assert verdict.status == status
        assert verdict.observed_accuracy == 0.95
        d = verdict.to_dict()
        assert d["status"] == status.value
        assert d["observed_accuracy"] == 0.95
        assert len(d["evidence_scorecard_ids"]) == 2


def test_governance_verdict_immutability():
    verdict = GovernanceVerdict(
        category="LOG_COMPRESSION",
        risk_level="LOW_RISK",
        candidate_provider="ollama",
        candidate_model="qwen2.5-coder:7b",
        status=VerdictStatus.ELIGIBLE_FOR_FALLBACK_PROMOTION,
    )
    with pytest.raises(FrozenInstanceError):
        verdict.is_eligible = True  # type: ignore


# =============================================================================
# 3. CANONICAL PROPOSAL HASHING TESTS
# =============================================================================

def test_canonical_proposal_hashing_determinism():
    rule = CategoryRule(
        category=TaskCategory.LOG_COMPRESSION,
        risk_level=RiskLevel.LOW_RISK,
        allowed_providers=("anthropic", "ollama"),
        primary_provider="anthropic",
        primary_model="claude-3-5-haiku",
        fallback_provider="ollama",
        fallback_model="qwen2.5-coder:7b",
        allow_downgrade=True,
    )

    hash1 = compute_canonical_proposal_hash(
        parent_policy_version="v1.0.0",
        target_policy_version="v1.1.0",
        affected_categories=["LOG_COMPRESSION"],
        proposed_rules=[rule],
        evidence_scorecard_ids=["SC-01"],
        evidence_hashes=["ev-hash-1"],
        rationale="Add local Ollama fallback for log compression",
    )

    # Identical content computed again must equal hash1
    hash2 = compute_canonical_proposal_hash(
        parent_policy_version="v1.0.0",
        target_policy_version="v1.1.0",
        affected_categories=["LOG_COMPRESSION"],
        proposed_rules=[rule],
        evidence_scorecard_ids=["SC-01"],
        evidence_hashes=["ev-hash-1"],
        rationale="Add local Ollama fallback for log compression",
    )

    assert hash1 == hash2
    assert len(hash1) == 64  # Valid SHA-256


def test_canonical_proposal_hashing_order_invariance():
    rule = CategoryRule(
        category=TaskCategory.LOG_COMPRESSION,
        risk_level=RiskLevel.LOW_RISK,
        allowed_providers=("ollama", "anthropic"),  # different tuple order
        primary_provider="anthropic",
        primary_model="claude-3-5-haiku",
        fallback_provider="ollama",
        fallback_model="qwen2.5-coder:7b",
        allow_downgrade=True,
    )

    # Evidence scorecards in reverse order
    hash_a = compute_canonical_proposal_hash(
        parent_policy_version="v1.0.0",
        target_policy_version="v1.1.0",
        affected_categories=["LOG_COMPRESSION", "EXTRACTION_SUMMARY"],
        proposed_rules=[rule],
        evidence_scorecard_ids=["SC-02", "SC-01"],
        evidence_hashes=["ev-2", "ev-1"],
    )

    # Evidence scorecards in natural order
    hash_b = compute_canonical_proposal_hash(
        parent_policy_version="v1.0.0",
        target_policy_version="v1.1.0",
        affected_categories=["EXTRACTION_SUMMARY", "LOG_COMPRESSION"],
        proposed_rules=[rule],
        evidence_scorecard_ids=["SC-01", "SC-02"],
        evidence_hashes=["ev-1", "ev-2"],
    )

    assert hash_a == hash_b


def test_canonical_proposal_hashing_detects_content_changes():
    rule_base = CategoryRule(
        category=TaskCategory.LOG_COMPRESSION,
        risk_level=RiskLevel.LOW_RISK,
        allowed_providers=("anthropic", "ollama"),
        primary_provider="anthropic",
        primary_model="claude-3-5-haiku",
        fallback_provider="ollama",
        fallback_model="qwen2.5-coder:7b",
        allow_downgrade=True,
    )

    base_hash = compute_canonical_proposal_hash(
        parent_policy_version="v1.0.0",
        target_policy_version="v1.1.0",
        affected_categories=["LOG_COMPRESSION"],
        proposed_rules=[rule_base],
        evidence_scorecard_ids=["SC-01"],
        evidence_hashes=["ev-1"],
    )

    # Change provider
    rule_diff_prov = CategoryRule(
        category=TaskCategory.LOG_COMPRESSION,
        risk_level=RiskLevel.LOW_RISK,
        allowed_providers=("anthropic", "mock"),
        primary_provider="anthropic",
        primary_model="claude-3-5-haiku",
        fallback_provider="mock",
        fallback_model="test-model",
        allow_downgrade=True,
    )
    diff_prov_hash = compute_canonical_proposal_hash(
        parent_policy_version="v1.0.0",
        target_policy_version="v1.1.0",
        affected_categories=["LOG_COMPRESSION"],
        proposed_rules=[rule_diff_prov],
        evidence_scorecard_ids=["SC-01"],
        evidence_hashes=["ev-1"],
    )
    assert base_hash != diff_prov_hash

    # Change target version
    diff_ver_hash = compute_canonical_proposal_hash(
        parent_policy_version="v1.0.0",
        target_policy_version="v1.2.0",
        affected_categories=["LOG_COMPRESSION"],
        proposed_rules=[rule_base],
        evidence_scorecard_ids=["SC-01"],
        evidence_hashes=["ev-1"],
    )
    assert base_hash != diff_ver_hash

    # Change evidence hash
    diff_ev_hash = compute_canonical_proposal_hash(
        parent_policy_version="v1.0.0",
        target_policy_version="v1.1.0",
        affected_categories=["LOG_COMPRESSION"],
        proposed_rules=[rule_base],
        evidence_scorecard_ids=["SC-01"],
        evidence_hashes=["ev-modified"],
    )
    assert base_hash != diff_ev_hash


# =============================================================================
# 4. POLICY PROPOSAL TESTS
# =============================================================================

def test_policy_proposal_valid():
    rule = CategoryRule(
        category=TaskCategory.LOG_COMPRESSION,
        risk_level=RiskLevel.LOW_RISK,
        allowed_providers=("anthropic", "ollama"),
        primary_provider="anthropic",
        primary_model="claude-3-5-haiku",
        fallback_provider="ollama",
        fallback_model="qwen2.5-coder:7b",
        allow_downgrade=True,
    )
    proposal = PolicyProposal(
        proposal_id="PROP-01",
        parent_policy_version="v1.0.0",
        target_policy_version="v1.1.0",
        affected_categories=("LOG_COMPRESSION",),
        proposed_rules=(rule,),
        evidence_scorecard_ids=("SC-01",),
        evidence_hashes=("hash-1",),
        rationale="Promote Ollama as fallback for log compression",
    )
    assert proposal.proposal_id == "PROP-01"
    assert proposal.parent_policy_version == "v1.0.0"
    assert proposal.target_policy_version == "v1.1.0"
    assert len(proposal.proposal_hash) == 64

    d = proposal.to_dict()
    assert d["proposal_id"] == "PROP-01"
    assert d["proposal_hash"] == proposal.proposal_hash
    assert len(d["proposed_rules"]) == 1


def test_policy_proposal_immutability():
    rule = CategoryRule(
        category=TaskCategory.LOG_COMPRESSION,
        risk_level=RiskLevel.LOW_RISK,
        allowed_providers=("anthropic", "ollama"),
        primary_provider="anthropic",
        primary_model="claude-3-5-haiku",
        allow_downgrade=True,
    )
    proposal = PolicyProposal(
        proposal_id="PROP-01",
        parent_policy_version="v1.0.0",
        target_policy_version="v1.1.0",
        affected_categories=("LOG_COMPRESSION",),
        proposed_rules=(rule,),
    )
    with pytest.raises(FrozenInstanceError):
        proposal.target_policy_version = "v1.2.0"  # type: ignore


def test_policy_proposal_hash_mismatch_fails_closed():
    rule = CategoryRule(
        category=TaskCategory.LOG_COMPRESSION,
        risk_level=RiskLevel.LOW_RISK,
        allowed_providers=("anthropic", "ollama"),
        primary_provider="anthropic",
        primary_model="claude-3-5-haiku",
        allow_downgrade=True,
    )
    with pytest.raises(ProposalHashMismatchError, match="Declared proposal_hash"):
        PolicyProposal(
            proposal_id="PROP-01",
            parent_policy_version="v1.0.0",
            target_policy_version="v1.1.0",
            affected_categories=("LOG_COMPRESSION",),
            proposed_rules=(rule,),
            proposal_hash="tampered_hash_123456789012345678901234567890123456789012345678901234567890",
        )


def test_policy_proposal_validation_errors():
    rule = CategoryRule(
        category=TaskCategory.LOG_COMPRESSION,
        risk_level=RiskLevel.LOW_RISK,
        allowed_providers=("anthropic",),
        primary_provider="anthropic",
        primary_model="claude-3-5-haiku",
        allow_downgrade=True,
    )
    # Empty proposal_id
    with pytest.raises(InvalidPolicyProposalError, match="proposal_id cannot be empty"):
        PolicyProposal(
            proposal_id="",
            parent_policy_version="v1.0.0",
            target_policy_version="v1.1.0",
            affected_categories=("LOG_COMPRESSION",),
            proposed_rules=(rule,),
        )

    # Identical parent and target version
    with pytest.raises(InvalidPolicyProposalError, match="cannot be identical to parent_policy_version"):
        PolicyProposal(
            proposal_id="PROP-01",
            parent_policy_version="v1.0.0",
            target_policy_version="v1.0.0",
            affected_categories=("LOG_COMPRESSION",),
            proposed_rules=(rule,),
        )

    # Empty proposed rules
    with pytest.raises(InvalidPolicyProposalError, match="must contain at least one proposed rule"):
        PolicyProposal(
            proposal_id="PROP-01",
            parent_policy_version="v1.0.0",
            target_policy_version="v1.1.0",
            affected_categories=("LOG_COMPRESSION",),
            proposed_rules=(),
        )


def test_policy_proposal_high_risk_downgrade_rejected():
    # 1. CategoryRule itself rejects allow_downgrade=True on HIGH_RISK
    from src.routing.models import InvalidRoutingPolicyError
    with pytest.raises(InvalidRoutingPolicyError, match="cannot set allow_downgrade=True"):
        CategoryRule(
            category=TaskCategory.SECURITY_DECISION,
            risk_level=RiskLevel.HIGH_RISK,
            allowed_providers=("antigravity", "ollama"),
            primary_provider="antigravity",
            primary_model="primary-sdk",
            fallback_provider="ollama",
            fallback_model="qwen2.5-coder:7b",
            allow_downgrade=True,
        )

    # 2. PolicyProposal rejects fallback_provider/model for HIGH_RISK even if allow_downgrade=False
    bad_rule_fallback = CategoryRule(
        category=TaskCategory.SECURITY_DECISION,
        risk_level=RiskLevel.HIGH_RISK,
        allowed_providers=("antigravity", "ollama"),
        primary_provider="antigravity",
        primary_model="primary-sdk",
        fallback_provider="ollama",
        fallback_model="qwen2.5-coder:7b",
        allow_downgrade=False,
    )
    with pytest.raises(HighRiskDowngradeError, match="cannot specify fallback provider/model for HIGH_RISK"):
        PolicyProposal(
            proposal_id="PROP-BAD",
            parent_policy_version="v1.0.0",
            target_policy_version="v1.1.0",
            affected_categories=("SECURITY_DECISION",),
            proposed_rules=(bad_rule_fallback,),
        )


# =============================================================================
# 5. POLICY APPROVAL EVENT TESTS
# =============================================================================

def test_policy_approval_event_valid():
    event = PolicyApprovalEvent(
        proposal_id="PROP-01",
        proposal_hash="a" * 64,
        operator_id="local-operator",
        action=ReviewAction.APPROVE,
        reason="Evidence confirms 95% accuracy and 90% cost savings",
    )
    assert event.proposal_id == "PROP-01"
    assert event.proposal_hash == "a" * 64
    assert event.operator_id == "local-operator"
    assert event.action == ReviewAction.APPROVE

    d = event.to_dict()
    assert d["action"] == "APPROVE"
    assert d["operator_id"] == "local-operator"


def test_policy_approval_event_immutability():
    event = PolicyApprovalEvent(
        proposal_id="PROP-01",
        proposal_hash="a" * 64,
        operator_id="local-operator",
    )
    with pytest.raises(FrozenInstanceError):
        event.action = ReviewAction.REJECT  # type: ignore


def test_policy_approval_event_validation():
    with pytest.raises(InvalidPolicyApprovalEventError, match="proposal_id cannot be empty"):
        PolicyApprovalEvent(
            proposal_id="",
            proposal_hash="a" * 64,
            operator_id="local-operator",
        )

    with pytest.raises(InvalidPolicyApprovalEventError, match="proposal_hash cannot be empty"):
        PolicyApprovalEvent(
            proposal_id="PROP-01",
            proposal_hash="",
            operator_id="local-operator",
        )

    with pytest.raises(InvalidPolicyApprovalEventError, match="operator_id cannot be empty"):
        PolicyApprovalEvent(
            proposal_id="PROP-01",
            proposal_hash="a" * 64,
            operator_id="",
        )

    with pytest.raises(InvalidPolicyApprovalEventError, match="Invalid approval action"):
        PolicyApprovalEvent(
            proposal_id="PROP-01",
            proposal_hash="a" * 64,
            operator_id="local-operator",
            action="INVALID_ACTION",  # type: ignore
        )


# =============================================================================
# 6. EXHAUSTIVE DICT-BASED HASHING & PROPOSAL WITH VERDICTS
# =============================================================================

def test_canonical_proposal_hashing_with_dicts_and_verdicts():
    dict_rule = {
        "category": "LOG_COMPRESSION",
        "risk_level": "LOW_RISK",
        "allowed_providers": ["anthropic", "ollama"],
        "primary_provider": "anthropic",
        "primary_model": "claude-3-5-haiku",
        "fallback_provider": "ollama",
        "fallback_model": "qwen2.5-coder:7b",
        "allow_downgrade": True,
    }

    verdict_obj = GovernanceVerdict(
        category="LOG_COMPRESSION",
        risk_level="LOW_RISK",
        candidate_provider="ollama",
        candidate_model="qwen2.5-coder:7b",
        status=VerdictStatus.ELIGIBLE_FOR_FALLBACK_PROMOTION,
        observed_accuracy=0.95,
        is_eligible=True,
    )

    dict_verdict = {
        "category": "LOG_COMPRESSION",
        "candidate_provider": "ollama",
        "candidate_model": "qwen2.5-coder:7b",
        "status": "ELIGIBLE_FOR_FALLBACK_PROMOTION",
        "observed_accuracy": 0.95,
        "is_eligible": True,
    }

    hash_with_objects = compute_canonical_proposal_hash(
        parent_policy_version="v1.0.0",
        target_policy_version="v1.1.0",
        affected_categories=["LOG_COMPRESSION"],
        proposed_rules=[dict_rule],
        governance_verdicts=[verdict_obj],
    )

    hash_with_dicts = compute_canonical_proposal_hash(
        parent_policy_version="v1.0.0",
        target_policy_version="v1.1.0",
        affected_categories=["LOG_COMPRESSION"],
        proposed_rules=[dict_rule],
        governance_verdicts=[dict_verdict],
    )

    assert hash_with_objects == hash_with_dicts
    assert len(hash_with_objects) == 64


def test_policy_proposal_with_verdicts():
    rule = CategoryRule(
        category=TaskCategory.LOG_COMPRESSION,
        risk_level=RiskLevel.LOW_RISK,
        allowed_providers=("anthropic", "ollama"),
        primary_provider="anthropic",
        primary_model="claude-3-5-haiku",
        fallback_provider="ollama",
        fallback_model="qwen2.5-coder:7b",
        allow_downgrade=True,
    )

    verdict = GovernanceVerdict(
        category="LOG_COMPRESSION",
        risk_level="LOW_RISK",
        candidate_provider="ollama",
        candidate_model="qwen2.5-coder:7b",
        status=VerdictStatus.ELIGIBLE_FOR_FALLBACK_PROMOTION,
        observed_accuracy=0.95,
        is_eligible=True,
    )

    proposal = PolicyProposal(
        proposal_id="PROP-VERD-01",
        parent_policy_version="v1.0.0",
        target_policy_version="v1.1.0",
        affected_categories=("LOG_COMPRESSION",),
        proposed_rules=(rule,),
        governance_verdicts=(verdict,),
    )

    d = proposal.to_dict()
    assert len(d["governance_verdicts"]) == 1
    assert d["governance_verdicts"][0]["status"] == "ELIGIBLE_FOR_FALLBACK_PROMOTION"

