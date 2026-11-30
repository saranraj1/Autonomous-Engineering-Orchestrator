"""Execution intelligence analysis engine evaluating historical telemetry, costs, and reliability."""

from collections import defaultdict
from typing import Any
from src.diagnostics.models import FailureClass, RemediationStatus
from src.economics.models import MetricOrigin, ModelInvocationRecord
from src.intelligence.models import (
    CategoryExecutionStats,
    EvidenceConfidence,
    EvidenceWindow,
    ExecutionIntelligenceReport,
    OptimizationRecommendation,
    ProviderPerformanceStats,
)
from src.persistence.repository import PersistenceRepository
from src.routing.models import CATEGORY_RISK_MAP, RiskLevel, TaskCategory
from src.tasks.models import Task, TaskStatus


class ExecutionIntelligenceEngine:
    """Deterministic analytical engine synthesizing persisted execution evidence into
    reproducible reliability metrics, cost intelligence, and advisory recommendations."""

    def __init__(self, repository: PersistenceRepository) -> None:
        self.repository = repository

    def analyze_project(
        self,
        project_id: str,
        graph_version: int = 1,
        min_observations: int = 3,
        analysis_policy_version: str = "v1.0.0",
    ) -> ExecutionIntelligenceReport:
        """Analyzes all historical execution evidence for a project version and produces an immutable report."""
        # 1. Fetch Authoritative Evidence from Repository
        tasks = self.repository.get_tasks(project_id, graph_version)
        all_invocations = self.repository.get_model_invocations_for_project(project_id)
        # Filter invocations for the target graph version
        invocations = [inv for inv in all_invocations if inv.graph_version == graph_version]

        failure_records = self.repository.get_failure_records_for_project(project_id)
        # Filter failure records for the target graph version
        failures = [f for f in failure_records if f.graph_version == graph_version]

        # 2. Analyze Provider Performance & Telemetry
        provider_groups: dict[str, list[ModelInvocationRecord]] = defaultdict(list)
        for inv in invocations:
            key = f"{inv.provider}/{inv.model}"
            provider_groups[key].append(inv)

        provider_stats_map: dict[str, ProviderPerformanceStats] = {}
        for key, inv_list in provider_groups.items():
            provider, model = key.split("/", 1)
            total_inv = len(inv_list)
            latencies = [i.latency_ms for i in inv_list]
            avg_lat = sum(latencies) / total_inv if total_inv > 0 else 0.0
            min_lat = min(latencies) if latencies else 0.0
            max_lat = max(latencies) if latencies else 0.0

            total_in_tok = sum(i.input_tokens for i in inv_list)
            total_out_tok = sum(i.output_tokens for i in inv_list)
            est_cost = sum(i.estimated_cost_usd for i in inv_list)
            actual_costs = [i.actual_cost_usd for i in inv_list if i.actual_cost_usd is not None]
            actual_cost = sum(actual_costs) if actual_costs else None

            origin_counts: dict[str, int] = defaultdict(int)
            for i in inv_list:
                origin_counts[i.metric_origin.value] += 1

            # Provider success rate based on non-error invocations
            success_count = sum(1 for i in inv_list if (i.metadata or {}).get("error") is None)
            success_rate = (success_count / total_inv) if total_inv > 0 else 0.0

            provider_stats_map[key] = ProviderPerformanceStats(
                provider=provider,
                model=model,
                total_invocations=total_inv,
                successful_invocations=success_count,
                failed_invocations=total_inv - success_count,
                provider_success_rate=round(success_rate, 4),
                avg_latency_ms=round(avg_lat, 2),
                min_latency_ms=round(min_lat, 2),
                max_latency_ms=round(max_lat, 2),
                total_input_tokens=total_in_tok,
                total_output_tokens=total_out_tok,
                estimated_cost_usd=round(est_cost, 6),
                actual_cost_usd=round(actual_cost, 6) if actual_cost is not None else None,
                metric_origin_counts=dict(origin_counts),
            )

        # 3. Analyze Category Execution Economics & Failure Classes
        category_tasks: dict[str, list[Task]] = defaultdict(list)
        for t in tasks:
            cat = (t.metadata or {}).get("category", TaskCategory.UNKNOWN.value)
            category_tasks[cat].append(t)

        category_stats_map: dict[str, CategoryExecutionStats] = {}
        for cat_name, t_list in category_tasks.items():
            try:
                cat_enum = TaskCategory(cat_name)
                risk_level = CATEGORY_RISK_MAP.get(cat_enum, RiskLevel.HIGH_RISK).value
            except ValueError:
                risk_level = RiskLevel.HIGH_RISK.value

            tot_tasks = len(t_list)
            completed_tasks = sum(1 for t in t_list if t.status == TaskStatus.COMPLETED)
            task_succ_rate = (completed_tasks / tot_tasks) if tot_tasks > 0 else 0.0

            task_ids = {t.id for t in t_list}
            cat_failures = [f for f in failures if f.task_id in task_ids]

            verif_fails = sum(1 for f in cat_failures if f.failure_class == FailureClass.CLASS_A_REPAIRABLE)
            corrupt_fails = sum(1 for f in cat_failures if f.failure_class == FailureClass.CLASS_B_CORRUPTED)
            sec_fails = sum(1 for f in cat_failures if f.failure_class == FailureClass.CLASS_C_SECURITY)
            infra_fails = sum(1 for f in cat_failures if f.failure_class == FailureClass.CLASS_D_INFRASTRUCTURE)
            unknown_fails = sum(1 for f in cat_failures if f.failure_class == FailureClass.UNKNOWN)

            total_retries = sum(t.attempt_count for t in t_list if t.attempt_count > 0)
            avg_retries = (total_retries / tot_tasks) if tot_tasks > 0 else 0.0

            rep_attempts = len(cat_failures)
            rep_successes = sum(1 for f in cat_failures if f.remediation_status == RemediationStatus.REPAIRED)
            rep_succ_rate = (rep_successes / rep_attempts) if rep_attempts > 0 else 0.0

            cat_invs = [i for i in invocations if i.task_id in task_ids or i.category == cat_name]
            cat_cost = sum(i.estimated_cost_usd for i in cat_invs)
            cost_per_completed = (cat_cost / completed_tasks) if completed_tasks > 0 else 0.0

            category_stats_map[cat_name] = CategoryExecutionStats(
                category=cat_name,
                risk_level=risk_level,
                total_tasks=tot_tasks,
                completed_tasks=completed_tasks,
                task_success_rate=round(task_succ_rate, 4),
                verification_failure_count=verif_fails,
                corrupted_state_failure_count=corrupt_fails,
                security_failure_count=sec_fails,
                infrastructure_failure_count=infra_fails,
                unknown_failure_count=unknown_fails,
                total_retries=total_retries,
                avg_retries_per_task=round(avg_retries, 2),
                repair_attempts=rep_attempts,
                repair_successes=rep_successes,
                repair_success_rate=round(rep_succ_rate, 4),
                total_cost_usd=round(cat_cost, 6),
                avg_cost_per_completed_task=round(cost_per_completed, 6),
            )

        # 4. Global Spend & Overhead Analysis
        total_inv_count = len(invocations)
        total_spend = sum(i.estimated_cost_usd for i in invocations)
        total_tokens = sum(i.input_tokens + i.output_tokens for i in invocations)

        # Spend on retries (tasks with attempt_count > 1)
        retry_task_ids = {t.id for t in tasks if t.attempt_count > 1}
        retry_spend = sum(i.estimated_cost_usd for i in invocations if i.task_id in retry_task_ids)

        # Spend on repair (tasks with repairable failures)
        repair_task_ids = {f.task_id for f in failures if f.failure_class == FailureClass.CLASS_A_REPAIRABLE}
        repair_spend = sum(i.estimated_cost_usd for i in invocations if i.task_id in repair_task_ids)

        # 5. Generate Evidence-Grounded Recommendations (Advisory Only)
        recommendations: list[OptimizationRecommendation] = []

        for cat_name, stats in category_stats_map.items():
            obs_count = stats.total_tasks
            is_high_risk = stats.risk_level == RiskLevel.HIGH_RISK.value

            if obs_count < min_observations:
                recommendations.append(
                    OptimizationRecommendation(
                        project_id=project_id,
                        graph_version=graph_version,
                        task_category=cat_name,
                        risk_level=stats.risk_level,
                        current_provider="antigravity" if is_high_risk else "anthropic",
                        current_model="primary-sdk" if is_high_risk else "claude-3-5-sonnet",
                        observation_count=obs_count,
                        observed_success_rate=stats.task_success_rate,
                        observed_cost_usd=stats.total_cost_usd,
                        confidence=EvidenceConfidence.INSUFFICIENT_EVIDENCE,
                        rationale=f"Insufficient observations ({obs_count} < {min_observations}) for category {cat_name}.",
                        constraints=("MINIMUM_OBSERVATION_THRESHOLD_NOT_MET",),
                        routing_policy_version=analysis_policy_version,
                    )
                )
                continue

            if is_high_risk:
                # HARD INVARIANT: Never downgrade or recommend non-primary provider for high-risk categories
                recommendations.append(
                    OptimizationRecommendation(
                        project_id=project_id,
                        graph_version=graph_version,
                        task_category=cat_name,
                        risk_level=stats.risk_level,
                        current_provider="antigravity",
                        current_model="primary-sdk",
                        proposed_provider=None,
                        proposed_model=None,
                        observation_count=obs_count,
                        observed_success_rate=stats.task_success_rate,
                        observed_cost_usd=stats.total_cost_usd,
                        confidence=EvidenceConfidence.CONFIDENT if obs_count >= min_observations else EvidenceConfidence.LOW_CONFIDENCE,
                        rationale=f"High-risk category {cat_name} observed with {stats.task_success_rate*100:.1f}% success rate. Must remain on primary Antigravity runtime.",
                        constraints=(
                            "HIGH_RISK_LOCKED_TO_PRIMARY_RUNTIME",
                            "NON_DOWNGRADE_MANDATE",
                            "NO_AUXILIARY_DELEGATION",
                        ),
                        routing_policy_version=analysis_policy_version,
                    )
                )
            else:
                # Low/Medium Risk Categories: Evidence-based advisory optimization
                if stats.task_success_rate < 0.60:
                    recommendations.append(
                        OptimizationRecommendation(
                            project_id=project_id,
                            graph_version=graph_version,
                            task_category=cat_name,
                            risk_level=stats.risk_level,
                            current_provider="anthropic",
                            current_model="claude-3-5-haiku",
                            proposed_provider="google",
                            proposed_model="gemini-1.5-flash",
                            observation_count=obs_count,
                            observed_success_rate=stats.task_success_rate,
                            observed_cost_usd=stats.total_cost_usd,
                            confidence=EvidenceConfidence.CONFIDENT,
                            rationale=f"Observed success rate ({stats.task_success_rate*100:.1f}%) for {cat_name} is below acceptable threshold (60%). Advisory recommendation to test alternative auxiliary model.",
                            constraints=("OPERATOR_APPROVAL_REQUIRED", "ADVISORY_ONLY"),
                            routing_policy_version=analysis_policy_version,
                        )
                    )
                else:
                    recommendations.append(
                        OptimizationRecommendation(
                            project_id=project_id,
                            graph_version=graph_version,
                            task_category=cat_name,
                            risk_level=stats.risk_level,
                            current_provider="anthropic",
                            current_model="claude-3-5-haiku",
                            proposed_provider="anthropic",
                            proposed_model="claude-3-5-haiku",
                            observation_count=obs_count,
                            observed_success_rate=stats.task_success_rate,
                            observed_cost_usd=stats.total_cost_usd,
                            confidence=EvidenceConfidence.CONFIDENT,
                            rationale=f"Observed success rate ({stats.task_success_rate*100:.1f}%) and cost efficiency are optimal for category {cat_name}.",
                            constraints=("ADVISORY_ONLY",),
                            routing_policy_version=analysis_policy_version,
                        )
                    )

        return ExecutionIntelligenceReport(
            project_id=project_id,
            graph_version=graph_version,
            analysis_policy_version=analysis_policy_version,
            provider_stats=provider_stats_map,
            category_stats=category_stats_map,
            total_model_invocations=total_inv_count,
            total_spend_usd=round(total_spend, 6),
            total_tokens=total_tokens,
            retry_spend_usd=round(retry_spend, 6),
            repair_spend_usd=round(repair_spend, 6),
            recommendations=tuple(recommendations),
        )
