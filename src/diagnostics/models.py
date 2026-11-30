"""Diagnostic models, failure classifications, remediation lifecycles, and extraction schemas."""

from dataclasses import dataclass, field
from enum import Enum
from typing import Any
import uuid
from src.tasks.models import utc_now_iso


# Non-bypassable hard constant for INT-5 bounded closed-loop diagnostic recovery
INT5_K_MAX: int = 1


class FailureClass(str, Enum):
    """Classification of execution/verification failures for deterministic retry and recovery."""

    CLASS_A_REPAIRABLE = "CLASS_A_REPAIRABLE"
    # Verification tests failed or logic/syntax error; workspace is intact and safe.
    # Action: Preserve workspace, synthesize diagnostic repair prompt, and retry.

    CLASS_B_CORRUPTED = "CLASS_B_CORRUPTED"
    # Untrusted/corrupted workspace state or broken git worktree.
    # Action: Roll back to pre-task baseline checkpoint, reset worktree, and retry.

    CLASS_C_SECURITY = "CLASS_C_SECURITY"
    # Sandbox breach, directory escape, secret access, or forbidden command.
    # Action: Immediate PAUSE / STOP. No blind retry. Operator intervention required.

    CLASS_D_INFRASTRUCTURE = "CLASS_D_INFRASTRUCTURE"
    # Transient runtime outage, temporary network error, or rate limit.
    # Action: Retry only if explicitly transient, else PAUSE without corrupting task state.

    UNKNOWN = "UNKNOWN"
    # Insufficient evidence or unrecognized failure format.
    # Action: Fail-closed; pause/escalate without guessing.


class RemediationStatus(str, Enum):
    """Lifecycle status of a failure and its repair attempts."""

    DETECTED = "DETECTED"              # Failure detected and classified
    PENDING_RETRY = "PENDING_RETRY"    # Diagnostic-informed repair prompt generated, awaiting retry
    REPAIRED = "REPAIRED"              # Subsequent verification attempt passed cleanly
    UNRESOLVED = "UNRESOLVED"          # Retries exhausted without verification passing
    ESCALATED = "ESCALATED"            # Security or unrecoverable error escalated to human operator


class DiagnosticConfidence(str, Enum):
    """Confidence level of deterministic diagnostic extraction."""

    HIGH = "HIGH"                                  # Exact test assertion, stack trace, and file extracted
    MEDIUM = "MEDIUM"                              # Traceback or error message extracted without test name
    LOW = "LOW"                                    # Error message extracted from stderr
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"# Generic exit-code only or unparseable output


LEGAL_REMEDIATION_TRANSITIONS: dict[RemediationStatus, set[RemediationStatus]] = {
    RemediationStatus.DETECTED: {RemediationStatus.PENDING_RETRY, RemediationStatus.ESCALATED, RemediationStatus.UNRESOLVED},
    RemediationStatus.PENDING_RETRY: {RemediationStatus.REPAIRED, RemediationStatus.UNRESOLVED, RemediationStatus.ESCALATED},
    RemediationStatus.REPAIRED: set(),      # Terminal state
    RemediationStatus.UNRESOLVED: set(),    # Terminal state
    RemediationStatus.ESCALATED: set(),     # Terminal state
}


@dataclass(frozen=True)
class DiagnosticDetail:
    """Structured, deterministic extraction of error symptoms from verification/runtime output."""

    error_type: str = "UnknownError"             # e.g., AssertionError, SyntaxError, FileNotFoundError, ExitCodeFailure
    error_message: str = ""                      # e.g., "assert 1 == 0", "No such file or directory"
    suspect_files: tuple[str, ...] = ()          # Normalized workspace file paths referenced in error
    stack_trace: str = ""                        # Bounded, redacted stack trace snippet
    failed_test_name: str | None = None          # e.g., "test_calculate_total"
    command: str = ""                            # Command that failed execution
    confidence: DiagnosticConfidence = DiagnosticConfidence.INSUFFICIENT_EVIDENCE
    matched_signals: tuple[str, ...] = ()        # List of deterministic patterns matched

    def to_dict(self) -> dict[str, Any]:
        return {
            "error_type": self.error_type,
            "error_message": self.error_message,
            "suspect_files": list(self.suspect_files),
            "stack_trace": self.stack_trace,
            "failed_test_name": self.failed_test_name,
            "command": self.command,
            "confidence": self.confidence.value,
            "matched_signals": list(self.matched_signals),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "DiagnosticDetail":
        return cls(
            error_type=data.get("error_type", "UnknownError"),
            error_message=data.get("error_message", ""),
            suspect_files=tuple(data.get("suspect_files", [])),
            stack_trace=data.get("stack_trace", ""),
            failed_test_name=data.get("failed_test_name"),
            command=data.get("command", ""),
            confidence=DiagnosticConfidence(data.get("confidence", DiagnosticConfidence.INSUFFICIENT_EVIDENCE.value)),
            matched_signals=tuple(data.get("matched_signals", [])),
        )


@dataclass(frozen=True)
class FailureRecord:
    """Authoritative persistent record of a task verification or runtime failure."""

    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    project_id: str = ""
    graph_version: int = 1
    task_id: str = ""
    run_id: str | None = None
    verification_result_id: str | None = None
    failure_class: FailureClass = FailureClass.UNKNOWN
    diagnostic: DiagnosticDetail = field(default_factory=DiagnosticDetail)
    remediation_status: RemediationStatus = RemediationStatus.DETECTED
    attempt_number: int = 1
    classification_reason: str = ""
    created_at: str = field(default_factory=utc_now_iso)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "project_id": self.project_id,
            "graph_version": self.graph_version,
            "task_id": self.task_id,
            "run_id": self.run_id,
            "verification_result_id": self.verification_result_id,
            "failure_class": self.failure_class.value,
            "diagnostic": self.diagnostic.to_dict(),
            "remediation_status": self.remediation_status.value,
            "attempt_number": self.attempt_number,
            "classification_reason": self.classification_reason,
            "created_at": self.created_at,
            "metadata": self.metadata,
        }
