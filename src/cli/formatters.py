"""Formatting utilities for CLI rendering in human-readable (ASCII/tables) and JSON modes."""

from __future__ import annotations

from enum import Enum
import json
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from src.project.models import Project
    from src.service.models import ProjectSummary
    from src.review.models import ReviewPresentation, PlanApprovalEvent
    from src.scheduler.models import GraphExecutionResult
    from src.tasks.graph import TaskGraph
    from src.economics.models import BudgetLimitMutationRecord
    from src.routing.models import RoutingDecision
    from src.intelligence.models import ExecutionIntelligenceReport
    from src.constitution.models import ConstitutionSpec
    from src.benchmarking.models import BenchmarkScorecard

from src.diagnostics.redaction import SecretRedactor


def format_json(data: Any) -> str:
    """Serializes data to formatted JSON string."""
    def _normalize(obj: Any) -> Any:
        if isinstance(obj, Enum):
            return obj.value
        if isinstance(obj, list):
            return [_normalize(item) for item in obj]
        if isinstance(obj, dict):
            return {k: _normalize(v) for k, v in obj.items()}
        if hasattr(obj, "to_dict") and callable(obj.to_dict):
            return _normalize(obj.to_dict())
        if hasattr(obj, "__dict__"):
            return _normalize(obj.__dict__)
        return obj

    return json.dumps(_normalize(data), indent=2, default=str)


def format_project_created(project: Project, as_json: bool = False) -> str:
    """Formats project creation output."""
    if as_json:
        return format_json(project)
    
    lines = [
        "=" * 60,
        " PROJECT INITIALIZED SUCCESSFULLY",
        "=" * 60,
        f" Project ID:    {project.id}",
        f" Name:          {project.name}",
        f" Root Path:     {project.root_path}",
        f" Created At:    {project.created_at}",
        "-" * 60,
        " Specification:",
    ]
    for l in project.specification.strip().splitlines():
        lines.append(f"   {l}")
    lines.append("=" * 60)
    lines.append(f" Next step: Run 'aeo plan {project.id}' to generate a candidate plan.")
    return "\n".join(lines)


def format_plan_generated(graph: TaskGraph, as_json: bool = False) -> str:
    """Formats plan generation output."""
    if as_json:
        return format_json(graph)
    
    meta = graph.metadata or {}
    warnings = meta.get("quality_warnings", [])
    planner_source = meta.get("planner_source", "unknown")
    planner_model = meta.get("planner_model")
    fallback_reason = meta.get("fallback_reason")
    source_str = f"{planner_source} ({planner_model})" if planner_model else planner_source
    lines = [
        "=" * 60,
        f" CANDIDATE PLAN GENERATED (v{graph.version})",
        "=" * 60,
        f" Project ID:    {graph.project_id}",
        f" Plan Source:   {source_str}",
        f" Graph Status:  [{graph.status.value}]",
        f" Total Tasks:   {len(graph.tasks)}",
        f" Dependencies:  {len(graph.dependencies)}",
        f" Max Depth:     {graph.get_max_depth()}",
    ]
    if fallback_reason:
        lines.append(f" Fallback Note: [WARN] {SecretRedactor.redact(str(fallback_reason))}")
    if warnings:
        lines.append("-" * 60)
        lines.append(" QUALITY WARNINGS (NON-BLOCKING):")
        for w in warnings:
            lines.append(f"   [!] {w.get('rule_id', 'WARN')}: {w.get('message', '')}")
    lines.append("=" * 60)
    lines.append(f" Next step: Run 'aeo review show {graph.project_id}' to inspect and authorize.")
    return "\n".join(lines)


def format_review_presentation(pres: ReviewPresentation, as_json: bool = False) -> str:
    """Renders human-readable plan review dashboard."""
    if as_json:
        return format_json(pres)
    
    lines: list[str] = [
        "=" * 80,
        " PLAN REVIEW DASHBOARD (HUMAN AUTHORIZATION BOUNDARY)",
        "=" * 80,
        f" Project:       {pres.project_name} ({pres.project_id})",
        f" Graph Version:  v{pres.graph_version}",
        f" Status:         [{pres.graph_status}]",
        f" Content Hash:   sha256:{pres.content_hash}",
        f" Created:        {pres.created_at}",
        "-" * 80,
        " Specification:",
    ]
    for spec_line in pres.specification.strip().splitlines():
        lines.append(f"   {spec_line}")
    lines.append("-" * 80)
    lines.append(" COMPLEXITY & PLANNING METRICS:")
    lines.append(
        f"   Tasks: {pres.tasks_count}   |   Dependencies: {pres.dependencies_count}   |   Max Depth: {pres.max_depth}   |   Max Fanout: {pres.max_fanout}"
    )

    if pres.quality_warnings:
        lines.append("-" * 80)
        lines.append(" QUALITY WARNINGS (NON-BLOCKING):")
        for w in pres.quality_warnings:
            lines.append(f"   [!] {w.get('rule_id', 'WARN')}: {w.get('message', '')}")

    lines.append("-" * 80)
    lines.append(" TOPOLOGICAL EXECUTION TIERS:")
    if pres.execution_tiers:
        for idx, tier in enumerate(pres.execution_tiers, start=1):
            tier_tasks = ", ".join(tier)
            lines.append(f"   Stage {idx}: [ {tier_tasks} ]")
    else:
        lines.append("   (Empty plan)")

    lines.append("-" * 80)
    lines.append(" PROPOSED TASK DECOMPOSITION:")
    for t in pres.tasks:
        lines.append(f"\n   * [{t['id']}] {t['title']} (Priority: {t['priority']})")
        if t.get("objective"):
            lines.append(f"     Objective: {t['objective']}")
        if t.get("dependencies"):
            lines.append(f"     Prerequisites: {', '.join(t['dependencies'])}")
        else:
            lines.append(f"     Prerequisites: None (Root Task)")
        if t.get("acceptance_criteria"):
            lines.append("     Acceptance Criteria:")
            for ac in t["acceptance_criteria"]:
                lines.append(f"       - {ac}")
        if t.get("verification_commands"):
            lines.append("     Verification Commands:")
            for vc in t["verification_commands"]:
                lines.append(f"       $ {vc}")

    lines.append("\n" + "=" * 80)
    lines.append(" ACTIONS:")
    lines.append(f"   Approve:         aeo review approve {pres.project_id} --hash {pres.content_hash}")
    lines.append(f"   Reject:          aeo review reject {pres.project_id} --reason <reason>")
    lines.append(f"   Request Changes: aeo review request-changes {pres.project_id} --feedback <feedback>")
    lines.append("=" * 80)
    return "\n".join(lines)


def format_approval_event(event: PlanApprovalEvent, action_name: str, as_json: bool = False) -> str:
    """Formats approval, rejection, or change request confirmation."""
    if as_json:
        return format_json(event)
    
    lines = [
        "=" * 60,
        f" PLAN {action_name.upper()} CONFIRMATION",
        "=" * 60,
        f" Project ID:     {event.project_id}",
        f" Graph Version:  v{event.graph_version}",
        f" Action:         {event.action.value}",
        f" Reviewer:       {event.reviewer_id}",
        f" Content Hash:   sha256:{event.graph_content_hash}",
        f" Status:         {event.previous_status} -> {event.resulting_status}",
        f" Timestamp:      {event.created_at}",
    ]
    notes = (event.metadata or {}).get("notes", "")
    if notes:
        lines.append(f" Notes:          {notes}")
    if event.reason:
        lines.append(f" Reason:         {event.reason}")
    lines.append("=" * 60)
    return "\n".join(lines)


def format_execution_result(result: GraphExecutionResult, as_json: bool = False) -> str:
    """Formats graph execution outcome."""
    if as_json:
        return format_json(result)
    
    lines = [
        "=" * 60,
        f" EXECUTION COMPLETED: [{result.status.value}]",
        "=" * 60,
        f" Project ID:       {result.project_id}",
        f" Graph Version:    v{result.graph_version}",
        f" Tasks Completed:  {len(result.tasks_completed)} ({', '.join(result.tasks_completed) if result.tasks_completed else 'None'})",
        f" Tasks Failed:     {len(result.tasks_failed)} ({', '.join(result.tasks_failed) if result.tasks_failed else 'None'})",
        f" Tasks Paused:     {len(result.tasks_paused)} ({', '.join(result.tasks_paused) if result.tasks_paused else 'None'})",
        f" Total Duration:   {result.execution_duration_seconds:.2f}s",
    ]
    if result.reason:
        lines.append(f" Reason:           {result.reason}")
    lines.append("=" * 60)
    if result.status.value == "COMPLETED" and result.tasks_completed:
        lines.append(
            f" Next step: Run 'aeo status {result.project_id}' or 'aeo integrate {result.project_id} --policy direct_merge' if using worktree MANUAL_REVIEW."
        )
    return "\n".join(lines)


def format_project_summary(summary: ProjectSummary, as_json: bool = False) -> str:
    """Formats project status summary."""
    if as_json:
        return format_json(summary)
    
    lines = [
        "=" * 60,
        f" PROJECT STATUS: {summary.name}",
        "=" * 60,
        f" Project ID:        {summary.project_id}",
        f" Status:            [{summary.status.value}]",
        f" Active Version:    v{summary.active_graph_version}",
        f" Graph Status:      [{summary.graph_status}]",
        f" Tasks Completed:   {summary.tasks_completed} / {summary.tasks_total}",
        f" Tasks Failed:      {summary.tasks_failed}",
        f" Tasks Paused:      {summary.tasks_paused}",
        f" Tasks Pending:     {summary.tasks_pending}",
        f" Last Updated:      {summary.updated_at}",
        "=" * 60,
    ]
    return "\n".join(lines)


def format_task_failures(failures: list[dict[str, Any]], as_json: bool = False) -> str:
    """Formats structured task failure and diagnostic history."""
    if as_json:
        return format_json(failures)

    if not failures:
        return "   No failure records recorded for this task."

    lines = []
    lines.append("   " + "-" * 56)
    lines.append("   DIAGNOSTIC FAILURE HISTORY:")
    for f in failures:
        diag = f.get("diagnostic", {})
        lines.append(f"   * [Attempt {f.get('attempt_number')}] Class: [{f.get('failure_class')}] | Status: [{f.get('remediation_status')}]")
        lines.append(f"     Error Type:   {diag.get('error_type')}")
        lines.append(f"     Error Msg:    {diag.get('error_message')}")
        if diag.get("failed_test_name"):
            lines.append(f"     Failed Test:  {diag.get('failed_test_name')}")
        if diag.get("suspect_files"):
            lines.append(f"     Suspects:     {', '.join(diag.get('suspect_files'))}")
        lines.append(f"     Reason:       {f.get('classification_reason')}")
        lines.append(f"     Recorded:     {f.get('created_at')}")
    lines.append("   " + "-" * 56)
    return "\n".join(lines)


def format_documentation_audit(audit: Any, as_json: bool = False) -> str:
    """Formats living documentation audit results."""
    if as_json:
        return format_json(audit)

    if not audit:
        return "No documentation audit report found for this project."

    is_valid = getattr(audit, "is_valid", False)
    errors_count = getattr(audit, "errors_count", 0)
    warnings_count = getattr(audit, "warnings_count", 0)
    tested_count = getattr(audit, "tested_commands_count", 0)
    evidence_hash = getattr(audit, "evidence_hash", "")
    findings = getattr(audit, "findings", ())

    lines = [
        "=" * 60,
        f" LIVING DOCUMENTATION AUDIT: [{'VALID' if is_valid else 'INVALID'}]",
        "=" * 60,
        f" Audit ID:          {getattr(audit, 'id', '')}",
        f" Project ID:        {getattr(audit, 'project_id', '')}",
        f" Graph Version:     v{getattr(audit, 'graph_version', 1)}",
        f" Validity Status:   {'PASSED (Clean ground-truth)' if is_valid else 'FAILED (Errors detected)'}",
        f" Errors:            {errors_count}",
        f" Warnings (Drift):  {warnings_count}",
        f" Tested Snippets:   {tested_count}",
        f" Evidence Hash:     {evidence_hash[:16]}..." if evidence_hash else " Evidence Hash:     None",
        f" Created At:        {getattr(audit, 'created_at', '')}",
        "-" * 60,
    ]

    if not findings:
        lines.append(" Findings: (None — all documentation artifacts verified)")
    else:
        lines.append(" Findings:")
        for f in findings:
            sev = getattr(f, "severity", "")
            sev_val = sev.value if hasattr(sev, "value") else str(sev)
            ft = getattr(f, "finding_type", "")
            ft_val = ft.value if hasattr(ft, "value") else str(ft)
            msg = getattr(f, "message", "")
            path = getattr(f, "file_path", "")
            line_no = getattr(f, "line_number", None)
            loc = f"{path}:{line_no}" if line_no else path
            lines.append(f"   * [{sev_val}] [{ft_val}] {loc}")
            lines.append(f"     {msg}")

    lines.append("=" * 60)
    return "\n".join(lines)


def format_documentation_scaffold(scaffold: str, as_json: bool = False) -> str:
    """Formats generated documentation scaffold."""
    if as_json:
        return format_json({"scaffold": scaffold})
    return scaffold


def format_constitution_audit(result: dict[str, Any], as_json: bool = False) -> str:
    """Formats constitution compliance audit results."""
    if as_json:
        return format_json(result)

    compliant = result.get("compliant", False)
    lines = [
        "=" * 60,
        f" CONSTITUTION COMPLIANCE AUDIT: [{'PASSED' if compliant else 'FAILED'}]",
        "=" * 60,
        f" Project ID:    {result.get('project_id', '')}",
        f" Compliance:    {'PASSED - No constitutional violations detected' if compliant else 'FAILED'}",
        "=" * 60,
    ]
    return "\n".join(lines)


def format_constitution_spec(spec: Any, as_json: bool = False) -> str:
    """Formats compiled constitution specification."""
    if as_json:
        return format_json(spec)

    rules = getattr(spec, "rules", ())
    checksum = getattr(spec, "checksum", "")
    lines = [
        "=" * 60,
        f" ENGINEERING CONSTITUTION SPECIFICATION",
        "=" * 60,
        f" Version:           {getattr(spec, 'version', '1.0.0')}",
        f" Rules Count:       {len(rules)}",
    ]
    if checksum:
        lines.append(f" Checksum:          {checksum[:16]}...")
    lines.append("-" * 60)
    for r in rules:
        r_id = getattr(r, "id", "")
        cat = getattr(r, "category", "")
        cat_name = getattr(cat, "name", str(cat))
        title = getattr(r, "title", "")
        norm = getattr(r, "normative_text", "")
        lines.append(f" * [{r_id}] [{cat_name}] {title}: {norm}")

    lines.append("=" * 60)
    return "\n".join(lines)



def format_project_discoveries(discoveries: list[dict[str, Any]], as_json: bool = False) -> str:
    """Formats dynamic task discovery audit history."""
    if as_json:
        return format_json(discoveries)

    if not discoveries:
        return "No dynamic task discoveries recorded for this project."

    lines = [
        "=" * 60,
        f" DYNAMIC TASK DISCOVERY AUDIT ({len(discoveries)} records)",
        "=" * 60,
    ]
    for d in discoveries:
        lines.append(f" * Record ID:     {d.get('id')}")
        lines.append(f"   Parent Task:   {d.get('parent_task_id')}")
        lines.append(f"   Relationship:  {d.get('relationship')}")
        lines.append(f"   Discovered:    {', '.join(d.get('discovered_task_ids', []))}")
        lines.append(f"   Reason:        {d.get('reason')}")
        lines.append(f"   Fingerprint:   {d.get('fingerprint')[:16]}...")
        lines.append(f"   Created At:    {d.get('created_at')}")
        lines.append("-" * 60)
    return "\n".join(lines)


# -----------------------------------------------------------------------------
# Phase 4 Formatters: Economics, Routing & Intelligence
# -----------------------------------------------------------------------------

def format_economics_summary(data: dict[str, Any], as_json: bool = False) -> str:
    """Formats project economics, token usage, and budget reservation state."""
    if as_json:
        return format_json(data)

    actual_spend_val = data.get("total_actual_spend_usd")
    actual_spend_str = f"${actual_spend_val:.4f}" if actual_spend_val is not None else "N/A"
    res_counts = data.get("reservations_by_status", {})

    lines = [
        "=" * 60,
        " PROJECT EXECUTION ECONOMICS & BUDGET LEDGER",
        "=" * 60,
        f" Project ID:             {data.get('project_id')}",
        f" Graph Version:          {data.get('graph_version')}",
        "-" * 60,
        f" Budget Limit (USD):     ${data.get('budget_limit_usd', 0.0):.2f}",
        f" Estimated Spend (USD):  ${data.get('total_estimated_spend_usd', 0.0):.4f}",
        f" Actual Spend (USD):     {actual_spend_str}",
        f" Pending Reserved (USD): ${data.get('pending_reserved_usd', 0.0):.4f}",
        f" Remaining Budget (USD): ${data.get('remaining_budget_usd', 0.0):.4f}",
        "-" * 60,
        f" Total Invocations:      {data.get('total_invocations', 0)}",
        f" Input Tokens:           {data.get('total_input_tokens', 0):,}",
        f" Output Tokens:          {data.get('total_output_tokens', 0):,}",
        f" Total Tokens:           {data.get('total_tokens', 0):,}",
        "-" * 60,
        " Budget Reservations Breakdown:",
        f"   * PENDING:                 {res_counts.get('PENDING', 0)}",
        f"   * COMMITTED:               {res_counts.get('COMMITTED', 0)}",
        f"   * RELEASED:                {res_counts.get('RELEASED', 0)}",
        f"   * RECONCILIATION REQUIRED: {res_counts.get('RECONCILIATION_REQUIRED', 0)}",
        "=" * 60,
    ]
    return "\n".join(lines)


def format_budget_mutation(record: BudgetLimitMutationRecord, as_json: bool = False) -> str:
    """Formats budget limit mutation audit event."""
    if as_json:
        return format_json(record)

    lines = [
        "=" * 60,
        " BUDGET LIMIT MUTATION RECORDED",
        "=" * 60,
        f" Mutation ID:       {record.id}",
        f" Project ID:        {record.project_id}",
        f" Operator ID:       {record.operator_id}",
        f" Previous Spend:    ${record.previous_max_spend_usd:.2f}" if record.previous_max_spend_usd is not None else " Previous Spend:    N/A",
        f" New Spend Limit:   ${record.new_max_spend_usd:.2f}",
        f" Previous Tokens:   {record.previous_max_tokens:,}" if record.previous_max_tokens is not None else " Previous Tokens:   N/A",
        f" New Token Limit:   {record.new_max_tokens:,}" if record.new_max_tokens is not None else " New Token Limit:   N/A",
        f" Reason:            {record.reason}",
        f" Recorded At:       {record.created_at}",
        "=" * 60,
    ]
    return "\n".join(lines)


def format_routing_decisions(decisions: list[RoutingDecision], as_json: bool = False) -> str:
    """Formats audit trail of routing decisions."""
    if as_json:
        return format_json(decisions)

    if not decisions:
        return "No routing decisions recorded for this project."

    lines = [
        "=" * 60,
        f" ROUTING DECISIONS AUDIT ({len(decisions)} records)",
        "=" * 60,
    ]
    for d in decisions:
        task_str = f"Task: {d.task_id}" if d.task_id else f"Run: {d.run_id} (System)"
        lines.append(f" * Decision ID:    {d.id}")
        lines.append(f"   Target:         {task_str}")
        lines.append(f"   Category:       {d.category} (Risk: {d.risk_level})")
        lines.append(f"   Selected:       {d.selected_provider} / {d.selected_model}")
        lines.append(f"   Policy Version: {d.policy_version}")
        lines.append(f"   Reason:         {d.decision_reason}")
        lines.append(f"   Fallback:       {'YES' if d.is_fallback else 'NO'}")
        lines.append(f"   Created At:     {d.created_at}")
        lines.append("-" * 60)
    return "\n".join(lines)


def format_routing_test_result(decision: RoutingDecision, as_json: bool = False) -> str:
    """Formats the outcome of a deterministic routing test."""
    if as_json:
        return format_json(decision)

    lines = [
        "=" * 60,
        " DETERMINISTIC ROUTING TEST OUTCOME",
        "=" * 60,
        f" Category:       {decision.category}",
        f" Risk Level:     {decision.risk_level}",
        f" Provider:       {decision.selected_provider}",
        f" Model:          {decision.selected_model}",
        f" Policy Version: {decision.policy_version}",
        f" Decision Rule:  {decision.decision_reason}",
        f" Fallback Used:  {'YES' if decision.is_fallback else 'NO'}",
        "=" * 60,
    ]
    return "\n".join(lines)


def format_intelligence_report(report: ExecutionIntelligenceReport, as_json: bool = False) -> str:
    """Formats an execution intelligence analysis report with provider reliability and advisory recommendations."""
    if as_json:
        return format_json(report)

    lines = [
        "=" * 60,
        " EXECUTION INTELLIGENCE & OPTIMIZATION REPORT",
        "=" * 60,
        f" Report ID:       {report.report_id}",
        f" Project ID:      {report.project_id} (Graph Version: {report.graph_version})",
        f" Policy Version:  {report.analysis_policy_version}",
        f" Created At:      {report.created_at}",
        "-" * 60,
        f" Total Invocations:  {report.total_model_invocations}",
        f" Total Spend:        ${report.total_spend_usd:.4f}",
        f" Total Tokens:       {report.total_tokens:,}",
        f" Retry Overhead:     ${report.retry_spend_usd:.4f}",
        f" Repair Overhead:    ${report.repair_spend_usd:.4f}",
        "=" * 60,
        " PROVIDER PERFORMANCE STATISTICS:",
    ]
    for key, p_stats in report.provider_stats.items():
        lines.append(f"   * [{p_stats.provider} / {p_stats.model}]")
        lines.append(f"       Invocations:   {p_stats.total_invocations} ({p_stats.successful_invocations} success, {p_stats.failed_invocations} failed)")
        lines.append(f"       Success Rate:  {p_stats.provider_success_rate * 100:.1f}%")
        lines.append(f"       Avg Latency:   {p_stats.avg_latency_ms:.1f} ms")
        lines.append(f"       Spend:         ${p_stats.estimated_cost_usd:.4f}")

    lines.append("-" * 60)
    lines.append(" CATEGORY EXECUTION ECONOMICS & RELIABILITY:")
    for cat_name, c_stats in report.category_stats.items():
        lines.append(f"   * [{cat_name}] (Risk: {c_stats.risk_level})")
        lines.append(f"       Tasks:         {c_stats.total_tasks} ({c_stats.completed_tasks} completed, {c_stats.task_success_rate * 100:.1f}% success)")
        lines.append(f"       Failures:      {c_stats.verification_failure_count} verif, {c_stats.infrastructure_failure_count} infra, {c_stats.security_failure_count} security")
        lines.append(f"       Retries/Task:  {c_stats.avg_retries_per_task:.2f} (Repair Success: {c_stats.repair_success_rate * 100:.1f}%)")
        lines.append(f"       Total Spend:   ${c_stats.total_cost_usd:.4f} (Avg/Completed: ${c_stats.avg_cost_per_completed_task:.4f})")

    lines.append("-" * 60)
    lines.append(f" ADVISORY RECOMMENDATIONS ({len(report.recommendations)} items):")
    for r in report.recommendations:
        prop_str = f" -> PROPOSED: {r.proposed_provider}/{r.proposed_model}" if r.proposed_provider else " (LOCKED TO PRIMARY)"
        lines.append(f"   * [{r.task_category}] [{r.confidence.value}]{prop_str}")
        lines.append(f"       Current:     {r.current_provider}/{r.current_model}")
        lines.append(f"       Rationale:   {r.rationale}")
        lines.append(f"       Constraints: {', '.join(r.constraints)}")
        lines.append(f"       Advisory:    {'YES' if r.is_advisory_only else 'NO'}")

    lines.append("=" * 60)
    return "\n".join(lines)


def format_constitution_spec(spec: ConstitutionSpec, as_json: bool = False) -> str:
    """Formats a ConstitutionSpec with rule breakdown by category and operational policy scopes."""
    if as_json:
        return format_json(spec.to_dict())

    lines = [
        "=" * 60,
        " ENGINEERING CONSTITUTION SPECIFICATION",
        " PROJECT CONSTITUTION SPECIFICATION",
        "=" * 60,
        f" Version:         {spec.version}",
        f" Provenance:      {spec.provenance}",
        f" Checksum:        {spec.checksum}",
        f" Loaded At:       {spec.loaded_at}",
        f" Rules Count:     {len(spec.rules)}",
        f" Policies Count:  {len(spec.policies)}",
        "=" * 60,
        " CONSTITUTIONAL INVARIANTS BY PRECEDENCE:",
    ]
    for rule in sorted(spec.rules, key=lambda r: (r.precedence, r.id)):
        status_str = "ENABLED" if rule.enabled else "DISABLED"
        lines.append(f"   * [{rule.id}] [PRECEDENCE {rule.precedence}: {rule.category.name}] ({status_str})")
        for line in rule.normative_text.strip().splitlines():
            lines.append(f"       {line}")

    lines.append("-" * 60)
    lines.append(" OPERATIONAL POLICIES:")
    for pol in sorted(spec.policies, key=lambda p: p.name):
        lines.append(f"   * [{pol.name.upper()}] (Source: {pol.source_file})")
        for s_name, s_items in pol.sections:
            lines.append(f"       [{s_name}] ({len(s_items)} entries)")
            for item in s_items[:5]:
                lines.append(f"         - {item}")
            if len(s_items) > 5:
                lines.append(f"         ... and {len(s_items) - 5} more")

    lines.append("=" * 60)
    return "\n".join(lines)


def format_constitution_audit(report: dict[str, Any], as_json: bool = False) -> str:
    """Formats a constitutional compliance and integrity audit report."""
    if as_json:
        return format_json(report)

    status_str = "COMPLIANT" if report.get("is_compliant") else "NON-COMPLIANT"
    pass_str = "[PASSED]" if report.get("is_compliant") else "[FAILED]"
    lines = [
        "=" * 60,
        f" CONSTITUTION COMPLIANCE AUDIT: {pass_str}",
        " CONSTITUTIONAL COMPLIANCE & INTEGRITY AUDIT",
        "=" * 60,
        f" Project ID:      {report.get('project_id')} ({report.get('project_name', 'Unknown')})",
        f" Status:          {status_str}",
        f" Risk Level:      {report.get('risk_level')}",
        f" Provenance:      {report.get('provenance')}",
        f" Checksum:        {report.get('constitution_checksum')}",
        f" Audited At:      {report.get('audited_at')}",
        "-" * 60,
        f" Rules Audited:           {report.get('rules_count')}",
        f" Policies Audited:        {report.get('policies_count')}",
        f" Critical Violations:     {report.get('critical_violations_count', 0)}",
        f" Total Findings:          {report.get('findings_count', 0)}",
        "=" * 60,
    ]

    findings = report.get("findings", [])
    if findings:
        lines.append(" AUDIT FINDINGS:")
        for f in findings:
            pattern_str = f" (Pattern: {f.get('matched_pattern')})" if f.get("matched_pattern") else ""
            lines.append(f"   * [{f.get('severity')}] [{f.get('rule_id')}]{pattern_str}")
            lines.append(f"       {f.get('message')}")
    else:
        lines.append(" All constitutional rules and hierarchical invariants verified compliant.")

    lines.append("=" * 60)
    return "\n".join(lines)


# -----------------------------------------------------------------------------
# Phase 6: Living Documentation Formatters
# -----------------------------------------------------------------------------

def format_documentation_audit(report: Any, as_json: bool = False) -> str:
    """Formats a DocumentationAuditReport into human-readable text or JSON."""
    if as_json:
        if hasattr(report, "findings"):
            data = {
                "id": report.id,
                "project_id": report.project_id,
                "graph_version": report.graph_version,
                "task_id": report.task_id,
                "is_valid": report.is_valid,
                "errors_count": report.errors_count,
                "warnings_count": report.warnings_count,
                "tested_commands_count": report.tested_commands_count,
                "evidence_hash": report.evidence_hash,
                "created_at": report.created_at,
                "findings": [f.to_dict() if hasattr(f, "to_dict") else f for f in report.findings],
            }
        else:
            data = report
        return json.dumps(data, indent=2)

    status_tag = "VALID" if getattr(report, "is_valid", False) else "INVALID"
    status_detail = "PASSED (Clean ground-truth)" if getattr(report, "is_valid", False) else "DEFECTS FOUND"
    lines = [
        "=" * 60,
        f" LIVING DOCUMENTATION AUDIT: [{status_tag}]",
        "=" * 60,
        f" Audit ID:        {getattr(report, 'id', 'N/A')}",
        f" Project ID:      {getattr(report, 'project_id', 'N/A')} (Version: {getattr(report, 'graph_version', 1)})",
        f" Task ID:         {getattr(report, 'task_id', None) or '(Project-wide)'}",
        f" Status:          {status_detail}",
        f" Evidence Hash:   {getattr(report, 'evidence_hash', 'N/A')[:16]}...",
        f" Created At:      {getattr(report, 'created_at', 'N/A')}",
        "-" * 60,
        f" Tested Snippets: {getattr(report, 'tested_commands_count', 0)}",
        f" Total Errors:    {getattr(report, 'errors_count', 0)}",
        f" Total Warnings:  {getattr(report, 'warnings_count', 0)}",
        "=" * 60,
    ]

    findings = getattr(report, "findings", [])
    if findings:
        lines.append(" VERIFICATION FINDINGS:")
        for f in findings:
            f_type = getattr(f, "finding_type", "Finding")
            if hasattr(f_type, "value"):
                f_type = f_type.value
            f_sev = getattr(f, "severity", "Severity")
            if hasattr(f_sev, "value"):
                f_sev = f_sev.value
            f_path = getattr(f, "file_path", "")
            f_line = f":{getattr(f, 'line_number', '')}" if getattr(f, "line_number", None) else ""
            lines.append(f"   * [{f_sev}] [{f_type}] in {f_path}{f_line}")
            lines.append(f"       {getattr(f, 'message', '')}")
            if getattr(f, "evidence", ""):
                lines.append(f"       Evidence: {getattr(f, 'evidence', '')}")
    else:
        lines.append(" All documentation artifacts verified consistent with ground truth.")

    lines.append("=" * 60)
    return "\n".join(lines)


def format_documentation_audits_history(audits: list[Any], as_json: bool = False) -> str:
    """Formats a list of historical documentation audits."""
    if as_json:
        serialized = []
        for a in audits:
            if hasattr(a, "findings"):
                serialized.append({
                    "id": a.id,
                    "project_id": a.project_id,
                    "graph_version": a.graph_version,
                    "task_id": a.task_id,
                    "is_valid": a.is_valid,
                    "errors_count": a.errors_count,
                    "warnings_count": a.warnings_count,
                    "evidence_hash": a.evidence_hash,
                    "created_at": a.created_at,
                })
            else:
                serialized.append(a)
        return json.dumps(serialized, indent=2)

    if not audits:
        return "No documentation audits recorded for this project."

    lines = [
        "=" * 70,
        " HISTORICAL LIVING DOCUMENTATION AUDITS",
        "=" * 70,
        f"{'Audit ID':<38} {'Status':<10} {'Errors':<8} {'Warnings':<10} {'Created At'}",
        "-" * 70,
    ]
    for a in audits:
        st = "VALID" if getattr(a, "is_valid", False) else "INVALID"
        lines.append(
            f"{getattr(a, 'id', ''):<38} {st:<10} {getattr(a, 'errors_count', 0):<8} {getattr(a, 'warnings_count', 0):<10} {getattr(a, 'created_at', '')[:19]}"
        )
    lines.append("=" * 70)
    return "\n".join(lines)


def format_documentation_scaffold(content: str, doc_class: str = "README", as_json: bool = False) -> str:
    """Formats generated scaffold content."""
    if as_json:
        return json.dumps({"class": doc_class, "scaffold": content, "content": content}, indent=2)
    return content


def format_release_gate_report(report: Any, as_json: bool = False) -> str:
    """Formats a ReleaseGateReport for CLI presentation."""
    if as_json:
        if hasattr(report, "to_dict"):
            return json.dumps(report.to_dict(), indent=2)
        return json.dumps(report, indent=2, default=str)

    status_val = getattr(report, "status", "UNKNOWN")
    if hasattr(status_val, "value"):
        status_str = status_val.value
    else:
        status_str = str(status_val)

    lines = [
        "=" * 70,
        " RELEASE VERIFICATION GATE REPORT",
        "=" * 70,
        f" Project ID:      {getattr(report, 'project_id', '')} (Graph Version: {getattr(report, 'graph_version', 1)})",
        f" Overall Status:  {status_str}",
        f" Evidence Hash:   {getattr(report, 'evidence_hash', '')}",
        f" Created At:      {getattr(report, 'created_at', '')}",
        "-" * 70,
        f" Summary:         {getattr(report, 'summary', '')}",
        "=" * 70,
        " INDIVIDUAL VERIFICATION CHECKS:",
        "-" * 70,
    ]

    checks = getattr(report, "checks", ())
    for c in checks:
        c_name = getattr(c, "name", "")
        c_passed = getattr(c, "passed", False)
        c_status = getattr(c, "status", "")
        if hasattr(c_status, "value"):
            c_status_str = c_status.value
        else:
            c_status_str = str(c_status)
        c_msg = getattr(c, "message", "")
        c_ev = getattr(c, "evidence", "")

        mark = "✓ PASS" if c_passed else f"✗ {c_status_str}"
        lines.append(f" [{mark:<8}] {c_name}")
        lines.append(f"             {c_msg}")
        if c_ev:
            lines.append(f"             Evidence: {c_ev}")

    lines.append("=" * 70)
    return "\n".join(lines)


def format_benchmark_scorecard(scorecard: BenchmarkScorecard, as_json: bool = False) -> str:
    """Formats a BenchmarkScorecard into ASCII summary or JSON."""
    if as_json:
        if hasattr(scorecard, "to_dict") and callable(scorecard.to_dict):
            return json.dumps(scorecard.to_dict(), indent=2)
        return json.dumps(scorecard, indent=2, default=str)

    lines = [
        "=" * 75,
        " AUXILIARY REASONING OFFLINE BENCHMARK SCORECARD",
        "=" * 75,
        f" Scorecard ID:     {scorecard.id}",
        f" Benchmark Run ID: {scorecard.run_id}",
        f" Dataset:          {scorecard.dataset_version} (Hash: {scorecard.dataset_hash[:12]}...)",
        f" Target Provider:  {scorecard.provider}",
        f" Target Model:     {scorecard.model}",
        f" Category Scope:   {scorecard.category}",
        f" Evaluator Ver:    {scorecard.evaluator_version}",
        f" Pricing Ver:      {scorecard.pricing_schedule_version}",
        f" Evidence Hash:    {scorecard.evidence_hash}",
        f" Created At:       {scorecard.created_at}",
        "-" * 75,
        " AGGREGATE EVALUATION METRICS:",
        f"   Total Cases:    {scorecard.total_cases}",
        f"   Passed Cases:   {scorecard.passed_cases} ({scorecard.accuracy:.2%})",
        f"   Failed Cases:   {scorecard.failed_cases}",
        f"   Avg Latency:    {scorecard.avg_latency_ms:.2f} ms",
        f"   Total Tokens:   {scorecard.total_input_tokens + scorecard.total_output_tokens} (In: {scorecard.total_input_tokens}, Out: {scorecard.total_output_tokens})",
        f"   Total Spend:    ${scorecard.total_spend_usd:.6f} USD",
        "=" * 75,
        " CATEGORY BREAKDOWN:",
        "-" * 75,
    ]

    for cat_name, stats in sorted(scorecard.category_scores.items()):
        total = int(stats.get("total", 0))
        passed = int(stats.get("passed", 0))
        acc = stats.get("accuracy", 0.0)
        avg_s = stats.get("avg_score", 0.0)
        lines.append(f"   [{cat_name:<22}] Passed: {passed}/{total} ({acc:.1%}) | Avg Score: {avg_s:.4f}")

    lines.append("=" * 75)
    lines.append(" CASE RESULTS SUMMARY:")
    lines.append("-" * 75)

    for cr in scorecard.case_results:
        mark = "✓ PASS" if cr.passed else "✗ FAIL"
        err = f" - {cr.error_message}" if cr.error_message else ""
        lines.append(f"   [{mark:<6}] {cr.case_id:<14} | Score: {cr.score:.4f} | Latency: {cr.latency_ms:6.1f}ms | Spend: ${cr.cost_usd:.6f}{err}")

    lines.append("=" * 75)
    return "\n".join(lines)


def format_benchmark_list(scorecards: list[BenchmarkScorecard], as_json: bool = False) -> str:
    """Formats a list of benchmark scorecards."""
    if as_json:
        return json.dumps([s.to_dict() if hasattr(s, "to_dict") else s for s in scorecards], indent=2, default=str)

    if not scorecards:
        return "No benchmark scorecards found."

    lines = [
        "=" * 85,
        f" {'ID':<18} {'RUN ID':<18} {'PROVIDER':<10} {'MODEL':<20} {'ACCURACY':<10} {'SPEND':<10}",
        "=" * 85,
    ]
    for s in scorecards:
        lines.append(
            f" {s.id:<18} {s.run_id:<18} {s.provider:<10} {s.model:<20} {s.accuracy:>8.2%}   ${s.total_spend_usd:.4f}"
        )
    lines.append("=" * 85)
    return "\n".join(lines)


def format_governance_verdicts(verdicts: list[Any], as_json: bool = False) -> str:
    """Formats a list of governance evaluation verdicts."""
    if as_json:
        return json.dumps([v.to_dict() if hasattr(v, "to_dict") else v for v in verdicts], indent=2, default=str)

    if not verdicts:
        return "No eligible governance verdicts produced."

    lines = [
        "=" * 85,
        " POLICY GOVERNANCE EVIDENCE VERDICTS",
        "=" * 85,
        f" {'CATEGORY':<24} {'CANDIDATE':<24} {'STATUS':<26} {'ELIGIBLE'}",
        "-" * 85,
    ]
    for v in verdicts:
        cand = f"{v.candidate_provider}/{v.candidate_model}"
        el = "YES" if v.is_eligible else "NO"
        lines.append(f" {v.category:<24} {cand:<24} {v.status.value:<26} {el}")
        if v.rationale:
            lines.append(f"   Rationale: {v.rationale}")
    lines.append("=" * 85)
    return "\n".join(lines)


def format_policy_proposal(proposal: Any, as_json: bool = False) -> str:
    """Formats a PolicyProposal."""
    if as_json:
        return json.dumps(proposal.to_dict() if hasattr(proposal, "to_dict") else proposal, indent=2, default=str)

    lines = [
        "=" * 85,
        f" POLICY PROPOSAL: {proposal.proposal_id}",
        "=" * 85,
        f" Parent Version:      {proposal.parent_policy_version}",
        f" Target Version:      {proposal.target_policy_version}",
        f" Proposal Hash:       {proposal.proposal_hash}",
        f" Created At:          {proposal.created_at}",
        f" Affected Categories: {', '.join(proposal.affected_categories)}",
        f" Evidence IDs:        {', '.join(proposal.evidence_scorecard_ids)}",
        "-" * 85,
        f" Rationale:           {proposal.rationale}",
        "=" * 85,
        " PROPOSED CATEGORY RULES:",
        "-" * 85,
    ]
    for r in proposal.proposed_rules:
        lines.append(
            f"   [{r.category.value}] Risk: {r.risk_level.value} | Primary: {r.primary_provider}/{r.primary_model} | Fallback: {r.fallback_provider}/{r.fallback_model} | Downgrade: {r.allow_downgrade}"
        )
    lines.append("=" * 85)
    return "\n".join(lines)


def format_policy_presentation(presentation: dict[str, Any], as_json: bool = False) -> str:
    """Formats a read-only proposal presentation view."""
    if as_json:
        return json.dumps(presentation, indent=2, default=str)

    lines = [
        "=" * 85,
        f" POLICY REVIEW PRESENTATION: {presentation.get('proposal_id')}",
        "=" * 85,
        f" Status:              {presentation.get('status')}",
        f" Parent Version:      {presentation.get('parent_policy_version')}",
        f" Target Version:      {presentation.get('target_policy_version')}",
        f" Proposal Hash:       {presentation.get('proposal_hash')}",
        f" Created At:          {presentation.get('created_at')}",
        f" Affected Categories: {', '.join(presentation.get('affected_categories', []))}",
        "-" * 85,
        f" Rationale:           {presentation.get('rationale')}",
        "=" * 85,
    ]

    appr = presentation.get("approval_event")
    if appr:
        lines.extend([
            " HUMAN AUTHORIZATION RECORD:",
            f"   Action:            {appr.get('action')}",
            f"   Operator:          {appr.get('operator_id')}",
            f"   Reason:            {appr.get('reason')}",
            f"   Timestamp:         {appr.get('timestamp')}",
            "=" * 85,
        ])

    lines.append(" PROPOSED RULES:")
    for r in presentation.get("proposed_rules", []):
        lines.append(
            f"   [{r.get('category')}] Primary: {r.get('primary_provider')}/{r.get('primary_model')} | Fallback: {r.get('fallback_provider')}/{r.get('fallback_model')} | Allow Downgrade: {r.get('allow_downgrade')}"
        )
    lines.append("=" * 85)
    return "\n".join(lines)


def format_policy_approval_event(event: Any, as_json: bool = False) -> str:
    """Formats a PolicyApprovalEvent."""
    if as_json:
        return json.dumps(event.to_dict() if hasattr(event, "to_dict") else event, indent=2, default=str)

    lines = [
        "=" * 85,
        f" POLICY APPROVAL EVENT: {event.action.value}",
        "=" * 85,
        f" Proposal ID:    {event.proposal_id}",
        f" Proposal Hash:  {event.proposal_hash}",
        f" Operator:       {event.operator_id}",
        f" Reason:         {event.reason}",
        f" Timestamp:      {event.timestamp}",
        "=" * 85,
    ]
    return "\n".join(lines)


def format_active_policy_state(state: dict[str, Any], as_json: bool = False) -> str:
    """Formats active policy pointer state and history."""
    if as_json:
        return json.dumps(state, indent=2, default=str)

    lines = [
        "=" * 85,
        " ACTIVE ROUTING POLICY STATE",
        "=" * 85,
        f" Active Version:     {state.get('active_version')}",
        f" Active Policy Hash: {state.get('active_policy_hash')}",
        f" Activated By:       {state.get('activated_by')}",
        f" Activated At:       {state.get('activated_at')}",
        "=" * 85,
        " ACTIVATION & ROLLBACK HISTORY:",
        "-" * 85,
    ]
    for h in state.get("activation_history", []):
        act = h.get("action")
        ver = h.get("target_version") or h.get("version")
        op = h.get("operator_id")
        ts = h.get("timestamp")
        rs = f" ({h.get('reason')})" if h.get("reason") else ""
        lines.append(f"   [{act:<8}] Version: {ver:<10} | Operator: {op:<16} | Time: {ts}{rs}")
    lines.append("=" * 85)
    return "\n".join(lines)


def format_project_diff(diff_data: dict[str, Any], as_json: bool = False) -> str:
    """Formats project task worktree diffs."""
    if as_json:
        return format_json(diff_data)

    project_id = diff_data.get("project_id", "")
    tasks = diff_data.get("tasks", {})
    lines = [
        "=" * 80,
        f" WORKTREE DIFF SUMMARY: Project {project_id}",
        "=" * 80,
    ]
    if not tasks:
        lines.append(" No worktree diffs found.")
    else:
        for tid, tdiff in tasks.items():
            lines.append(f" Task: {tid} (Branch: {tdiff.get('branch', 'unknown')})")
            lines.append("-" * 80)
            stat = tdiff.get("stat", "").strip()
            if stat:
                lines.append(" Stat:")
                for s in stat.splitlines():
                    lines.append(f"   {s}")
            files = tdiff.get("files", [])
            if files:
                lines.append(f" Files changed ({len(files)}): {', '.join(files)}")
            udiff = tdiff.get("diff", "").strip()
            if udiff:
                lines.append(" Diff:")
                diff_lines = udiff.splitlines()
                for dl in diff_lines[:100]:
                    lines.append(f"   {dl}")
                if len(diff_lines) > 100:
                    lines.append(f"   ... ({len(diff_lines) - 100} lines truncated)")
            lines.append("=" * 80)
    return "\n".join(lines)


def format_integration_results(results: dict[str, Any], as_json: bool = False) -> str:
    """Formats task integration results."""
    if as_json:
        return format_json(results)

    lines = [
        "=" * 80,
        f" PROJECT INTEGRATION REPORT: {results.get('project_id', '')}",
        "=" * 80,
        f" Policy: {results.get('policy', 'direct_merge')}",
        "-" * 80,
    ]
    task_results = results.get("task_results", {})
    if not task_results:
        lines.append(" No tasks processed for integration.")
    else:
        for tid, r in task_results.items():
            status = r.get("status", "UNKNOWN")
            msg = r.get("message", "")
            commit = r.get("commit_sha", "")
            lines.append(f"   Task [{tid}]: {status}")
            if commit:
                lines.append(f"     Commit: {commit}")
            if msg:
                lines.append(f"     Details: {msg}")
    lines.append("=" * 80)
    return "\n".join(lines)


def format_project_report(data: dict[str, Any], as_json: bool = False) -> str:
    """Formats full project engineering report in structured Markdown."""
    if as_json:
        return format_json(data)

    p = data.get("project", {})
    s = data.get("summary", {})
    g = data.get("graph", {})
    r = data.get("review", {})
    diff = data.get("diff", {})
    econ = data.get("economics", {})

    lines = [
        f"# AEO Engineering Status Report: {p.get('name', 'Unknown')}",
        "",
        "## 1. Project Overview",
        f"- **Project ID:** `{p.get('id', 'N/A')}`",
        f"- **Root Path:** `{p.get('root_path', 'N/A')}`",
        f"- **Status:** `{s.get('status', 'N/A')}`",
        f"- **Active Graph Version:** `v{s.get('active_graph_version', 1)}`",
        f"- **Graph Status:** `{s.get('graph_status', 'N/A')}`",
        f"- **Tasks Completed:** `{s.get('tasks_completed', 0)} / {s.get('tasks_total', 0)}`",
        f"- **Tasks Failed:** `{s.get('tasks_failed', 0)}`",
        f"- **Tasks Paused:** `{s.get('tasks_paused', 0)}`",
        f"- **Created At:** `{p.get('created_at', 'N/A')}`",
        f"- **Updated At:** `{p.get('updated_at', 'N/A')}`",
        "",
        "### Specification",
        "```",
        str(p.get("specification", "")).strip(),
        "```",
        "",
        "## 2. Task Graph Execution Status",
        "| Task ID | Title | Category | Status | Verification |",
        "| :--- | :--- | :--- | :--- | :--- |",
    ]

    tasks = g.get("tasks", {})
    if isinstance(tasks, dict) and tasks:
        for tid, t in sorted(tasks.items()):
            title = t.get("title", "") if isinstance(t, dict) else getattr(t, "title", "")
            cat = t.get("category", "") if isinstance(t, dict) else getattr(t, "category", "")
            status = t.get("status", "") if isinstance(t, dict) else getattr(t, "status", "")
            verif = t.get("verification_status", "") if isinstance(t, dict) else getattr(t, "verification_status", "")
            lines.append(f"| `{tid}` | {title} | `{cat}` | **{status}** | `{verif}` |")
    else:
        lines.append("| *No tasks recorded* | - | - | - | - |")

    lines.extend([
        "",
        "## 3. Review & Governance Authorization Trail",
        f"- **Canonical Hash:** `{r.get('content_hash', 'N/A')}`",
        f"- **Review State:** `{r.get('review_status', 'N/A')}`",
        "",
        "## 4. Worktree Integration & Changes",
    ])
    mod_files = diff.get("modified_files", []) if isinstance(diff, dict) else []
    if mod_files:
        lines.append(f"- **Modified Files ({len(mod_files)}):**")
        for f in mod_files:
            lines.append(f"  - `{f}`")
    else:
        lines.append("- *No unstaged/uncommitted files or worktrees clean.*")

    if econ and isinstance(econ, dict):
        lines.extend([
            "",
            "## 5. Token Economics & Resource Usage",
            f"- **Total Tokens:** {econ.get('total_tokens', 0)}",
            f"- **Estimated Cost:** ${float(econ.get('estimated_cost_usd', 0.0)):.4f}",
        ])

    return "\n".join(lines)

