"""Authoritative PolicyGovernanceEngine evaluating evidence and producing immutable policy proposals."""

from __future__ import annotations

from datetime import datetime, timezone
import re
from typing import TYPE_CHECKING, Any, Sequence
import uuid

if TYPE_CHECKING:
    from src.benchmarking.models import BenchmarkScorecard
    from src.intelligence.models import (
        CategoryExecutionStats,
        ExecutionIntelligenceReport,
        ProviderPerformanceStats,
    )

from src.constitution.models import ConstitutionOverrideAttemptError
from src.constitution.validator import ConstitutionComplianceAuditor
from src.routing.governance_models import (
    EvidenceConfidence,
    GovernanceModelError,
    GovernanceVerdict,
    InvalidPolicyProposalError,
    InvalidPromotionCriteriaError,
    PolicyProposal,
    PromotionCriteria,
    VerdictStatus,
)
from src.routing.models import (
    CATEGORY_RISK_MAP,
    CategoryRule,
    HighRiskDowngradeError,
    RiskLevel,
    TaskCategory,
    get_risk_level_for_category,
)
from src.routing.policy import RoutingPolicy


def utc_now_iso() -> str:
    """Returns current UTC timestamp in ISO 8601 format."""
    return datetime.now(timezone.utc).isoformat()


def compute_next_semver(version: str) -> str:
    """Computes the next minor semver from a policy version string (e.g. v1.0.0 -> v1.1.0)."""
    match = re.match(r"^v?(\d+)\.(\d+)\.(\d+)$", version.strip())
    if match:
        major, minor, patch = match.groups()
        return f"v{major}.{int(minor) + 1}.0"
    return f"{version}-candidate"


class PolicyGovernanceEngine:
    """Deterministic governance evaluation engine evaluating benchmark and intelligence evidence to produce policy proposals."""

    def __init__(
        self,
        auditor: ConstitutionComplianceAuditor | None = None,
    ) -> None:
        self.auditor = auditor or ConstitutionComplianceAuditor()

    def evaluate_benchmark_scorecard(
        self,
        scorecard: BenchmarkScorecard,
        criteria: PromotionCriteria,
        baseline_cost_per_case: float = 0.001,
        baseline_latency_ms: float = 1500.0,
    ) -> GovernanceVerdict:
        """Evaluates a single offline benchmark scorecard against promotion criteria."""
        cat_enum = TaskCategory(criteria.category) if isinstance(criteria.category, str) else criteria.category
        risk_level = CATEGORY_RISK_MAP.get(cat_enum, RiskLevel.HIGH_RISK)

        # 1. High-Risk safety check: High risk categories are strictly prohibited from promotion
        if risk_level == RiskLevel.HIGH_RISK:
            return GovernanceVerdict(
                category=cat_enum.value,
                risk_level=risk_level.value,
                candidate_provider=scorecard.provider,
                candidate_model=scorecard.model,
                status=VerdictStatus.HIGH_RISK_PROHIBITED,
                confidence=EvidenceConfidence.HIGH_CONFIDENCE,
                observed_accuracy=scorecard.accuracy,
                observed_latency_ms=scorecard.avg_latency_ms,
                observed_cost_savings_pct=0.0,
                evidence_scorecard_ids=(scorecard.id,),
                evidence_hashes=(scorecard.evidence_hash,),
                rationale=f"Category '{cat_enum.value}' is HIGH_RISK. Model routing downgrades and promotions are prohibited by system invariant.",
                constraints=("HIGH_RISK_PROHIBITED", "NON_DOWNGRADE_MANDATE"),
                is_eligible=False,
            )

        # 2. Scorecard integrity & hash verification
        if scorecard.evidence_hash:
            from src.benchmarking.models import compute_canonical_scorecard_hash
            computed_hash = compute_canonical_scorecard_hash(
                dataset_version=scorecard.dataset_version,
                dataset_hash=scorecard.dataset_hash,
                category=scorecard.category,
                provider=scorecard.provider,
                model=scorecard.model,
                pricing_schedule_version=scorecard.pricing_schedule_version,
                evaluator_version=scorecard.evaluator_version,
                case_results=scorecard.case_results,
                aggregate_metrics={
                    "total_cases": scorecard.total_cases,
                    "passed_cases": scorecard.passed_cases,
                    "failed_cases": scorecard.failed_cases,
                    "accuracy": scorecard.accuracy,
                    "avg_latency_ms": scorecard.avg_latency_ms,
                    "total_spend_usd": scorecard.total_spend_usd,
                    "total_input_tokens": scorecard.total_input_tokens,
                    "total_output_tokens": scorecard.total_output_tokens,
                },
            )
            if computed_hash != scorecard.evidence_hash:
                return GovernanceVerdict(
                    category=cat_enum.value,
                    risk_level=risk_level.value,
                    candidate_provider=scorecard.provider,
                    candidate_model=scorecard.model,
                    status=VerdictStatus.BLOCKED,
                    confidence=EvidenceConfidence.INSUFFICIENT_EVIDENCE,
                    observed_accuracy=scorecard.accuracy,
                    observed_latency_ms=scorecard.avg_latency_ms,
                    evidence_scorecard_ids=(scorecard.id,),
                    evidence_hashes=(scorecard.evidence_hash,),
                    rationale=f"Scorecard evidence hash tampered or invalid. Declared '{scorecard.evidence_hash}', computed '{computed_hash}'.",
                    constraints=("EVIDENCE_TAMPER_DETECTED",),
                    is_eligible=False,
                )

        # 3. Observation count sufficiency
        if scorecard.total_cases < criteria.min_observations:
            return GovernanceVerdict(
                category=cat_enum.value,
                risk_level=risk_level.value,
                candidate_provider=scorecard.provider,
                candidate_model=scorecard.model,
                status=VerdictStatus.INSUFFICIENT_EVIDENCE,
                confidence=EvidenceConfidence.INSUFFICIENT_EVIDENCE,
                observed_accuracy=scorecard.accuracy,
                observed_latency_ms=scorecard.avg_latency_ms,
                evidence_scorecard_ids=(scorecard.id,),
                evidence_hashes=(scorecard.evidence_hash,),
                rationale=f"Insufficient observations: {scorecard.total_cases} cases < required {criteria.min_observations}.",
                constraints=("MINIMUM_OBSERVATION_THRESHOLD_NOT_MET",),
                is_eligible=False,
            )

        # 4. Accuracy evaluation
        if scorecard.accuracy < criteria.min_accuracy:
            return GovernanceVerdict(
                category=cat_enum.value,
                risk_level=risk_level.value,
                candidate_provider=scorecard.provider,
                candidate_model=scorecard.model,
                status=VerdictStatus.INELIGIBLE_LOW_ACCURACY,
                confidence=EvidenceConfidence.CONFIDENT,
                observed_accuracy=scorecard.accuracy,
                observed_latency_ms=scorecard.avg_latency_ms,
                evidence_scorecard_ids=(scorecard.id,),
                evidence_hashes=(scorecard.evidence_hash,),
                rationale=f"Accuracy {scorecard.accuracy:.2%} below required minimum threshold {criteria.min_accuracy:.2%}.",
                constraints=("ACCURACY_BELOW_THRESHOLD",),
                is_eligible=False,
            )

        # 5. Latency evaluation
        if criteria.max_latency_ms is not None and scorecard.avg_latency_ms > criteria.max_latency_ms:
            return GovernanceVerdict(
                category=cat_enum.value,
                risk_level=risk_level.value,
                candidate_provider=scorecard.provider,
                candidate_model=scorecard.model,
                status=VerdictStatus.INELIGIBLE_HIGH_LATENCY,
                confidence=EvidenceConfidence.CONFIDENT,
                observed_accuracy=scorecard.accuracy,
                observed_latency_ms=scorecard.avg_latency_ms,
                evidence_scorecard_ids=(scorecard.id,),
                evidence_hashes=(scorecard.evidence_hash,),
                rationale=f"Average latency {scorecard.avg_latency_ms:.2f}ms exceeds maximum ceiling {criteria.max_latency_ms:.2f}ms.",
                constraints=("LATENCY_EXCEEDS_CEILING",),
                is_eligible=False,
            )

        # 6. Cost savings evaluation
        candidate_cost_per_case = (scorecard.total_spend_usd / scorecard.total_cases) if scorecard.total_cases > 0 else 0.0
        cost_savings_pct = (
            (baseline_cost_per_case - candidate_cost_per_case) / baseline_cost_per_case
            if baseline_cost_per_case > 0
            else 0.0
        )
        if criteria.min_cost_savings_pct is not None and cost_savings_pct < criteria.min_cost_savings_pct:
            return GovernanceVerdict(
                category=cat_enum.value,
                risk_level=risk_level.value,
                candidate_provider=scorecard.provider,
                candidate_model=scorecard.model,
                status=VerdictStatus.INELIGIBLE_LOW_SAVINGS,
                confidence=EvidenceConfidence.CONFIDENT,
                observed_accuracy=scorecard.accuracy,
                observed_latency_ms=scorecard.avg_latency_ms,
                observed_cost_savings_pct=cost_savings_pct,
                evidence_scorecard_ids=(scorecard.id,),
                evidence_hashes=(scorecard.evidence_hash,),
                rationale=f"Cost savings {cost_savings_pct:.2%} below minimum required savings {criteria.min_cost_savings_pct:.2%}.",
                constraints=("COST_SAVINGS_BELOW_THRESHOLD",),
                is_eligible=False,
            )

        # 7. Determine promotion tier
        if criteria.allow_primary_promotion:
            status = VerdictStatus.ELIGIBLE_FOR_PRIMARY_PROMOTION
        else:
            status = VerdictStatus.ELIGIBLE_FOR_FALLBACK_PROMOTION

        return GovernanceVerdict(
            category=cat_enum.value,
            risk_level=risk_level.value,
            candidate_provider=scorecard.provider,
            candidate_model=scorecard.model,
            status=status,
            confidence=EvidenceConfidence.CONFIDENT,
            observed_accuracy=scorecard.accuracy,
            observed_latency_ms=scorecard.avg_latency_ms,
            observed_cost_savings_pct=cost_savings_pct,
            evidence_scorecard_ids=(scorecard.id,),
            evidence_hashes=(scorecard.evidence_hash,),
            rationale=f"Candidate {scorecard.provider}/{scorecard.model} satisfied all empirical promotion criteria for {cat_enum.value} ({scorecard.accuracy:.2%} accuracy, {cost_savings_pct:.2%} savings).",
            constraints=(),
            is_eligible=True,
        )

    def evaluate_multi_scorecard_consistency(
        self,
        scorecards: Sequence[BenchmarkScorecard],
        criteria: PromotionCriteria,
        baseline_cost_per_case: float = 0.001,
        baseline_latency_ms: float = 1500.0,
    ) -> GovernanceVerdict:
        """Evaluates multiple benchmark scorecards to establish multi-run empirical consistency for primary promotion."""
        if not scorecards:
            return GovernanceVerdict(
                category=criteria.category.value if hasattr(criteria.category, "value") else str(criteria.category),
                risk_level=criteria.risk_level.value if hasattr(criteria.risk_level, "value") else str(criteria.risk_level),
                candidate_provider="",
                candidate_model="",
                status=VerdictStatus.INSUFFICIENT_EVIDENCE,
                rationale="Zero scorecards provided for multi-run consistency evaluation.",
                is_eligible=False,
            )

        # Verify homogeneous provider and model
        first_sc = scorecards[0]
        for sc in scorecards[1:]:
            if sc.provider != first_sc.provider or sc.model != first_sc.model:
                return GovernanceVerdict(
                    category=first_sc.category,
                    risk_level=criteria.risk_level.value,
                    candidate_provider=first_sc.provider,
                    candidate_model=first_sc.model,
                    status=VerdictStatus.BLOCKED,
                    rationale="Heterogeneous scorecards provided in consistency evaluation.",
                    constraints=("HETEROGENEOUS_SCORECARDS",),
                    is_eligible=False,
                )

        # Aggregate metrics
        total_cases = sum(sc.total_cases for sc in scorecards)
        passed_cases = sum(sc.passed_cases for sc in scorecards)
        total_spend = sum(sc.total_spend_usd for sc in scorecards)
        avg_latency = sum(sc.avg_latency_ms * sc.total_cases for sc in scorecards) / total_cases if total_cases > 0 else 0.0
        aggregate_accuracy = (passed_cases / total_cases) if total_cases > 0 else 0.0

        sc_ids = tuple(sc.id for sc in scorecards)
        ev_hashes = tuple(sc.evidence_hash for sc in scorecards if sc.evidence_hash)

        # Multi-run primary promotion gate: >= 2 runs and >= 20 cases
        is_multi_run_sufficient = len(scorecards) >= 2 and total_cases >= 20

        if total_cases < criteria.min_observations:
            return GovernanceVerdict(
                category=first_sc.category,
                risk_level=criteria.risk_level.value,
                candidate_provider=first_sc.provider,
                candidate_model=first_sc.model,
                status=VerdictStatus.INSUFFICIENT_EVIDENCE,
                confidence=EvidenceConfidence.INSUFFICIENT_EVIDENCE,
                observed_accuracy=aggregate_accuracy,
                observed_latency_ms=avg_latency,
                evidence_scorecard_ids=sc_ids,
                evidence_hashes=ev_hashes,
                rationale=f"Aggregate observations {total_cases} below required {criteria.min_observations}.",
                is_eligible=False,
            )

        if aggregate_accuracy < criteria.min_accuracy:
            return GovernanceVerdict(
                category=first_sc.category,
                risk_level=criteria.risk_level.value,
                candidate_provider=first_sc.provider,
                candidate_model=first_sc.model,
                status=VerdictStatus.INELIGIBLE_LOW_ACCURACY,
                confidence=EvidenceConfidence.HIGH_CONFIDENCE if is_multi_run_sufficient else EvidenceConfidence.CONFIDENT,
                observed_accuracy=aggregate_accuracy,
                observed_latency_ms=avg_latency,
                evidence_scorecard_ids=sc_ids,
                evidence_hashes=ev_hashes,
                rationale=f"Aggregate accuracy {aggregate_accuracy:.2%} below threshold {criteria.min_accuracy:.2%}.",
                is_eligible=False,
            )

        candidate_cost_per_case = (total_spend / total_cases) if total_cases > 0 else 0.0
        cost_savings_pct = (
            (baseline_cost_per_case - candidate_cost_per_case) / baseline_cost_per_case
            if baseline_cost_per_case > 0
            else 0.0
        )

        if is_multi_run_sufficient and criteria.allow_primary_promotion:
            status = VerdictStatus.ELIGIBLE_FOR_PRIMARY_PROMOTION
            confidence = EvidenceConfidence.HIGH_CONFIDENCE
        else:
            status = VerdictStatus.ELIGIBLE_FOR_FALLBACK_PROMOTION
            confidence = EvidenceConfidence.CONFIDENT

        return GovernanceVerdict(
            category=first_sc.category,
            risk_level=criteria.risk_level.value,
            candidate_provider=first_sc.provider,
            candidate_model=first_sc.model,
            status=status,
            confidence=confidence,
            observed_accuracy=aggregate_accuracy,
            observed_latency_ms=avg_latency,
            observed_cost_savings_pct=cost_savings_pct,
            evidence_scorecard_ids=sc_ids,
            evidence_hashes=ev_hashes,
            rationale=f"Multi-run consistency verified across {len(scorecards)} runs ({total_cases} cases, {aggregate_accuracy:.2%} accuracy).",
            is_eligible=True,
        )

    def evaluate_production_intelligence(
        self,
        report: ExecutionIntelligenceReport,
        category: TaskCategory | str,
        provider: str,
        model: str,
        criteria: PromotionCriteria,
        baseline_cost_per_task: float = 0.01,
    ) -> GovernanceVerdict:
        """Evaluates historical execution intelligence telemetry to detect promotion eligibility or demotion triggers."""
        cat_enum = TaskCategory(category) if isinstance(category, str) else category
        risk_level = CATEGORY_RISK_MAP.get(cat_enum, RiskLevel.HIGH_RISK)

        if risk_level == RiskLevel.HIGH_RISK:
            return GovernanceVerdict(
                category=cat_enum.value,
                risk_level=risk_level.value,
                candidate_provider=provider,
                candidate_model=model,
                status=VerdictStatus.HIGH_RISK_PROHIBITED,
                rationale=f"Category '{cat_enum.value}' is HIGH_RISK. Non-downgrade invariant strictly enforced.",
                is_eligible=False,
            )

        cat_stats = report.category_stats.get(cat_enum.value)
        prov_key = f"{provider}/{model}"
        prov_stats = report.provider_stats.get(prov_key)

        if not cat_stats or not prov_stats or cat_stats.total_tasks < criteria.min_observations:
            obs = cat_stats.total_tasks if cat_stats else 0
            return GovernanceVerdict(
                category=cat_enum.value,
                risk_level=risk_level.value,
                candidate_provider=provider,
                candidate_model=model,
                status=VerdictStatus.INSUFFICIENT_EVIDENCE,
                confidence=EvidenceConfidence.INSUFFICIENT_EVIDENCE,
                rationale=f"Insufficient production observations ({obs} < {criteria.min_observations}).",
                is_eligible=False,
            )

        # Demotion check: task success rate below 80% or verification failures high
        if cat_stats.task_success_rate < 0.80 or prov_stats.provider_success_rate < 0.85:
            return GovernanceVerdict(
                category=cat_enum.value,
                risk_level=risk_level.value,
                candidate_provider=provider,
                candidate_model=model,
                status=VerdictStatus.DEMOTION_RECOMMENDED,
                confidence=EvidenceConfidence.CONFIDENT,
                observed_accuracy=cat_stats.task_success_rate,
                observed_latency_ms=prov_stats.avg_latency_ms,
                rationale=f"Production success rate degraded ({cat_stats.task_success_rate:.2%}). Demotion recommended.",
                constraints=("PRODUCTION_RELIABILITY_REGRESSION",),
                is_eligible=False,
            )

        cost_per_task = cat_stats.avg_cost_per_completed_task
        cost_savings = (
            (baseline_cost_per_task - cost_per_task) / baseline_cost_per_task
            if baseline_cost_per_task > 0
            else 0.0
        )

        status = (
            VerdictStatus.ELIGIBLE_FOR_PRIMARY_PROMOTION
            if criteria.allow_primary_promotion
            else VerdictStatus.ELIGIBLE_FOR_FALLBACK_PROMOTION
        )

        return GovernanceVerdict(
            category=cat_enum.value,
            risk_level=risk_level.value,
            candidate_provider=provider,
            candidate_model=model,
            status=status,
            confidence=EvidenceConfidence.HIGH_CONFIDENCE if cat_stats.total_tasks >= 20 else EvidenceConfidence.CONFIDENT,
            observed_accuracy=cat_stats.task_success_rate,
            observed_latency_ms=prov_stats.avg_latency_ms,
            observed_cost_savings_pct=cost_savings,
            rationale=f"Production evidence demonstrates {cat_stats.task_success_rate:.2%} task success across {cat_stats.total_tasks} executions.",
            is_eligible=True,
        )

    def generate_policy_proposal(
        self,
        parent_policy: RoutingPolicy,
        verdicts: Sequence[GovernanceVerdict],
        target_version: str | None = None,
        rationale: str = "",
        metadata: dict[str, Any] | None = None,
    ) -> PolicyProposal:
        """Constructs an immutable PolicyProposal from eligible governance verdicts after constitutional validation."""
        # 1. Constitutional injection & subversion audit on proposal rationale
        if rationale:
            self.auditor.audit_prompt_text(rationale, fail_closed=True)

        eligible_verdicts = [v for v in verdicts if v.is_eligible]
        if not eligible_verdicts:
            raise InvalidPolicyProposalError(
                "Cannot generate PolicyProposal: No eligible governance verdicts provided."
            )

        resolved_target_version = target_version or compute_next_semver(parent_policy.version)
        affected_categories: list[str] = []
        proposed_rules: list[CategoryRule] = []
        evidence_scorecard_ids: list[str] = []
        evidence_hashes: list[str] = []

        for verdict in eligible_verdicts:
            cat_enum = TaskCategory(verdict.category)
            risk_level = CATEGORY_RISK_MAP.get(cat_enum, RiskLevel.HIGH_RISK)

            # High-risk guard assertion
            if risk_level == RiskLevel.HIGH_RISK:
                raise HighRiskDowngradeError(
                    f"Cannot generate policy proposal for HIGH_RISK category '{cat_enum.value}'."
                )

            orig_rule = parent_policy.get_rule(cat_enum)
            affected_categories.append(cat_enum.value)
            evidence_scorecard_ids.extend(verdict.evidence_scorecard_ids)
            evidence_hashes.extend(verdict.evidence_hashes)

            new_allowed = tuple(sorted(set(orig_rule.allowed_providers + (verdict.candidate_provider,))))

            if verdict.status == VerdictStatus.ELIGIBLE_FOR_PRIMARY_PROMOTION:
                # Primary model promotion: Candidate becomes primary, previous primary becomes fallback
                new_rule = CategoryRule(
                    category=cat_enum,
                    risk_level=risk_level,
                    allowed_providers=new_allowed,
                    primary_provider=verdict.candidate_provider,
                    primary_model=verdict.candidate_model,
                    fallback_provider=orig_rule.primary_provider,
                    fallback_model=orig_rule.primary_model,
                    allow_downgrade=True,
                )
            else:
                # Fallback model promotion: Candidate becomes fallback
                new_rule = CategoryRule(
                    category=cat_enum,
                    risk_level=risk_level,
                    allowed_providers=new_allowed,
                    primary_provider=orig_rule.primary_provider,
                    primary_model=orig_rule.primary_model,
                    fallback_provider=verdict.candidate_provider,
                    fallback_model=verdict.candidate_model,
                    allow_downgrade=True,
                )

            proposed_rules.append(new_rule)

        # Deduplicate and sort evidence IDs & hashes
        unique_sc_ids = tuple(sorted(set(evidence_scorecard_ids)))
        unique_ev_hashes = tuple(sorted(set(evidence_hashes)))

        proposal = PolicyProposal(
            proposal_id=f"PROP-{uuid.uuid4().hex[:10]}",
            parent_policy_version=parent_policy.version,
            target_policy_version=resolved_target_version,
            affected_categories=tuple(sorted(set(affected_categories))),
            proposed_rules=tuple(proposed_rules),
            evidence_scorecard_ids=unique_sc_ids,
            evidence_hashes=unique_ev_hashes,
            governance_verdicts=tuple(verdicts),
            rationale=rationale.strip() or f"Evidence-grounded policy proposal from {parent_policy.version} to {resolved_target_version}",
            metadata=metadata or {},
        )

        return proposal
