"""Independent verification and evidence capture package."""

from src.verification.models import (
    VerificationSpec,
    VerificationResult,
    VerificationCommandResult,
    VerificationStatus,
    compute_evidence_hash,
)
from src.verification.engine import (
    VerificationEngine,
    sanitize_environment,
    kill_process_tree,
)

__all__ = [
    "VerificationSpec",
    "VerificationResult",
    "VerificationCommandResult",
    "VerificationStatus",
    "compute_evidence_hash",
    "VerificationEngine",
    "sanitize_environment",
    "kill_process_tree",
]
