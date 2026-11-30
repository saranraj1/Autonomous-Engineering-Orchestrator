"""Authoritative PolicyGovernanceService managing proposals, human authorization, and atomic policy lifecycle."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
from typing import Any, Sequence
import uuid

from src.constitution.validator import ConstitutionComplianceAuditor
from src.review.identity import LocalOperatorIdentityProvider, ReviewerIdentityProvider
from src.review.models import ReviewAction
from src.routing.governance_models import (
    GovernanceModelError,
    GovernanceVerdict,
    InvalidPolicyApprovalEventError,
    InvalidPolicyProposalError,
    PolicyApprovalEvent,
    PolicyProposal,
    ProposalHashMismatchError,
    VerdictStatus,
    compute_canonical_proposal_hash,
)
from src.routing.models import (
    CATEGORY_RISK_MAP,
    CategoryRule,
    HighRiskDowngradeError,
    InvalidRoutingPolicyError,
    MissingRoutingPolicyError,
    RiskLevel,
    RoutingError,
    TaskCategory,
)
from src.routing.policy import (
    ActivePolicyCorruptedError,
    MissingActivePolicyError,
    PolicyVersionConflictError,
    RoutingPolicy,
    RoutingPolicyRegistry,
    build_canonical_v1_policy,
    compute_canonical_policy_hash,
)

logger = logging.getLogger(__name__)


def utc_now_iso() -> str:
    """Returns current UTC timestamp in ISO 8601 format."""
    return datetime.now(timezone.utc).isoformat()


# -----------------------------------------------------------------------------
# Governance Service Exceptions
# -----------------------------------------------------------------------------

class PolicyGovernanceError(RoutingError):
    """Base exception for policy governance service failures."""


class ProposalNotFoundError(PolicyGovernanceError):
    """Raised when a specified policy proposal artifact cannot be found."""


class ApprovalNotFoundError(PolicyGovernanceError):
    """Raised when an approval artifact is missing for a proposal undergoing activation."""


class UnapprovedProposalActivationError(PolicyGovernanceError):
    """Raised when attempting to activate a proposal that has not been approved."""


class InvalidActivePolicyError(PolicyGovernanceError):
    """Raised when active policy state cannot be verified or resolved."""


# -----------------------------------------------------------------------------
# Policy Governance Service
# -----------------------------------------------------------------------------

class PolicyGovernanceService:
    """Authoritative service coordinating policy proposals, human approvals, and atomic policy activation."""

    def __init__(
        self,
        policies_dir: Path | str = ".agent/policies",
        policy_registry: RoutingPolicyRegistry | None = None,
        identity_provider: ReviewerIdentityProvider | None = None,
        auditor: ConstitutionComplianceAuditor | None = None,
    ) -> None:
        self.policies_dir = Path(policies_dir).resolve()
        self.proposals_dir = self.policies_dir / "proposals"
        self.approvals_dir = self.policies_dir / "approvals"
        self.versions_dir = self.policies_dir / "versions"
        self.active_file = self.policies_dir / "active_policy.json"

        self.policy_registry = policy_registry or RoutingPolicyRegistry()
        self.identity_provider = identity_provider or LocalOperatorIdentityProvider()
        self.auditor = auditor or ConstitutionComplianceAuditor()

        self._ensure_directories()

    def _ensure_directories(self) -> None:
        """Creates required directory hierarchy safely."""
        self.proposals_dir.mkdir(parents=True, exist_ok=True)
        self.approvals_dir.mkdir(parents=True, exist_ok=True)
        self.versions_dir.mkdir(parents=True, exist_ok=True)

    def _validate_safe_path(self, filepath: Path) -> Path:
        """Protects against path traversal by ensuring the target path is contained within policies_dir."""
        resolved = filepath.resolve()
        try:
            resolved.relative_to(self.policies_dir)
        except ValueError as e:
            raise PolicyGovernanceError(f"Path traversal detected or invalid path: '{filepath}'") from e
        return resolved

    def _atomic_write_json(self, target_path: Path, data: dict[str, Any]) -> None:
        """Writes JSON payload atomically via a temporary file and atomic replace."""
        safe_path = self._validate_safe_path(target_path)
        safe_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = safe_path.with_suffix(f"{safe_path.suffix}.tmp_{uuid.uuid4().hex[:8]}")

        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, sort_keys=True)
            f.flush()
            os.fsync(f.fileno())

        os.replace(tmp_path, safe_path)

    # -------------------------------------------------------------------------
    # Proposal Persistence & Presentation
    # -------------------------------------------------------------------------

    def save_proposal(self, proposal: PolicyProposal) -> Path:
        """Persists an immutable PolicyProposal artifact to disk."""
        target_path = self.proposals_dir / f"{proposal.proposal_id}.json"
        self._atomic_write_json(target_path, proposal.to_dict())
        return target_path

    def load_proposal(self, proposal_id: str) -> PolicyProposal:
        """Loads and cryptographically validates a PolicyProposal artifact. Fails closed on mismatch."""
        target_path = self._validate_safe_path(self.proposals_dir / f"{proposal_id}.json")
        if not target_path.exists():
            raise ProposalNotFoundError(f"Proposal artifact '{proposal_id}' not found at '{target_path}'.")

        with open(target_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        declared_hash = data.get("proposal_hash", "")
        if not declared_hash:
            raise ProposalHashMismatchError(f"Proposal '{proposal_id}' artifact is missing 'proposal_hash'.")

        rules_list = []
        for r in data.get("proposed_rules", []):
            cat_enum = TaskCategory(r["category"])
            risk_enum = RiskLevel(r["risk_level"])
            rules_list.append(
                CategoryRule(
                    category=cat_enum,
                    risk_level=risk_enum,
                    allowed_providers=tuple(r.get("allowed_providers", ())),
                    primary_provider=r.get("primary_provider", ""),
                    primary_model=r.get("primary_model", ""),
                    fallback_provider=r.get("fallback_provider"),
                    fallback_model=r.get("fallback_model"),
                    allow_downgrade=bool(r.get("allow_downgrade", False)),
                )
            )

        verdicts_list = []
        for v in data.get("governance_verdicts", []):
            verdicts_list.append(
                GovernanceVerdict(
                    category=v["category"],
                    risk_level=v["risk_level"],
                    candidate_provider=v["candidate_provider"],
                    candidate_model=v["candidate_model"],
                    status=VerdictStatus(v["status"]),
                    observed_accuracy=float(v.get("observed_accuracy", 0.0)),
                    observed_latency_ms=float(v.get("observed_latency_ms", 0.0)),
                    observed_cost_savings_pct=float(v.get("observed_cost_savings_pct", 0.0)),
                    evidence_scorecard_ids=tuple(v.get("evidence_scorecard_ids", ())),
                    evidence_hashes=tuple(v.get("evidence_hashes", ())),
                    rationale=v.get("rationale", ""),
                    constraints=tuple(v.get("constraints", ())),
                    is_eligible=bool(v.get("is_eligible", False)),
                )
            )

        computed_hash = compute_canonical_proposal_hash(
            parent_policy_version=data.get("parent_policy_version", ""),
            target_policy_version=data.get("target_policy_version", ""),
            affected_categories=data.get("affected_categories", ()),
            proposed_rules=rules_list,
            evidence_scorecard_ids=data.get("evidence_scorecard_ids", ()),
            evidence_hashes=data.get("evidence_hashes", ()),
            rationale=data.get("rationale", ""),
            governance_verdicts=verdicts_list,
        )

        if computed_hash != declared_hash:
            raise ProposalHashMismatchError(
                f"Proposal '{proposal_id}' hash mismatch: declared '{declared_hash}', computed '{computed_hash}'."
            )

        proposal = PolicyProposal(
            proposal_id=data.get("proposal_id", proposal_id),
            parent_policy_version=data.get("parent_policy_version", ""),
            target_policy_version=data.get("target_policy_version", ""),
            affected_categories=tuple(data.get("affected_categories", ())),
            proposed_rules=tuple(rules_list),
            evidence_scorecard_ids=tuple(data.get("evidence_scorecard_ids", ())),
            evidence_hashes=tuple(data.get("evidence_hashes", ())),
            governance_verdicts=tuple(verdicts_list),
            rationale=data.get("rationale", ""),
            created_at=data.get("created_at", utc_now_iso()),
            proposal_hash=declared_hash,
            metadata=data.get("metadata", {}),
        )

        return proposal

    def present_proposal(self, proposal_id: str) -> dict[str, Any]:
        """Read-only presentation of a proposal, verifying its hash and resolving approval status."""
        proposal = self.load_proposal(proposal_id)
        status = self.reconstruct_proposal_status(proposal_id)

        approval_event = None
        approval_path = self.approvals_dir / f"{proposal_id}_approval.json"
        if approval_path.exists():
            with open(approval_path, "r", encoding="utf-8") as f:
                approval_event = json.load(f)

        return {
            "proposal_id": proposal.proposal_id,
            "status": status,
            "parent_policy_version": proposal.parent_policy_version,
            "target_policy_version": proposal.target_policy_version,
            "affected_categories": list(proposal.affected_categories),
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
                for r in proposal.proposed_rules
            ],
            "evidence_scorecard_ids": list(proposal.evidence_scorecard_ids),
            "evidence_hashes": list(proposal.evidence_hashes),
            "governance_verdicts": [v.to_dict() for v in proposal.governance_verdicts],
            "rationale": proposal.rationale,
            "proposal_hash": proposal.proposal_hash,
            "created_at": proposal.created_at,
            "approval_event": approval_event,
            "metadata": proposal.metadata,
        }

    # -------------------------------------------------------------------------
    # Human Review & Authorization Workflows
    # -------------------------------------------------------------------------

    def approve_proposal(
        self,
        proposal_id: str,
        expected_hash: str,
        reason: str = "",
    ) -> PolicyApprovalEvent:
        """Atomically records human approval for a proposal after validating expected hash."""
        proposal = self.load_proposal(proposal_id)
        if proposal.proposal_hash != expected_hash:
            raise ProposalHashMismatchError(
                f"Approval rejected for '{proposal_id}': expected hash '{expected_hash}' != live hash '{proposal.proposal_hash}'."
            )

        operator_id = self.identity_provider.get_current_reviewer()
        event = PolicyApprovalEvent(
            proposal_id=proposal_id,
            proposal_hash=proposal.proposal_hash,
            operator_id=operator_id,
            action=ReviewAction.APPROVE,
            reason=reason.strip(),
            timestamp=utc_now_iso(),
            metadata={"target_policy_version": proposal.target_policy_version},
        )

        approval_path = self.approvals_dir / f"{proposal_id}_approval.json"
        self._atomic_write_json(approval_path, event.to_dict())
        return event

    def reject_proposal(
        self,
        proposal_id: str,
        expected_hash: str,
        reason: str,
    ) -> PolicyApprovalEvent:
        """Atomically records human rejection for a proposal with mandatory reason."""
        if not reason or not reason.strip():
            raise InvalidPolicyApprovalEventError("Rejection reason is mandatory and cannot be empty.")

        proposal = self.load_proposal(proposal_id)
        if proposal.proposal_hash != expected_hash:
            raise ProposalHashMismatchError(
                f"Rejection rejected for '{proposal_id}': expected hash '{expected_hash}' != live hash '{proposal.proposal_hash}'."
            )

        operator_id = self.identity_provider.get_current_reviewer()
        event = PolicyApprovalEvent(
            proposal_id=proposal_id,
            proposal_hash=proposal.proposal_hash,
            operator_id=operator_id,
            action=ReviewAction.REJECT,
            reason=reason.strip(),
            timestamp=utc_now_iso(),
            metadata={"target_policy_version": proposal.target_policy_version},
        )

        approval_path = self.approvals_dir / f"{proposal_id}_approval.json"
        self._atomic_write_json(approval_path, event.to_dict())
        return event

    def request_changes(
        self,
        proposal_id: str,
        expected_hash: str,
        reason: str,
    ) -> PolicyApprovalEvent:
        """Atomically records human change request notes for a proposal with mandatory reason."""
        if not reason or not reason.strip():
            raise InvalidPolicyApprovalEventError("Change request reason is mandatory and cannot be empty.")

        proposal = self.load_proposal(proposal_id)
        if proposal.proposal_hash != expected_hash:
            raise ProposalHashMismatchError(
                f"Change request rejected for '{proposal_id}': expected hash '{expected_hash}' != live hash '{proposal.proposal_hash}'."
            )

        operator_id = self.identity_provider.get_current_reviewer()
        event = PolicyApprovalEvent(
            proposal_id=proposal_id,
            proposal_hash=proposal.proposal_hash,
            operator_id=operator_id,
            action=ReviewAction.REQUEST_CHANGES,
            reason=reason.strip(),
            timestamp=utc_now_iso(),
            metadata={"target_policy_version": proposal.target_policy_version},
        )

        approval_path = self.approvals_dir / f"{proposal_id}_approval.json"
        self._atomic_write_json(approval_path, event.to_dict())
        return event

    # -------------------------------------------------------------------------
    # Policy Activation & Compilation
    # -------------------------------------------------------------------------

    def activate_policy(
        self,
        proposal_id: str,
        expected_hash: str,
    ) -> tuple[RoutingPolicy, str]:
        """Validates approval, compiles target RoutingPolicy, persists version, and atomically updates active policy pointer."""
        # 1. Load proposal & verify hash
        proposal = self.load_proposal(proposal_id)
        if proposal.proposal_hash != expected_hash:
            raise ProposalHashMismatchError(
                f"Activation failed: expected proposal hash '{expected_hash}' != live hash '{proposal.proposal_hash}'."
            )

        # 2. Verify approval record exists and is approved
        approval_path = self.approvals_dir / f"{proposal_id}_approval.json"
        if not approval_path.exists():
            raise ApprovalNotFoundError(
                f"Cannot activate proposal '{proposal_id}': No approval artifact found."
            )

        with open(approval_path, "r", encoding="utf-8") as f:
            appr_data = json.load(f)

        if appr_data.get("action") != ReviewAction.APPROVE.value:
            raise UnapprovedProposalActivationError(
                f"Cannot activate proposal '{proposal_id}': Approval status is '{appr_data.get('action')}'."
            )

        if appr_data.get("proposal_hash") != proposal.proposal_hash:
            raise ProposalHashMismatchError(
                f"Activation failed: Approval record hash '{appr_data.get('proposal_hash')}' != proposal hash '{proposal.proposal_hash}'."
            )

        # 3. Constitutional re-audit on proposal rationale and metadata
        audit_payload = f"Rationale: {proposal.rationale}\nMetadata: {json.dumps(proposal.metadata, sort_keys=True)}"
        self.auditor.audit_prompt_text(audit_payload, fail_closed=True)

        # 4. Retrieve parent policy rules
        parent_policy = self.policy_registry.get_policy(proposal.parent_policy_version)
        new_rules: dict[TaskCategory, CategoryRule] = dict(parent_policy.rules)

        for proposed_rule in proposal.proposed_rules:
            risk = CATEGORY_RISK_MAP.get(proposed_rule.category, RiskLevel.HIGH_RISK)
            if risk == RiskLevel.HIGH_RISK:
                raise HighRiskDowngradeError(
                    f"Activation aborted: Cannot activate policy with modified HIGH_RISK rule for '{proposed_rule.category.value}'."
                )
            new_rules[proposed_rule.category] = proposed_rule

        # 5. Compile and construct target RoutingPolicy
        compiled_policy = RoutingPolicy(
            version=proposal.target_policy_version,
            rules=new_rules,
            description=f"Approved policy compiled from proposal {proposal.proposal_id}",
            metadata={
                "proposal_id": proposal.proposal_id,
                "proposal_hash": proposal.proposal_hash,
                "activated_at": utc_now_iso(),
                "operator_id": appr_data.get("operator_id", "local-operator"),
            },
        )

        policy_hash = compute_canonical_policy_hash(compiled_policy)

        # 6. Persist immutable PolicyVersion artifact
        version_path = self.versions_dir / f"{proposal.target_policy_version}.json"
        version_payload = compiled_policy.to_dict()
        version_payload["policy_hash"] = policy_hash
        version_payload["proposal_id"] = proposal.proposal_id
        version_payload["proposal_hash"] = proposal.proposal_hash

        if version_path.exists():
            with open(version_path, "r", encoding="utf-8") as f:
                existing_ver_data = json.load(f)
            if existing_ver_data.get("policy_hash") != policy_hash:
                raise PolicyVersionConflictError(
                    f"Policy version '{proposal.target_policy_version}' already exists on disk with different content."
                )
        else:
            self._atomic_write_json(version_path, version_payload)

        # 7. Atomically update single-file active_policy.json with history
        history: list[dict[str, Any]] = []
        if self.active_file.exists():
            try:
                with open(self.active_file, "r", encoding="utf-8") as f:
                    old_active_data = json.load(f)
                history = list(old_active_data.get("activation_history", []))
            except Exception as e:
                logger.warning(f"Failed to read existing active_policy.json history: {e}")

        history.append({
            "action": "ACTIVATE",
            "target_version": proposal.target_policy_version,
            "proposal_id": proposal.proposal_id,
            "proposal_hash": proposal.proposal_hash,
            "policy_hash": policy_hash,
            "operator_id": appr_data.get("operator_id", "local-operator"),
            "timestamp": utc_now_iso(),
        })

        active_payload = {
            "active_version": proposal.target_policy_version,
            "active_policy_hash": policy_hash,
            "proposal_id": proposal.proposal_id,
            "proposal_hash": proposal.proposal_hash,
            "activated_by": appr_data.get("operator_id", "local-operator"),
            "activated_at": utc_now_iso(),
            "activation_history": history,
        }
        self._atomic_write_json(self.active_file, active_payload)

        # 8. Project into runtime registry
        self.policy_registry.register_policy(compiled_policy)
        self.policy_registry.set_default_version(proposal.target_policy_version)

        return compiled_policy, policy_hash

    # -------------------------------------------------------------------------
    # Rollback Workflow
    # -------------------------------------------------------------------------

    def rollback_policy(
        self,
        target_version: str,
        reason: str,
    ) -> str:
        """Rolls back the active policy pointer to an existing immutable policy version."""
        if not reason or not reason.strip():
            raise InvalidPolicyApprovalEventError("Rollback reason is mandatory and cannot be empty.")

        operator_id = self.identity_provider.get_current_reviewer()
        if not operator_id or not operator_id.strip():
            raise InvalidPolicyApprovalEventError("Operator identity is required for rollback.")

        # 1. Target policy must be registered or present on disk
        target_path = self.versions_dir / f"{target_version}.json"
        if not target_path.exists() and target_version != "v1.0.0":
            raise MissingRoutingPolicyError(
                f"Rollback failed: Target version '{target_version}' does not exist in policy versions."
            )

        target_policy = self.policy_registry.get_policy(target_version)
        target_policy_hash = compute_canonical_policy_hash(target_policy)

        # 2. Read active history
        history: list[dict[str, Any]] = []
        current_active = self.policy_registry.get_active_version()
        if self.active_file.exists():
            try:
                with open(self.active_file, "r", encoding="utf-8") as f:
                    active_data = json.load(f)
                current_active = active_data.get("active_version", current_active)
                history = list(active_data.get("activation_history", []))
            except Exception as e:
                logger.warning(f"Could not load active policy history for rollback: {e}")

        # 3. Append rollback event to history
        history.append({
            "action": "ROLLBACK",
            "previous_version": current_active,
            "target_version": target_version,
            "target_policy_hash": target_policy_hash,
            "operator_id": operator_id,
            "reason": reason.strip(),
            "timestamp": utc_now_iso(),
        })

        active_payload = {
            "active_version": target_version,
            "active_policy_hash": target_policy_hash,
            "activated_by": operator_id,
            "activated_at": utc_now_iso(),
            "activation_history": history,
        }
        self._atomic_write_json(self.active_file, active_payload)

        # 4. Project into runtime registry
        self.policy_registry.set_default_version(target_version)
        return target_version

    # -------------------------------------------------------------------------
    # State Inspection & Reconstruction
    # -------------------------------------------------------------------------

    def get_active_policy_state(self) -> dict[str, Any]:
        """Returns the current persistent active policy state and activation history."""
        if not self.active_file.exists():
            return {
                "active_version": self.policy_registry.get_active_version(),
                "active_policy_hash": compute_canonical_policy_hash(
                    self.policy_registry.get_policy(self.policy_registry.get_active_version())
                ),
                "activated_by": "bootstrap",
                "activated_at": utc_now_iso(),
                "activation_history": [],
            }

        with open(self.active_file, "r", encoding="utf-8") as f:
            return json.load(f)

    def reconstruct_proposal_status(self, proposal_id: str) -> str:
        """Determines the authoritative lifecycle status of a proposal from persisted artifacts."""
        approval_path = self.approvals_dir / f"{proposal_id}_approval.json"
        if not approval_path.exists():
            return "PROPOSED"

        try:
            with open(approval_path, "r", encoding="utf-8") as f:
                appr_data = json.load(f)
            act = appr_data.get("action", "")
            if act == ReviewAction.APPROVE.value:
                return "APPROVED"
            elif act == ReviewAction.REJECT.value:
                return "REJECTED"
            elif act == ReviewAction.REQUEST_CHANGES.value:
                return "CHANGES_REQUESTED"
        except Exception:
            return "PROPOSED"

        return "PROPOSED"
