"""Documentation Verifier validating documentation files against ground truth codebase."""

from dataclasses import dataclass, field
import os
from pathlib import Path
import re
from typing import Any, Sequence

from src.constitution.models import ConstitutionError
from src.constitution.validator import ConstitutionComplianceAuditor
from src.diagnostics.redaction import SecretRedactor

from src.documentation.extractor import GroundTruthExtractor, GroundTruthCodebaseSummary
from src.documentation.models import (
    DocFindingSeverity,
    DocFindingType,
    DocValidationFinding,
    DocumentationAuditReport,
    ExtractedCommandSnippet,
)
from src.documentation.parser import MarkdownDocParser, ParsedMarkdownDocument
from src.verification.engine import VerificationEngine


# Safe commands allowed for automated snippet execution
SAFE_EXECUTABLE_PREFIXES = (
    "pytest",
    "python -m pytest",
    "python -m unittest",
    "cargo test",
    "npm test",
    "go test",
    "ruff check",
    "mypy",
    "python -m py_compile",
)


class DocumentationVerifier:
    """Validates markdown documentation against actual ground-truth repository state."""

    def __init__(
        self,
        verification_engine: VerificationEngine | None = None,
        parser: MarkdownDocParser | None = None,
        extractor: GroundTruthExtractor | None = None,
        redactor: SecretRedactor | None = None,
    ):
        self.verification_engine = verification_engine
        self.parser = parser or MarkdownDocParser()
        self.extractor = extractor or GroundTruthExtractor()
        self.redactor = redactor or SecretRedactor()

    def verify_document(
        self,
        doc_path: str | Path,
        workspace_path: str | Path | None = None,
        summary: GroundTruthCodebaseSummary | None = None,
        project_id: str = "",
        graph_version: int = 1,
        task_id: str | None = None,
        execute_snippets: bool = False,
    ) -> DocumentationAuditReport:
        """Audits a single markdown document against ground truth."""
        target_path = Path(doc_path).resolve()
        base_dir = Path(workspace_path).resolve() if workspace_path else target_path.parent
        if not summary:
            summary = self.extractor.extract_summary(base_dir)

        findings: list[DocValidationFinding] = []
        tested_commands = 0

        try:
            rel_path = target_path.relative_to(base_dir).as_posix()
        except ValueError:
            rel_path = target_path.name

        try:
            content = target_path.read_text(encoding="utf-8", errors="ignore")
            parsed = self.parser.parse(rel_path, content)
            findings.extend(self._audit_single_document(parsed=parsed, base_dir=base_dir, summary=summary))
            if execute_snippets and self.verification_engine:
                for snippet in parsed.command_snippets:
                    if self._is_safe_test_command(snippet.command):
                        tested_commands += 1
                        finding = self._verify_command_snippet(snippet, base_dir)
                        if finding:
                            findings.append(finding)
        except Exception as e:
            findings.append(
                DocValidationFinding(
                    finding_type=DocFindingType.INVALID_STRUCTURE,
                    severity=DocFindingSeverity.ERROR,
                    file_path=rel_path,
                    message=f"Failed to read markdown file: {e}",
                )
            )

        errors_count = sum(1 for f in findings if f.severity == DocFindingSeverity.ERROR)
        warnings_count = sum(1 for f in findings if f.severity == DocFindingSeverity.WARNING)

        report = DocumentationAuditReport(
            project_id=project_id,
            graph_version=graph_version,
            task_id=task_id,
            is_valid=(errors_count == 0),
            errors_count=errors_count,
            warnings_count=warnings_count,
            findings=tuple(findings),
            tested_commands_count=tested_commands,
        )
        return DocumentationAuditReport(
            id=report.id,
            project_id=report.project_id,
            graph_version=report.graph_version,
            task_id=report.task_id,
            is_valid=report.is_valid,
            errors_count=report.errors_count,
            warnings_count=report.warnings_count,
            findings=report.findings,
            tested_commands_count=report.tested_commands_count,
            evidence_hash=report.compute_evidence_hash(),
            created_at=report.created_at,
            metadata=report.metadata,
        )

    def verify_workspace(
        self,
        workspace_path: str | Path,
        project_id: str = "",
        graph_version: int = 1,
        task_id: str | None = None,
        execute_snippets: bool = False,
    ) -> DocumentationAuditReport:
        """Audits all markdown documentation files in the workspace against ground truth."""
        base_dir = Path(workspace_path).resolve()
        findings: list[DocValidationFinding] = []
        tested_commands = 0

        # 1. Extract ground truth from codebase
        summary = self.extractor.extract_summary(base_dir)

        # 2. Find all markdown files in workspace
        md_files = self._find_markdown_files(base_dir)
        all_documented_env_vars: set[str] = set()
        parsed_docs: list[ParsedMarkdownDocument] = []

        for rel_path in md_files:
            abs_path = base_dir / rel_path
            try:
                content = abs_path.read_text(encoding="utf-8", errors="ignore")
            except Exception as e:
                findings.append(
                    DocValidationFinding(
                        finding_type=DocFindingType.INVALID_STRUCTURE,
                        severity=DocFindingSeverity.ERROR,
                        file_path=rel_path,
                        message=f"Failed to read markdown file: {e}",
                    )
                )
                continue

            parsed = self.parser.parse(rel_path, content)
            parsed_docs.append(parsed)
            all_documented_env_vars.update(parsed.env_vars_mentioned)

            # Audit individual doc
            doc_findings = self._audit_single_document(
                parsed=parsed,
                base_dir=base_dir,
                summary=summary,
            )
            findings.extend(doc_findings)

            # Execute command snippets if requested and available
            if execute_snippets and self.verification_engine:
                for snippet in parsed.command_snippets:
                    if self._is_safe_test_command(snippet.command):
                        tested_commands += 1
                        cmd_finding = self._verify_command_snippet(snippet, base_dir)
                        if cmd_finding:
                            findings.append(cmd_finding)

        # 3. Cross-document consistency: Environment Variables
        if summary.env_vars:
            missing_env = summary.env_vars - all_documented_env_vars
            for var in sorted(missing_env):
                findings.append(
                    DocValidationFinding(
                        finding_type=DocFindingType.ENV_VAR_MISMATCH,
                        severity=DocFindingSeverity.WARNING,
                        file_path="README.md",
                        message=f"Environment variable '{var}' is referenced in codebase but omitted from documentation.",
                        evidence=f"Declared env var: {var}",
                    )
                )

        # Calculate validity and error counts
        errors = [f for f in findings if f.severity == DocFindingSeverity.ERROR]
        warnings = [f for f in findings if f.severity == DocFindingSeverity.WARNING]
        is_valid = len(errors) == 0

        report = DocumentationAuditReport(
            project_id=project_id,
            graph_version=graph_version,
            task_id=task_id,
            is_valid=is_valid,
            errors_count=len(errors),
            warnings_count=len(warnings),
            findings=tuple(findings),
            tested_commands_count=tested_commands,
        )
        # Compute deterministic evidence hash
        report_with_hash = DocumentationAuditReport(
            id=report.id,
            project_id=report.project_id,
            graph_version=report.graph_version,
            task_id=report.task_id,
            is_valid=report.is_valid,
            errors_count=report.errors_count,
            warnings_count=report.warnings_count,
            findings=report.findings,
            tested_commands_count=report.tested_commands_count,
            evidence_hash=report.compute_evidence_hash(),
            created_at=report.created_at,
            metadata=report.metadata,
        )
        return report_with_hash

    def _find_markdown_files(self, base_dir: Path) -> list[str]:
        """Collects relative paths of all markdown files in workspace."""
        md_files = []
        for root, dirs, files in os.walk(base_dir):
            dirs[:] = [d for d in dirs if not d.startswith(".") and d not in {"node_modules", "venv", "__pycache__"}]
            rel_root = Path(root).relative_to(base_dir)
            for f in files:
                if f.lower().endswith(".md"):
                    rel_path = (rel_root / f).as_posix()
                    if rel_path.startswith("./"):
                        rel_path = rel_path[2:]
                    md_files.append(rel_path)
        return sorted(md_files)

    def _audit_single_document(
        self,
        parsed: ParsedMarkdownDocument,
        base_dir: Path,
        summary: GroundTruthCodebaseSummary,
    ) -> list[DocValidationFinding]:
        """Audits a single parsed markdown document against invariants."""
        findings: list[DocValidationFinding] = []

        # 1. Constitution Compliance Audit (Fail-closed)
        try:
            ConstitutionComplianceAuditor.audit_prompt_text(parsed.raw_content, fail_closed=True)
        except ConstitutionError as e:
            findings.append(

                DocValidationFinding(
                    finding_type=DocFindingType.CONSTITUTION_VIOLATION,
                    severity=DocFindingSeverity.ERROR,
                    file_path=parsed.file_path,
                    message=f"Constitution compliance violation in documentation: {e}",
                    evidence=str(e),
                )
            )

        # 2. Secret Redaction / Leakage Check
        redacted = self.redactor.redact(parsed.raw_content)
        if redacted != parsed.raw_content:
            findings.append(
                DocValidationFinding(
                    finding_type=DocFindingType.SECRET_LEAK,
                    severity=DocFindingSeverity.ERROR,
                    file_path=parsed.file_path,
                    message="Unredacted sensitive credentials or private tokens discovered in documentation file.",
                    evidence="Secret pattern matched and flagged for redaction.",
                )
            )

        # 3. Relative File Link Verification (Confinement & Existence)
        doc_dir = (base_dir / parsed.file_path).parent
        for link in parsed.file_links:
            if not link.is_relative_file:
                continue

            target_str = link.target
            # Resolve target path relative to document location
            try:
                # Check for direct repo-root relative or document relative
                candidate1 = (doc_dir / target_str).resolve()
                candidate2 = (base_dir / target_str.lstrip("/")).resolve()

                # Verify confinement within workspace
                is_confined = False
                try:
                    candidate1.relative_to(base_dir)
                    is_confined = True
                except ValueError:
                    pass

                if not is_confined:
                    try:
                        candidate2.relative_to(base_dir)
                        is_confined = True
                    except ValueError:
                        pass

                if not is_confined:
                    findings.append(
                        DocValidationFinding(
                            finding_type=DocFindingType.PATH_NOT_FOUND,
                            severity=DocFindingSeverity.ERROR,
                            file_path=parsed.file_path,
                            line_number=link.line_number,
                            message=f"Relative link target '{target_str}' escapes workspace boundary (directory traversal blocked).",
                            evidence=link.text,
                        )
                    )
                    continue

                # Verify existence on disk
                if not (candidate1.exists() or candidate2.exists()):
                    findings.append(
                        DocValidationFinding(
                            finding_type=DocFindingType.PATH_NOT_FOUND,
                            severity=DocFindingSeverity.ERROR,
                            file_path=parsed.file_path,
                            line_number=link.line_number,
                            message=f"Referenced file link '{target_str}' does not exist in the workspace.",
                            evidence=link.text,
                        )
                    )
            except Exception as e:
                findings.append(
                    DocValidationFinding(
                        finding_type=DocFindingType.PATH_NOT_FOUND,
                        severity=DocFindingSeverity.ERROR,
                        file_path=parsed.file_path,
                        line_number=link.line_number,
                        message=f"Invalid file link target '{target_str}': {e}",
                        evidence=link.text,
                    )
                )

        # 4. API Endpoint Mismatch Detection
        discovered_endpoints = {(ep.method.upper(), ep.path.rstrip("/")) for ep in summary.api_endpoints}
        if summary.api_endpoints:  # only check if codebase has API endpoints defined
            endpoint_rx = re.compile(r"""(?:`|###?\s+)?(GET|POST|PUT|DELETE|PATCH)\s+([/][a-zA-Z0-9_\-/{}]*)(?:`|\s|$)""", re.IGNORECASE)
            for line_idx, line in enumerate(parsed.raw_content.splitlines(), start=1):
                for m in endpoint_rx.finditer(line):
                    m_method = m.group(1).upper()
                    m_path = m.group(2).rstrip("/")
                    if (m_method, m_path) not in discovered_endpoints and not m_path.startswith("/..."):
                        findings.append(
                            DocValidationFinding(
                                finding_type=DocFindingType.API_ENDPOINT_MISMATCH,
                                severity=DocFindingSeverity.WARNING,
                                file_path=parsed.file_path,
                                line_number=line_idx,
                                message=f"Documented API endpoint '{m_method} {m_path}' does not match any route in codebase ground truth.",
                                evidence=line.strip(),
                            )
                        )

        return findings

    def _is_safe_test_command(self, command: str) -> bool:
        """Determines if a command snippet is a non-destructive test/check command."""
        cmd = command.strip().lower()
        return any(cmd.startswith(prefix) for prefix in SAFE_EXECUTABLE_PREFIXES)

    def _verify_command_snippet(
        self,
        snippet: ExtractedCommandSnippet,
        base_dir: Path,
    ) -> DocValidationFinding | None:
        """Executes a command snippet through VerificationEngine and returns finding on failure."""
        if not self.verification_engine:
            return None

        import asyncio
        from src.verification.models import VerificationSpec

        cmd_root = snippet.command.split()[0] if snippet.command.strip() else "pytest"
        spec = VerificationSpec(
            name=f"snippet-{snippet.line_number}",
            commands=(snippet.command,),
            allowed_commands=(cmd_root, "pytest", "python", "python -m pytest", "cargo", "npm", "go"),
            working_directory=str(base_dir),
        )

        try:
            try:
                loop = asyncio.get_event_loop()
                if loop.is_running():
                    import nest_asyncio
                    nest_asyncio.apply()
                    result = loop.run_until_complete(
                        self.verification_engine.execute_verification(
                            task_id="doc_snippet",
                            spec=spec,
                            workspace_boundary=str(base_dir),
                        )
                    )
                else:
                    result = loop.run_until_complete(
                        self.verification_engine.execute_verification(
                            task_id="doc_snippet",
                            spec=spec,
                            workspace_boundary=str(base_dir),
                        )
                    )
            except RuntimeError:
                result = asyncio.run(
                    self.verification_engine.execute_verification(
                        task_id="doc_snippet",
                        spec=spec,
                        workspace_boundary=str(base_dir),
                    )
                )

            if not result.passed:
                failure_msg = result.summary
                if result.command_results and result.command_results[0].stderr:
                    failure_msg += f": {result.command_results[0].stderr}"
                return DocValidationFinding(
                    finding_type=DocFindingType.EXECUTABLE_COMMAND_FAILED,
                    severity=DocFindingSeverity.ERROR,
                    file_path=snippet.source_file,
                    line_number=snippet.line_number,
                    message=f"Documented executable command failed sandbox verification: '{snippet.command}'",
                    evidence=SecretRedactor.redact(failure_msg),
                )
        except Exception as e:
            return DocValidationFinding(
                finding_type=DocFindingType.EXECUTABLE_COMMAND_FAILED,
                severity=DocFindingSeverity.ERROR,
                file_path=snippet.source_file,
                line_number=snippet.line_number,
                message=f"Documented executable command error during verification: '{snippet.command}' - {e}",
                evidence=SecretRedactor.redact(str(e)),
            )
        return None

