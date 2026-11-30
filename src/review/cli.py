"""Interactive ASCII/Text Plan Review CLI."""

from src.review.service import PlanReviewService


class ReviewCLI:
    """Renders human-readable plan presentations and handles interactive CLI review commands."""

    def __init__(self, service: PlanReviewService):
        self.service = service

    def show_plan(self, project_id: str, version: int | None = None) -> str:
        """Renders a comprehensive ASCII dashboard of the candidate plan."""
        pres = self.service.present_plan(project_id, version)

        lines: list[str] = []
        lines.append("=" * 80)
        lines.append(" PLAN REVIEW DASHBOARD (HUMAN AUTHORIZATION BOUNDARY)")
        lines.append("=" * 80)
        lines.append(f" Project:      {pres.project_name} ({pres.project_id})")
        lines.append(f" Graph Version: v{pres.graph_version}")
        lines.append(f" Status:        [{pres.graph_status}]")
        lines.append(f" Content Hash:  sha256:{pres.content_hash}")
        lines.append(f" Created:       {pres.created_at}")
        lines.append("-" * 80)
        lines.append(f" Specification:")
        for spec_line in pres.specification.strip().splitlines():
            lines.append(f"   {spec_line}")
        lines.append("-" * 80)
        lines.append(" COMPLEXITY & PLANNING METRICS:")
        lines.append(f"   Tasks: {pres.tasks_count}   |   Dependencies: {pres.dependencies_count}   |   Max Depth: {pres.max_depth}   |   Max Fanout: {pres.max_fanout}")

        if pres.quality_warnings:
            lines.append("-" * 80)
            lines.append(" QUALITY WARNINGS (NON-BLOCKING):")
            for w in pres.quality_warnings:
                code = w.get("rule_id", "WARN")
                msg = w.get("message", "")
                lines.append(f"   [!] {code}: {msg}")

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
            if t['objective']:
                lines.append(f"     Objective: {t['objective']}")
            if t['dependencies']:
                lines.append(f"     Prerequisites: {', '.join(t['dependencies'])}")
            else:
                lines.append(f"     Prerequisites: None (Root Task)")
            if t['acceptance_criteria']:
                lines.append(f"     Acceptance Criteria:")
                for ac in t['acceptance_criteria']:
                    lines.append(f"       - {ac}")
            if t['verification_commands']:
                lines.append(f"     Verification Commands:")
                for vc in t['verification_commands']:
                    lines.append(f"       $ {vc}")

        lines.append("\n" + "=" * 80)
        lines.append(" ACTIONS: approve-plan | reject-plan | request-changes")
        lines.append(f" Expected Hash for Confirmation: {pres.content_hash}")
        lines.append("=" * 80)

        return "\n".join(lines)

    def approve_plan(
        self,
        project_id: str,
        version: int,
        expected_content_hash: str,
        notes: str = "",
    ) -> str:
        """Executes plan approval and returns formatted confirmation message."""
        graph, event = self.service.approve_plan(
            project_id=project_id,
            version=version,
            expected_content_hash=expected_content_hash,
            notes=notes,
        )
        return (
            f"SUCCESS: Plan v{graph.version} for project '{project_id}' APPROVED.\n"
            f"Reviewer: {event.reviewer_id}\n"
            f"Content Hash: {event.graph_content_hash}\n"
            f"Timestamp: {event.created_at}\n"
            f"Graph is now immutable and ready for activation."
        )

    def reject_plan(
        self,
        project_id: str,
        version: int,
        expected_content_hash: str,
        reason: str,
    ) -> str:
        """Executes plan rejection and returns formatted confirmation message."""
        graph, event = self.service.reject_plan(
            project_id=project_id,
            version=version,
            expected_content_hash=expected_content_hash,
            reason=reason,
        )
        return (
            f"SUCCESS: Plan v{graph.version} for project '{project_id}' REJECTED.\n"
            f"Reviewer: {event.reviewer_id}\n"
            f"Reason: {event.reason}\n"
            f"Audit event recorded. Candidate plan retained as historical record."
        )

    def request_changes(
        self,
        project_id: str,
        version: int,
        expected_content_hash: str,
        feedback: str,
    ) -> str:
        """Executes change request, transitions candidate to REJECTED, and records feedback."""
        graph, event = self.service.request_changes(
            project_id=project_id,
            version=version,
            expected_content_hash=expected_content_hash,
            feedback=feedback,
        )
        return (
            f"SUCCESS: Changes requested on Plan v{graph.version} for project '{project_id}'.\n"
            f"Reviewer: {event.reviewer_id}\n"
            f"Feedback: {event.reason}\n"
            f"Status: REJECTED (v{graph.version} preserved). An explicit planning request may be triggered to create v{graph.version + 1}."
        )
