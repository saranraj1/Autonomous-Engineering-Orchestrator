"""Living Documentation Engine orchestrating inspection, verification, and persistence."""

from __future__ import annotations
from pathlib import Path
from typing import Callable, Any, TYPE_CHECKING

if TYPE_CHECKING:
    from src.persistence.repository import PersistenceRepository

from src.documentation.models import (
    DocumentationAuditReport,
    DocumentationClass,
    DocumentSpec,
    DocValidationFinding,
)
from src.documentation.verifier import DocumentationVerifier
from src.documentation.extractor import GroundTruthExtractor
from src.observability.events import OrchestrationEvent, OrchestrationEventType


from src.diagnostics.redaction import SecretRedactor


class LivingDocumentationEngine:
    """Orchestrates living documentation audits, ground-truth verification, and persistence."""

    def __init__(
        self,
        repository: PersistenceRepository,
        verifier: DocumentationVerifier | None = None,
        extractor: GroundTruthExtractor | None = None,
        event_listener: Callable[[OrchestrationEvent], None] | None = None,
    ):
        self.repository = repository
        self.verifier = verifier or DocumentationVerifier()
        self.extractor = extractor or GroundTruthExtractor()
        self.event_listener = event_listener

    def _emit(self, event_type: OrchestrationEventType, payload: dict[str, Any], task_id: str | None = None) -> None:
        """Helper to emit structured observability events with fail-safe isolation and redaction."""
        if self.event_listener:
            try:
                sanitized_payload = SecretRedactor.redact_structure(payload)
                event = OrchestrationEvent(
                    event_type=event_type,
                    task_id=task_id or "DOC_VERIFICATION",
                    payload=sanitized_payload,
                )
                self.event_listener(event)
            except Exception:
                pass

    def audit_and_persist(
        self,
        workspace_path: str | Path,
        project_id: str,
        graph_version: int = 1,
        task_id: str | None = None,
        execute_snippets: bool = False,
    ) -> DocumentationAuditReport:
        """Runs documentation verification against workspace ground truth and persists audit to SQLite."""
        self._emit(
            OrchestrationEventType.DOC_VERIFICATION_STARTED,
            {
                "project_id": project_id,
                "graph_version": graph_version,
                "task_id": task_id,
                "workspace_path": str(workspace_path),
            },
            task_id=task_id,
        )

        report = self.verifier.verify_workspace(
            workspace_path=workspace_path,
            project_id=project_id,
            graph_version=graph_version,
            task_id=task_id,
            execute_snippets=execute_snippets,
        )

        # Sanitize report findings before persistence
        sanitized_findings = [
            DocValidationFinding(
                finding_type=f.finding_type,
                severity=f.severity,
                file_path=f.file_path,
                message=SecretRedactor.redact(f.message),
                line_number=f.line_number,
                evidence=SecretRedactor.redact(f.evidence),
            )
            for f in report.findings
        ]
        sanitized_report = DocumentationAuditReport(
            id=report.id,
            project_id=report.project_id,
            graph_version=report.graph_version,
            task_id=report.task_id,
            is_valid=report.is_valid,
            errors_count=report.errors_count,
            warnings_count=report.warnings_count,
            findings=tuple(sanitized_findings),
            tested_commands_count=report.tested_commands_count,
            evidence_hash=report.evidence_hash,
            created_at=report.created_at,
            metadata=report.metadata,
        )

        # Persist audit record in SQLite
        persisted_report = self.repository.create_documentation_audit(sanitized_report)

        # Emit outcome events
        if not report.is_valid:
            self._emit(
                OrchestrationEventType.DOC_VERIFICATION_FAILED,
                {
                    "project_id": project_id,
                    "graph_version": graph_version,
                    "task_id": task_id,
                    "errors_count": report.errors_count,
                    "evidence_hash": report.evidence_hash,
                },
                task_id=task_id,
            )
        else:
            self._emit(
                OrchestrationEventType.DOC_VERIFICATION_PASSED,
                {
                    "project_id": project_id,
                    "graph_version": graph_version,
                    "task_id": task_id,
                    "warnings_count": report.warnings_count,
                    "evidence_hash": report.evidence_hash,
                },
                task_id=task_id,
            )

        if report.warnings_count > 0:
            self._emit(
                OrchestrationEventType.DOC_DRIFT_DETECTED,
                {
                    "project_id": project_id,
                    "graph_version": graph_version,
                    "warnings_count": report.warnings_count,
                    "drift_findings": [f.to_dict() for f in report.findings if f.severity.value == "WARNING"],
                },
                task_id=task_id,
            )

        return persisted_report

    def generate_scaffold(
        self,
        doc_class: DocumentationClass | str,
        workspace_path: str | Path,
        project_name: str,
        description: str,
        project_id: str | None = None,
    ) -> str:
        """Dispatches scaffolding for a specific documentation class."""
        norm_class = doc_class.value if isinstance(doc_class, DocumentationClass) else str(doc_class).upper()
        if norm_class == DocumentationClass.ARCHITECTURE.value:
            return self.generate_architecture_scaffold(workspace_path, project_name, description)
        elif norm_class == DocumentationClass.API_REFERENCE.value:
            return self.generate_api_reference_scaffold(workspace_path, project_name, description)
        elif norm_class in (DocumentationClass.CONFIGURATION.value, DocumentationClass.ENVIRONMENT_VARIABLES.value):
            return self.generate_configuration_scaffold(workspace_path, project_name, description)
        elif norm_class == DocumentationClass.CHANGELOG.value:
            return self.generate_changelog_scaffold(workspace_path, project_name, description, project_id=project_id)
        elif norm_class == DocumentationClass.ADR.value:
            return self.generate_adr_scaffold(workspace_path, project_name, description, project_id=project_id)
        elif norm_class in (DocumentationClass.DEPLOYMENT_GUIDE.value, "DEPLOYMENT"):
            return self.generate_deployment_scaffold(workspace_path, project_name, description)
        elif norm_class == DocumentationClass.SECURITY.value:
            return self.generate_security_scaffold(workspace_path, project_name, description)
        elif norm_class == DocumentationClass.CONTRIBUTING.value:
            return self.generate_contributing_scaffold(workspace_path, project_name, description)
        elif norm_class == DocumentationClass.TROUBLESHOOTING.value:
            return self.generate_troubleshooting_scaffold(workspace_path, project_name, description, project_id=project_id)
        else:
            return self.generate_readme_scaffold(workspace_path, project_name, description)

    def generate_readme_scaffold(
        self,
        workspace_path: str | Path,
        project_name: str,
        description: str,
    ) -> str:
        """Generates a ground-truth grounded README scaffold from inspected workspace assets."""
        summary = self.extractor.extract_summary(workspace_path)

        lines = [
            f"# {project_name}",
            "",
            description.strip(),
            "",
            "## Architecture Overview",
            "",
            "This project is governed by the Autonomous Engineering Orchestrator.",
            "",
        ]

        if summary.env_vars:
            lines.extend([
                "## Configuration & Environment Variables",
                "",
                "The application utilizes the following environment variables:",
                "",
            ])
            for var in sorted(summary.env_vars):
                lines.append(f"- `{var}`: Configuration property.")
            lines.append("")

        if summary.api_endpoints:
            lines.extend([
                "## API Endpoints",
                "",
                "Documented REST endpoints:",
                "",
            ])
            for ep in summary.api_endpoints:
                lines.append(f"- `{ep.method} {ep.path}`: Defined in [`{ep.source_file}`]({ep.source_file}).")
            lines.append("")

        if summary.dependencies:
            lines.extend([
                "## Declared Dependencies",
                "",
            ])
            for dep in summary.dependencies:
                lines.append(f"- `{dep}`")
            lines.append("")

        lines.extend([
            "## Verification & Testing",
            "",
            "```bash",
            "pytest tests/",
            "```",
            "",
        ])

        return "\n".join(lines)

    def generate_architecture_scaffold(
        self,
        workspace_path: str | Path,
        project_name: str,
        description: str,
    ) -> str:
        """Generates an architecture documentation scaffold derived strictly from workspace file structure."""
        summary = self.extractor.extract_summary(workspace_path)

        lines = [
            f"# {project_name} — Architecture",
            "",
            description.strip(),
            "",
            "## System Topology & Ground-Truth Structure",
            "",
            "The system is organized into the following discovered components:",
            "",
        ]

        # Group discovered paths by top-level directory
        top_level_groups: dict[str, list[str]] = {}
        for p in sorted(summary.file_paths):
            parts = p.split("/")
            top = parts[0] if len(parts) > 1 else "(root)"
            top_level_groups.setdefault(top, []).append(p)

        if top_level_groups:
            for top_dir, files in sorted(top_level_groups.items()):
                lines.append(f"### Component: `{top_dir}`")
                lines.append(f"Contains {len(files)} file(s):")
                for f in files[:8]:
                    lines.append(f"- [`{f}`]({f})")
                if len(files) > 8:
                    lines.append(f"- ... and {len(files) - 8} more file(s).")
                lines.append("")
        else:
            lines.append("No workspace component directories discovered.")
            lines.append("")

        if summary.dependencies:
            lines.extend([
                "## External Subsystems & Dependencies",
                "",
            ])
            for dep in summary.dependencies:
                lines.append(f"- `{dep}`")
            lines.append("")

        lines.extend([
            "## Invariant Guarantees",
            "",
            "- **Confinement**: All operations strictly bounded to canonical workspace.",
            "- **Deterministic Execution**: Verified through automated ground-truth testing.",
            "",
        ])

        return "\n".join(lines)

    def generate_api_reference_scaffold(
        self,
        workspace_path: str | Path,
        project_name: str,
        description: str,
    ) -> str:
        """Generates API Reference documentation derived strictly from discovered routes."""
        summary = self.extractor.extract_summary(workspace_path)

        lines = [
            f"# {project_name} — API Reference",
            "",
            description.strip(),
            "",
            "## Discovered Endpoints",
            "",
        ]

        if summary.api_endpoints:
            # Group by method / path
            for ep in summary.api_endpoints:
                lines.extend([
                    f"### `{ep.method} {ep.path}`",
                    "",
                    f"- **Source File**: [`{ep.source_file}`]({ep.source_file}) (Line {ep.line_number})",
                    "- **Protocol**: HTTP/REST",
                    "- **Status**: Discovered from codebase ground truth.",
                    "",
                ])
        else:
            lines.extend([
                "No REST/API endpoints discovered in workspace source files.",
                "",
            ])

        return "\n".join(lines)

    def generate_configuration_scaffold(
        self,
        workspace_path: str | Path,
        project_name: str,
        description: str,
    ) -> str:
        """Generates configuration and environment variable documentation derived strictly from codebase."""
        summary = self.extractor.extract_summary(workspace_path)

        lines = [
            f"# {project_name} — Configuration & Environment",
            "",
            description.strip(),
            "",
            "## Environment Variables",
            "",
            "The following environment variables are referenced in source code or template manifests:",
            "",
        ]

        if summary.env_vars:
            lines.extend([
                "| Variable | Status | Description |",
                "| :--- | :--- | :--- |",
            ])
            for var in sorted(summary.env_vars):
                lines.append(f"| `{var}` | Required / Configured | Referenced in codebase ground truth |")
            lines.append("")
        else:
            lines.extend([
                "No environment variables detected in workspace.",
                "",
            ])

        return "\n".join(lines)

    def generate_changelog_scaffold(
        self,
        workspace_path: str | Path,
        project_name: str,
        description: str,
        project_id: str | None = None,
    ) -> str:
        """Generates CHANGELOG.md derived strictly from repository task history and git records."""
        lines = [
            f"# {project_name} — Changelog",
            "",
            "All notable changes to this project are documented in this file based on ground-truth execution records.",
            "",
            "## Release History",
            "",
        ]

        tasks = self.repository.get_tasks(project_id) if project_id else []
        completed_tasks = [t for t in tasks if t.status.value == "COMPLETED"]

        if completed_tasks:
            lines.append("### Completed Engineering Tasks")
            lines.append("")
            for t in completed_tasks:
                lines.append(f"- **Task `{t.id}`**: {t.title}")
                if t.description:
                    lines.append(f"  - *Scope*: {t.description}")
                if t.metadata and t.metadata.get("evidence_hash"):
                    lines.append(f"  - *Verification Hash*: `{t.metadata['evidence_hash'][:16]}...`")
                lines.append("")
        else:
            lines.append("No completed tasks or release entries recorded in project history.")
            lines.append("")

        return "\n".join(lines)

    def generate_adr_scaffold(
        self,
        workspace_path: str | Path,
        project_name: str,
        description: str,
        project_id: str | None = None,
        adr_title: str | None = None,
    ) -> str:
        """Generates Architecture Decision Record (ADR) scaffold grounded in task graph decisions."""
        title = adr_title or f"ADR-001: Architecture & Technology Selection for {project_name}"
        lines = [
            f"# {title}",
            "",
            f"- **Status**: Accepted",
            f"- **Date**: Ground-Truth Generated",
            f"- **Context Scope**: {description.strip() or project_name}",
            "",
            "## Context",
            "",
            f"The project '{project_name}' requires persistent, deterministic engineering orchestration.",
            "",
            "## Decision",
            "",
            "1. **Execution Runtime**: Antigravity official SDK/CLI as primary coding harness.",
            "2. **Persistence Authority**: SQLite with deterministic schema migrations.",
            "3. **Verification**: Cryptographically hashed test sandbox execution before completion.",
            "4. **Budget & Economics**: Pre-execution budget reservations with token metering.",
            "",
            "## Ground-Truth Evidence",
            "",
        ]

        if project_id:
            routing_decisions = self.repository.get_routing_decisions_for_project(project_id)
            if routing_decisions:
                lines.append("### Model Routing Decisions")
                for r in routing_decisions[:5]:
                    cat_val = r.category.value if hasattr(r.category, "value") else str(r.category)
                    prov_val = r.selected_provider.value if hasattr(r.selected_provider, "value") else str(r.selected_provider)
                    lines.append(f"- Routed task category `{cat_val}` to `{prov_val}` (`{r.selected_model}`). Reason: {r.decision_reason}")
                lines.append("")
            else:
                lines.append("No automated model routing decisions recorded.")
                lines.append("")
        else:
            lines.append("No project decision history available.")
            lines.append("")

        lines.extend([
            "## Consequences",
            "",
            "- **Positive**: Deterministic execution, fail-closed safety, verifiable evidence.",
            "- **Negative**: Overhead of pre-flight verification and strict budget reservations.",
            "",
        ])

        ws = Path(workspace_path)
        refs = []
        for ref_file in ("IMPLEMENTATION_PLAN.md", "PRD.md", "TRD.md"):
            if (ws / ref_file).exists():
                refs.append(f"- [`{ref_file}`]({ref_file})")
        if refs:
            lines.append("## Source References")
            lines.append("")
            lines.extend(refs)
            lines.append("")

        return "\n".join(lines)

    def generate_deployment_scaffold(
        self,
        workspace_path: str | Path,
        project_name: str,
        description: str,
    ) -> str:
        """Generates DEPLOYMENT.md derived from discovered deployment manifests and configuration."""
        ws_path = Path(workspace_path)
        summary = self.extractor.extract_summary(workspace_path)

        lines = [
            f"# {project_name} — Deployment Guide",
            "",
            description.strip(),
            "",
            "## Discovered Deployment Infrastructure",
            "",
        ]

        manifests_found = []
        if (ws_path / "Dockerfile").exists():
            manifests_found.append("`Dockerfile` (Container image specification)")
        if (ws_path / "docker-compose.yml").exists() or (ws_path / "compose.yaml").exists():
            manifests_found.append("`docker-compose.yml` (Multi-container composition)")
        if (ws_path / "Procfile").exists():
            manifests_found.append("`Procfile` (Process model manifest)")
        if (ws_path / ".github" / "workflows").exists():
            manifests_found.append("`.github/workflows/` (GitHub Actions CI/CD workflows)")

        if manifests_found:
            lines.append("The following deployment configurations were discovered:")
            lines.append("")
            for m in manifests_found:
                lines.append(f"- {m}")
            lines.append("")
        else:
            lines.append("No container or deployment manifests (Dockerfile, docker-compose, CI/CD) discovered in workspace.")
            lines.append("")

        lines.extend([
            "## Runtime Environment Requirements",
            "",
        ])
        if summary.dependencies:
            lines.append("Declared runtime dependencies:")
            for dep in summary.dependencies[:10]:
                lines.append(f"- `{dep}`")
            lines.append("")
        else:
            lines.append("No package manifest dependencies detected.")
            lines.append("")

        return "\n".join(lines)

    def generate_security_scaffold(
        self,
        workspace_path: str | Path,
        project_name: str,
        description: str,
    ) -> str:
        """Generates SECURITY.md derived from implemented control plane security mechanisms."""
        lines = [
            f"# {project_name} — Security Policy & Controls",
            "",
            "## Implemented Security Mechanisms",
            "",
            "The following security controls are actively enforced by the orchestration architecture:",
            "",
            "| Security Control | Implementation Status | Ground-Truth Mechanism |",
            "| :--- | :--- | :--- |",
            "| **Workspace Boundary Confinement** | **IMPLEMENTED** | `WorkspaceConfinementPolicy` prevents path traversal and unconfined filesystem escape. |",
            "| **Secret & Credential Redaction** | **IMPLEMENTED** | `SecretRedactor` automatically sanitizes API keys and tokens before logging or persistence. |",
            "| **Sandbox Command Whitelisting** | **IMPLEMENTED** | `VerificationEngine` restricts verification execution to whitelisted commands (`pytest`, etc.). |",
            "| **Constitutional Precedence** | **IMPLEMENTED** | `ConstitutionComplianceAuditor` enforces engineering constitution rules over code instructions. |",
            "| **High-Risk Routing Lock** | **IMPLEMENTED** | `ModelRouter` prevents silent downgrade of high-risk security tasks. |",
            "| **Budget & Spend Ceilings** | **IMPLEMENTED** | `BudgetGuard` enforces mandatory pre-execution budget reservations. |",
            "",
            "## Security Incident Reporting",
            "",
            "Report any suspected security defects or path traversal vulnerabilities immediately to the maintainers.",
            "",
        ]
        return "\n".join(lines)

    def generate_contributing_scaffold(
        self,
        workspace_path: str | Path,
        project_name: str,
        description: str,
    ) -> str:
        """Generates CONTRIBUTING.md derived from testing framework and development setup."""
        lines = [
            f"# Contributing to {project_name}",
            "",
            "## Development Setup & Testing Workflow",
            "",
            "1. **Prerequisites**: Ensure Python 3.11+ is installed.",
            "2. **Install Dependencies**:",
            "   ```bash",
            "   pip install -r requirements.txt",
            "   ```",
            "3. **Run Test Suite**:",
            "   ```bash",
            "   pytest tests/",
            "   ```",
            "",
            "## Verification & Invariant Guidelines",
            "",
            "- All modifications must pass automated verification checks.",
            "- Zero unredacted credentials or hardcoded keys allowed.",
            "- Pull requests must satisfy statement coverage thresholds.",
            "",
        ]
        return "\n".join(lines)

    def generate_troubleshooting_scaffold(
        self,
        workspace_path: str | Path,
        project_name: str,
        description: str,
        project_id: str | None = None,
    ) -> str:
        """Generates TROUBLESHOOTING.md derived from failure classifications and recovery procedures."""
        lines = [
            f"# {project_name} — Troubleshooting Guide",
            "",
            "## Ground-Truth Failure Classifications & Recovery",
            "",
            "The system handles errors according to deterministic failure classifications:",
            "",
            "### 1. `VERIFICATION_FAILED`",
            "- **Cause**: Test suite or verification commands failed in sandbox execution.",
            "- **Remediation**: Check stdout/stderr in task failure logs, apply targeted repair turn.",
            "",
            "### 2. `TIMEOUT` / `INFRASTRUCTURE_FAILURE`",
            "- **Cause**: Provider latency exceeded `timeout_seconds` or network unreachable.",
            "- **Remediation**: Reconcile budget reservation status, retry with exponential backoff.",
            "",
            "### 3. `BUDGET_EXCEEDED`",
            "- **Cause**: Project spend limit or retry attempt ceiling exhausted.",
            "- **Remediation**: Operator must execute `aeo economics mutate-limit` to authorize additional budget.",
            "",
            "### 4. `DOC_DRIFT_DETECTED`",
            "- **Cause**: Discovered codebase routes or environment variables not documented in markdown.",
            "- **Remediation**: Run `aeo doc scaffold` or update markdown to align with implementation reality.",
            "",
        ]

        if project_id:
            failures = self.repository.get_failure_records_for_project(project_id)
            if failures:
                lines.append("## Recorded Project Failures")
                lines.append("")
                for f in failures[:5]:
                    f_class = f.failure_class.value if hasattr(f.failure_class, "value") else str(f.failure_class)
                    summary_text = getattr(f, "summary", "") or f.classification_reason or (f.diagnostic.error_message if hasattr(f, "diagnostic") else "") or "Execution failure"
                    lines.append(f"- **Task `{f.task_id}`** (`{f_class}`): {SecretRedactor.redact(summary_text)}")
                lines.append("")

        return "\n".join(lines)
