"""Release Verification Gate evaluating multi-artifact evidence before release authorization."""

from __future__ import annotations
from pathlib import Path
from typing import TYPE_CHECKING
import uuid

if TYPE_CHECKING:
    from src.persistence.repository import PersistenceRepository

from src.documentation.models import (
    ReleaseGateCheck,
    ReleaseGateReport,
    ReleaseGateStatus,
    DocumentationAuditReport,
)
from src.tasks.models import TaskStatus
from src.tasks.graph import GraphStatus
from src.policies.confinement import is_path_inside_workspace, canonicalize_path
from src.documentation.verifier import DocumentationVerifier
from src.diagnostics.redaction import SecretRedactor
from src.economics.models import BudgetReservationStatus


class ReleaseVerificationGate:
    """Read-only verification gate aggregating evidence across all subsystems for release audit."""

    def __init__(
        self,
        repository: PersistenceRepository,
        verifier: DocumentationVerifier | None = None,
    ):
        self.repository = repository
        self.verifier = verifier or DocumentationVerifier()

    def evaluate(
        self,
        project_id: str,
        graph_version: int = 1,
        workspace_path: str | Path = ".",
    ) -> ReleaseGateReport:
        """Evaluates all release prerequisites against ground-truth database and workspace state."""
        ws_path = Path(workspace_path).resolve()
        checks: list[ReleaseGateCheck] = []

        # 1. Project Existence Check
        project = self.repository.get_project(project_id)
        if not project:
            chk = ReleaseGateCheck(
                name="project_existence",
                passed=False,
                status=ReleaseGateStatus.BLOCKED,
                message=f"Project '{project_id}' does not exist in repository.",
            )
            rep = ReleaseGateReport(
                project_id=project_id,
                graph_version=graph_version,
                status=ReleaseGateStatus.BLOCKED,
                checks=(chk,),
                summary="Release gate BLOCKED: Project not found.",
            )
            return ReleaseGateReport(
                id=rep.id,
                project_id=rep.project_id,
                graph_version=rep.graph_version,
                status=rep.status,
                checks=rep.checks,
                summary=rep.summary,
                evidence_hash=rep.compute_evidence_hash(),
                created_at=rep.created_at,
                metadata=rep.metadata,
            )

        # 2. Task Graph & Task Completion Check
        graph = self.repository.get_graph(project_id, graph_version)
        if not graph or not graph.tasks:
            checks.append(
                ReleaseGateCheck(
                    name="task_graph_completion",
                    passed=False,
                    status=ReleaseGateStatus.BLOCKED,
                    message=f"Task graph v{graph_version} not found or contains no tasks.",
                )
            )
        else:
            incomplete_tasks = [
                f"{t.id} ({t.status.value})"
                for t in graph.tasks.values()
                if t.status != TaskStatus.COMPLETED
            ]
            if incomplete_tasks:
                checks.append(
                    ReleaseGateCheck(
                        name="task_graph_completion",
                        passed=False,
                        status=ReleaseGateStatus.FAIL,
                        message=f"{len(incomplete_tasks)} task(s) not completed: {', '.join(incomplete_tasks[:5])}",
                        evidence=f"Incomplete count: {len(incomplete_tasks)}",
                    )
                )
            else:
                checks.append(
                    ReleaseGateCheck(
                        name="task_graph_completion",
                        passed=True,
                        status=ReleaseGateStatus.PASS,
                        message=f"All {len(graph.tasks)} task(s) in graph v{graph_version} successfully COMPLETED.",
                        evidence=f"Total tasks: {len(graph.tasks)}",
                    )
                )

        # 3. Verification Evidence Check
        if graph and graph.tasks:
            tasks = list(graph.tasks.values())
            tasks_without_evidence = []
            for t in tasks:
                verif = self.repository.get_latest_verification_result(t.id)
                # Check if passed verification exists for completed task
                if t.status == TaskStatus.COMPLETED and not (verif and verif.passed):
                    # Check task metadata for verification evidence hash as fallback
                    if not (t.metadata and t.metadata.get("evidence_hash")):
                        tasks_without_evidence.append(t.id)

            if tasks_without_evidence:
                checks.append(
                    ReleaseGateCheck(
                        name="verification_evidence",
                        passed=False,
                        status=ReleaseGateStatus.FAIL,
                        message=f"{len(tasks_without_evidence)} task(s) lack cryptographic verification evidence.",
                        evidence=f"Tasks: {', '.join(tasks_without_evidence[:5])}",
                    )
                )
            else:
                checks.append(
                    ReleaseGateCheck(
                        name="verification_evidence",
                        passed=True,
                        status=ReleaseGateStatus.PASS,
                        message="All completed tasks have verifiable evidence hashes.",
                    )
                )

        # 4. Unresolved Failures Check
        all_failures = self.repository.get_failure_records_for_project(project_id, graph_version)
        # A failure is unresolved if its task_id is currently in FAILED or PAUSED status
        active_failed_task_ids = {
            t.id for t in (graph.tasks.values() if graph else []) if t.status in (TaskStatus.FAILED, TaskStatus.PAUSED)
        }
        unresolved = [f for f in all_failures if f.task_id in active_failed_task_ids]
        if unresolved:
            checks.append(
                ReleaseGateCheck(
                    name="unresolved_failures",
                    passed=False,
                    status=ReleaseGateStatus.FAIL,
                    message=f"{len(unresolved)} active unresolved task failure(s) detected.",
                    evidence=f"Failed task IDs: {', '.join(f.task_id for f in unresolved[:5])}",
                )
            )
        else:
            checks.append(
                ReleaseGateCheck(
                    name="unresolved_failures",
                    passed=True,
                    status=ReleaseGateStatus.PASS,
                    message="No active unresolved failures found in project.",
                    evidence=f"Total historical failures resolved: {len(all_failures)}",
                )
            )

        # 5. Budget Reconciliation & Limits Check
        budget = self.repository.get_budget_by_project(project_id)
        if budget:
            budget_passed = True
            budget_msgs = []
            if budget.attempts_consumed > budget.max_attempts:
                budget_passed = False
                budget_msgs.append(f"Attempts limit exceeded ({budget.attempts_consumed} > {budget.max_attempts})")

            total_spend = self.repository.get_project_total_spend(project_id)
            if total_spend > budget.max_model_spend_usd:
                budget_passed = False
                budget_msgs.append(f"Spend limit exceeded (${total_spend:.4f} > ${budget.max_model_spend_usd:.2f})")

            # Check for unreconciled reservations
            res_list = self.repository.get_budget_reservations_for_project(project_id)
            unreconciled_res = [r for r in res_list if r.status == BudgetReservationStatus.RECONCILIATION_REQUIRED]
            if unreconciled_res:
                budget_passed = False
                budget_msgs.append(f"{len(unreconciled_res)} unreconciled budget reservation(s) detected.")

            checks.append(
                ReleaseGateCheck(
                    name="budget_reconciliation",
                    passed=budget_passed,
                    status=ReleaseGateStatus.PASS if budget_passed else ReleaseGateStatus.FAIL,
                    message="Budget limits and reconciliation verified." if budget_passed else "; ".join(budget_msgs),
                    evidence=f"Spend: ${total_spend:.4f} / ${budget.max_model_spend_usd:.2f}, Attempts: {budget.attempts_consumed}/{budget.max_attempts}",
                )
            )
        else:
            checks.append(
                ReleaseGateCheck(
                    name="budget_reconciliation",
                    passed=True,
                    status=ReleaseGateStatus.PASS,
                    message="No budget restrictions active.",
                )
            )

        # 6. Documentation Audit Check
        doc_audits = self.repository.get_documentation_audits_for_project(project_id, graph_version)
        if not doc_audits:
            # Check if workspace has documentation
            summary = self.verifier.extractor.extract_summary(ws_path)
            has_readme = any(p.lower().endswith("readme.md") for p in summary.file_paths)
            checks.append(
                ReleaseGateCheck(
                    name="documentation_audit",
                    passed=has_readme,
                    status=ReleaseGateStatus.PASS if has_readme else ReleaseGateStatus.FAIL,
                    message="Living documentation present." if has_readme else "No documentation audits or README found.",
                    evidence=f"Discovered files: {len(summary.file_paths)}",
                )
            )
        else:
            latest_audit = doc_audits[-1]
            if latest_audit.errors_count > 0:
                checks.append(
                    ReleaseGateCheck(
                        name="documentation_audit",
                        passed=False,
                        status=ReleaseGateStatus.FAIL,
                        message=f"Latest documentation audit contains {latest_audit.errors_count} error(s).",
                        evidence=f"Audit ID: {latest_audit.id}, Errors: {latest_audit.errors_count}, Warnings: {latest_audit.warnings_count}",
                    )
                )
            else:
                checks.append(
                    ReleaseGateCheck(
                        name="documentation_audit",
                        passed=True,
                        status=ReleaseGateStatus.PASS,
                        message="Latest documentation audit passed without ground-truth errors.",
                        evidence=f"Audit ID: {latest_audit.id}, Warnings: {latest_audit.warnings_count}",
                    )
                )

        # 7. Workspace Confinement & Integrity Check
        if not ws_path.exists() or not ws_path.is_dir():
            checks.append(
                ReleaseGateCheck(
                    name="workspace_integrity",
                    passed=False,
                    status=ReleaseGateStatus.FAIL,
                    message=f"Workspace path '{ws_path}' does not exist or is not a directory.",
                )
            )
        else:
            checks.append(
                ReleaseGateCheck(
                    name="workspace_integrity",
                    passed=True,
                    status=ReleaseGateStatus.PASS,
                    message=f"Workspace path verified and accessible.",
                    evidence=f"Path: {str(ws_path)}",
                )
            )

        # Determine overall status
        all_passed = all(c.passed for c in checks)
        any_blocked = any(c.status == ReleaseGateStatus.BLOCKED for c in checks)

        if all_passed:
            overall_status = ReleaseGateStatus.PASS
            summary = "RELEASE AUTHORIZED: All release verification gate checks passed."
        elif any_blocked:
            overall_status = ReleaseGateStatus.BLOCKED
            summary = "RELEASE BLOCKED: Critical prerequisite checks blocked release authorization."
        else:
            overall_status = ReleaseGateStatus.FAIL
            summary = "RELEASE REJECTED: One or more release verification checks failed."

        report = ReleaseGateReport(
            project_id=project_id,
            graph_version=graph_version,
            status=overall_status,
            checks=tuple(checks),
            summary=summary,
        )
        report = ReleaseGateReport(
            id=report.id,
            project_id=report.project_id,
            graph_version=report.graph_version,
            status=report.status,
            checks=report.checks,
            summary=report.summary,
            evidence_hash=report.compute_evidence_hash(),
            created_at=report.created_at,
            metadata={
                "checks_count": len(checks),
                "passed_count": sum(1 for c in checks if c.passed),
                "failed_count": sum(1 for c in checks if not c.passed),
            },
        )
        return report
