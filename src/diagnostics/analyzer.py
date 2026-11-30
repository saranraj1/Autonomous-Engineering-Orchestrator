"""Diagnostic analyzer coordinating redaction, extraction, classification, and prompt synthesis."""

from typing import Sequence, Any
from src.tasks.models import Task
from src.tasks.graph import TaskGraph
from src.verification.models import VerificationResult, VerificationStatus
from src.diagnostics.models import (
    DiagnosticDetail,
    FailureRecord,
    FailureClass,
    RemediationStatus,
)
from src.diagnostics.extractors import CompositeDiagnosticExtractor
from src.diagnostics.classifier import EvidenceBasedFailureClassifier
from src.diagnostics.repair_prompt import RepairPromptSynthesizer
from src.diagnostics.redaction import SecretRedactor


class DiagnosticAnalyzer:
    """Orchestrator for deterministic failure diagnosis and repair prompt generation."""

    def __init__(self, extractor: CompositeDiagnosticExtractor | None = None):
        self.extractor = extractor or CompositeDiagnosticExtractor()

    def analyze_verification_failure(
        self,
        task: Task,
        project_id: str,
        graph_version: int,
        verification_result: VerificationResult,
        run_id: str | None = None,
        attempt_number: int = 1,
        is_security_violation: bool = False,
    ) -> FailureRecord:
        """Analyzes verification result, extracts diagnostic evidence, and constructs a FailureRecord."""
        meta = task.metadata or {}
        if meta.get("security_violation") or meta.get("confinement_breach"):
            is_security_violation = True

        # Find failed command output from verification result
        failed_cmd = ""
        combined_stdout = ""
        combined_stderr = ""
        exit_code = 1

        for cmd_res in verification_result.command_results:
            if cmd_res.status != VerificationStatus.PASS or cmd_res.exit_code != 0:
                failed_cmd = cmd_res.command
                combined_stdout = cmd_res.stdout
                combined_stderr = cmd_res.stderr
                exit_code = cmd_res.exit_code
                break

        if not failed_cmd:
            combined_stdout = verification_result.summary
            combined_stderr = ""

        # Deterministic extraction
        diagnostic = self.extractor.extract(
            command=failed_cmd,
            exit_code=exit_code,
            stdout=combined_stdout,
            stderr=combined_stderr,
        )

        # Evidence-based classification
        failure_class, reason, signals = EvidenceBasedFailureClassifier.classify(
            diagnostic=diagnostic,
            is_security_violation=is_security_violation,
        )

        return FailureRecord(
            project_id=project_id,
            graph_version=graph_version,
            task_id=task.id,
            run_id=run_id,
            verification_result_id=verification_result.id,
            failure_class=failure_class,
            diagnostic=diagnostic,
            remediation_status=RemediationStatus.DETECTED,
            attempt_number=attempt_number,
            classification_reason=reason,
            metadata={
                "matched_signals": list(signals),
                "evidence_hash": verification_result.evidence_hash,
            },
        )

    def generate_repair_prompt(
        self,
        task: Task,
        graph: TaskGraph | None,
        workspace_path: str,
        failure_record: FailureRecord,
        prior_failures: Sequence[FailureRecord] = (),
        constitution_spec: Any | None = None,
    ) -> str:
        """Generates a structured repair prompt for bounded retry execution."""
        return RepairPromptSynthesizer.synthesize(
            task=task,
            graph=graph,
            workspace_path=workspace_path,
            failure_record=failure_record,
            prior_failures=prior_failures,
            constitution_spec=constitution_spec,
        )
