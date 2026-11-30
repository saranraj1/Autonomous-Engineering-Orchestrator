"""Evidence-based failure classifier enforcing deterministic precedence rules."""

from typing import Tuple
from src.diagnostics.models import FailureClass, DiagnosticDetail, DiagnosticConfidence


# Known security indicators in errors or stack traces
SECURITY_SIGNALS = (
    "security",
    "security violation",
    "policy violation",
    "confinement",
    "permission denied",
    "access denied",
    "sandbox",
    "escape",
    "forbidden command",
    "strictly prohibited",
    "unauthorized path",
    "path outside workspace",
)

# Known workspace corruption indicators
CORRUPTION_SIGNALS = (
    "fatal: not a git repository",
    "corrupt worktree",
    "checksum mismatch",
    "bad object",
    "workspace corrupted",
    "unreadable index",
)

# Known transient infrastructure indicators
INFRASTRUCTURE_SIGNALS = (
    "connection reset",
    "temporary failure",
    "service unavailable",
    "daemon unreachable",
    "socket timeout",
    "network is unreachable",
)

# Known repairable error types
REPAIRABLE_ERROR_TYPES = (
    "AssertionError",
    "SyntaxError",
    "IndentationError",
    "TypeError",
    "ValueError",
    "AttributeError",
    "NameError",
    "ImportError",
    "ModuleNotFoundError",
    "IndexError",
    "KeyError",
    "FileNotFoundError",
    "CompilerError",
    "CommandExitFailure",
    "VerificationFailure",
)


class EvidenceBasedFailureClassifier:
    """Classifies verification and execution failures according to strict precedence rules."""

    @classmethod
    def classify(cls, diagnostic: DiagnosticDetail, is_security_violation: bool = False) -> Tuple[FailureClass, str, tuple[str, ...]]:
        """Determines FailureClass, justification reason, and matched signals based on evidence."""
        combined_text = f"{diagnostic.error_type} {diagnostic.error_message} {diagnostic.stack_trace}".lower()
        
        # 1. SECURITY PRECEDENCE (Class C - Fail Closed)
        if is_security_violation:
            return (
                FailureClass.CLASS_C_SECURITY,
                "Explicit security policy violation or sandbox boundary breach detected.",
                ("explicit_security_flag",),
            )
        for sig in SECURITY_SIGNALS:
            if sig in combined_text:
                return (
                    FailureClass.CLASS_C_SECURITY,
                    f"Security signal '{sig}' matched in diagnostic output.",
                    (f"security_signal:{sig}",),
                )

        # 2. WORKSPACE INTEGRITY / CORRUPTION PRECEDENCE (Class B)
        for sig in CORRUPTION_SIGNALS:
            if sig in combined_text:
                return (
                    FailureClass.CLASS_B_CORRUPTED,
                    f"Workspace corruption signal '{sig}' matched in diagnostic output.",
                    (f"corruption_signal:{sig}",),
                )

        # 3. TRANSIENT INFRASTRUCTURE PRECEDENCE (Class D)
        for sig in INFRASTRUCTURE_SIGNALS:
            if sig in combined_text:
                return (
                    FailureClass.CLASS_D_INFRASTRUCTURE,
                    f"Transient infrastructure signal '{sig}' matched in diagnostic output.",
                    (f"infrastructure_signal:{sig}",),
                )
        if any(sig in ("exit_code:137", "exit_code:139", "exit_code:143") for sig in diagnostic.matched_signals):
            return (
                FailureClass.CLASS_D_INFRASTRUCTURE,
                "Process killed by OS signal (OOM/SIGKILL/SIGTERM).",
                ("signal_kill",),
            )

        # 4. REPAIRABLE DEFECT PRECEDENCE (Class A)
        if diagnostic.error_type in REPAIRABLE_ERROR_TYPES or diagnostic.confidence in (
            DiagnosticConfidence.HIGH,
            DiagnosticConfidence.MEDIUM,
        ):
            signals = ("repairable_error_type", f"type:{diagnostic.error_type}")
            if diagnostic.failed_test_name:
                signals = signals + (f"failed_test:{diagnostic.failed_test_name}",)
            return (
                FailureClass.CLASS_A_REPAIRABLE,
                f"Deterministic code or verification defect '{diagnostic.error_type}' identified in workspace.",
                signals,
            )

        # 5. UNKNOWN / INSUFFICIENT EVIDENCE (Fail Closed - Do Not Guess)
        return (
            FailureClass.UNKNOWN,
            "Insufficient evidence to safely classify failure as repairable defect.",
            ("unrecognized_failure_format",),
        )
