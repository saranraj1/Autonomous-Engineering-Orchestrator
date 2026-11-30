"""Structured Result Collection and Validation Engine (Stage 0.6.22).

Implements the result contract, task-binding checks, and artifact integrity
verification for incoming worker results.

TAXONOMY ENFORCEMENT:
Explicitly distinguishes four levels of assurance:
  1. WORKER_REPORTED_CLAIM: Untrusted self-reported claims from execution worker.
  2. STRUCTURALLY_VALIDATED: Verified schema compliance, task-binding, and SHA-256 digests.
  3. CRYPTOGRAPHICALLY_AUTHENTICATED: Signed by trusted signing authority (unprovisioned offline).
  4. INDEPENDENTLY_VERIFIED: Execution rerun and proven inside trusted verification runner.
"""

from __future__ import annotations

import enum
import hashlib
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from src.runtime.worker_interface import WorkerResultReport, WorkerStatus, utc_now_iso


class ResultValidationStatus(str, enum.Enum):
    """Validation outcome for a collected worker result."""
    VALID = "VALID"
    TASK_BINDING_MISMATCH = "TASK_BINDING_MISMATCH"
    ATTEMPT_MISMATCH = "ATTEMPT_MISMATCH"
    MISSING_REQUIRED_FIELDS = "MISSING_REQUIRED_FIELDS"
    HASH_INTEGRITY_MISMATCH = "HASH_INTEGRITY_MISMATCH"
    CORRUPT_MANIFEST = "CORRUPT_MANIFEST"
    VALIDATION_FAILED = "VALIDATION_FAILED"
    CONFLICTING_RESULT = "CONFLICTING_RESULT"
    STALE_ATTEMPT = "STALE_ATTEMPT"
    RESOURCE_QUOTA_EXCEEDED = "RESOURCE_QUOTA_EXCEEDED"


class VerificationStage(str, enum.Enum):
    """Explicit 6-stage verification and evidence taxonomy (Stage 0.6.25 — Workstream G)."""
    RESULT_RECEIVED = "RESULT_RECEIVED"
    STRUCTURALLY_VALIDATED = "STRUCTURALLY_VALIDATED"
    ARTIFACT_INTEGRITY_VERIFIED = "ARTIFACT_INTEGRITY_VERIFIED"
    GIT_OBJECTS_STRUCTURALLY_VALIDATED = "GIT_OBJECTS_STRUCTURALLY_VALIDATED"
    EXECUTION_VERIFIED = "EXECUTION_VERIFIED"
    ENGINEERING_ACCEPTED = "ENGINEERING_ACCEPTED"


VERIFICATION_STAGE_HIERARCHY: tuple[VerificationStage, ...] = (
    VerificationStage.RESULT_RECEIVED,
    VerificationStage.STRUCTURALLY_VALIDATED,
    VerificationStage.ARTIFACT_INTEGRITY_VERIFIED,
    VerificationStage.GIT_OBJECTS_STRUCTURALLY_VALIDATED,
    VerificationStage.EXECUTION_VERIFIED,
    VerificationStage.ENGINEERING_ACCEPTED,
)


class EvidenceLevel(str, enum.Enum):
    """Legacy 4-level evidence enum retained for backward compatibility with Stage 0.6.22 callers."""
    WORKER_REPORTED_CLAIM = "WORKER_REPORTED_CLAIM"
    STRUCTURALLY_VALIDATED = "STRUCTURALLY_VALIDATED"
    CRYPTOGRAPHICALLY_AUTHENTICATED = "CRYPTOGRAPHICALLY_AUTHENTICATED"
    INDEPENDENTLY_VERIFIED = "INDEPENDENTLY_VERIFIED"


@dataclass
class StructuredTaskResult:
    """Standardized result record stored by the control plane."""
    result_id: str
    task_id: str
    attempt_id: int
    candidate_id: str
    worker_status: str
    artifact_manifest: dict[str, str]   # filepath -> reported sha256
    artifacts: dict[str, str]           # filepath -> content
    execution_metadata: dict[str, Any]
    collection_timestamp: str
    validation_status: ResultValidationStatus
    evidence_level: EvidenceLevel
    validation_errors: list[str] = field(default_factory=list)
    verification_stage: VerificationStage = VerificationStage.RESULT_RECEIVED
    dispatch_id: str = ""
    result_digest: str = ""

    @property
    def is_valid(self) -> bool:
        """Returns True if structural and digest validation succeeded."""
        return self.validation_status == ResultValidationStatus.VALID


class ResultCollector:
    """Collects and validates worker execution reports against control-plane contracts."""

    def collect_and_validate(
        self,
        report: WorkerResultReport,
        expected_task_id: str,
        expected_attempt_id: int,
        candidate_id: Optional[str] = None,
    ) -> StructuredTaskResult:
        """Validates task binding, schema, and artifact SHA-256 digests."""
        now = utc_now_iso()
        res_id = f"res_{uuid.uuid4().hex[:12]}"
        cid = candidate_id or f"cand_{uuid.uuid4().hex[:8]}"
        errors: list[str] = []
        validation_status = ResultValidationStatus.VALID

        # 1. Validate Task Binding
        if report.task_id != expected_task_id:
            errors.append(
                f"Task ID binding mismatch: report has '{report.task_id}', expected '{expected_task_id}'"
            )
            validation_status = ResultValidationStatus.TASK_BINDING_MISMATCH

        # 2. Validate Attempt Binding
        if report.attempt_id != expected_attempt_id:
            errors.append(
                f"Attempt ID binding mismatch: report has {report.attempt_id}, expected {expected_attempt_id}"
            )
            if validation_status == ResultValidationStatus.VALID:
                validation_status = ResultValidationStatus.ATTEMPT_MISMATCH

        # 3. Validate Required Fields
        if not report.status:
            errors.append("Worker report missing status field")
            if validation_status == ResultValidationStatus.VALID:
                validation_status = ResultValidationStatus.MISSING_REQUIRED_FIELDS

        # 4. Validate Artifact Manifest & Digest Integrity
        if not isinstance(report.artifacts, dict) or not isinstance(report.artifact_hashes, dict):
            errors.append("Artifact manifest or hash table is structurally malformed")
            if validation_status == ResultValidationStatus.VALID:
                validation_status = ResultValidationStatus.CORRUPT_MANIFEST
        else:
            for path, content in report.artifacts.items():
                expected_hash = report.artifact_hashes.get(path)
                if not expected_hash:
                    errors.append(f"Artifact '{path}' missing in artifact_hashes manifest")
                    if validation_status == ResultValidationStatus.VALID:
                        validation_status = ResultValidationStatus.HASH_INTEGRITY_MISMATCH
                    continue

                # Compute actual SHA-256
                computed_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
                if computed_hash.lower() != expected_hash.lower():
                    errors.append(
                        f"SHA-256 digest mismatch for artifact '{path}': "
                        f"manifest claims '{expected_hash}', computed '{computed_hash}'"
                    )
                    if validation_status == ResultValidationStatus.VALID:
                        validation_status = ResultValidationStatus.HASH_INTEGRITY_MISMATCH

        # Determine evidence level & 6-stage verification hierarchy (Workstream G):
        # Note: Even when structurally valid and SHA-256 verified, this NEVER upgrades
        # to EXECUTION_VERIFIED, INDEPENDENTLY_VERIFIED, or ENGINEERING_ACCEPTED.
        if validation_status == ResultValidationStatus.VALID:
            evidence_level = EvidenceLevel.STRUCTURALLY_VALIDATED
            verification_stage = (
                VerificationStage.ARTIFACT_INTEGRITY_VERIFIED
                if report.artifacts or report.artifact_hashes
                else VerificationStage.STRUCTURALLY_VALIDATED
            )
        else:
            evidence_level = EvidenceLevel.WORKER_REPORTED_CLAIM
            verification_stage = VerificationStage.RESULT_RECEIVED

        exec_meta = {
            "exit_code": report.exit_code,
            "duration_seconds": report.duration_seconds,
            "stdout_summary": report.stdout_summary,
            "stderr_summary": report.stderr_summary,
            "reported_at": report.reported_at,
        }

        return StructuredTaskResult(
            result_id=res_id,
            task_id=report.task_id,
            attempt_id=report.attempt_id,
            candidate_id=cid,
            worker_status=report.status.value,
            artifact_manifest=dict(report.artifact_hashes),
            artifacts=dict(report.artifacts),
            execution_metadata=exec_meta,
            collection_timestamp=now,
            validation_status=validation_status,
            evidence_level=evidence_level,
            validation_errors=errors,
            verification_stage=verification_stage,
        )
