"""Qualification domain models, schemas, and evidence structures for Phase 8E."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
from typing import Any


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def compute_sha256(content: str | bytes) -> str:
    if isinstance(content, str):
        content = content.encode("utf-8")
    return hashlib.sha256(content).hexdigest()


class GateStatus(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    BLOCKED = "BLOCKED"


STRUCTURED_DIFFICULTY_RECORD_REQUIRED_FIELDS: tuple[str, ...] = (
    "task_id",
    "tier",
    "domain_family",
    "affected_files_count",
    "relevant_modules_count",
    "dependency_graph_characteristics",
    "cross_boundary_contracts",
    "state_concurrency_requirements",
    "expected_reasoning_horizon",
    "expected_non_local_failure_modes",
    "why_int5_alone_insufficient",
    "why_not_merely_more_tokens",
)


@dataclass(frozen=True)
class StructuredDifficultyRecord:
    task_id: str
    tier: str  # Tier 1, Tier 2, Tier 3
    domain_family: str
    affected_files_count: int
    relevant_modules_count: int
    dependency_graph_characteristics: str
    cross_boundary_contracts: str
    state_concurrency_requirements: str
    expected_reasoning_horizon: str
    expected_non_local_failure_modes: str
    why_int5_alone_insufficient: str
    why_not_merely_more_tokens: str

    @classmethod
    def validate_dict(cls, data: dict[str, Any]) -> tuple[bool, list[str]]:
        """Deterministic schema validation for the 12-field Structured Difficulty Record."""
        errors = []
        for req in STRUCTURED_DIFFICULTY_RECORD_REQUIRED_FIELDS:
            if req not in data:
                errors.append(f"Missing required 12-field schema field: '{req}'")
            elif data[req] is None or (isinstance(data[req], str) and not data[req].strip()):
                errors.append(f"Required 12-field schema field '{req}' cannot be null or empty")
        return (len(errors) == 0, errors)

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "tier": self.tier,
            "domain_family": self.domain_family,
            "affected_files_count": self.affected_files_count,
            "relevant_modules_count": self.relevant_modules_count,
            "dependency_graph_characteristics": self.dependency_graph_characteristics,
            "cross_boundary_contracts": self.cross_boundary_contracts,
            "state_concurrency_requirements": self.state_concurrency_requirements,
            "expected_reasoning_horizon": self.expected_reasoning_horizon,
            "expected_non_local_failure_modes": self.expected_non_local_failure_modes,
            "why_int5_alone_insufficient": self.why_int5_alone_insufficient,
            "why_not_merely_more_tokens": self.why_not_merely_more_tokens,
        }

    def validate(self) -> tuple[bool, list[str]]:
        valid_schema, errors = self.validate_dict(self.to_dict())
        if not valid_schema:
            return False, errors
        if self.tier not in ("Tier 1", "Tier 2", "Tier 3"):
            errors.append(f"Invalid tier: {self.tier}")
        if self.tier == "Tier 1" and not (3 <= self.affected_files_count <= 4):
            errors.append(f"Tier 1 requires 3-4 affected files, got {self.affected_files_count}")
        elif self.tier == "Tier 2" and not (4 <= self.affected_files_count <= 5):
            errors.append(f"Tier 2 requires 4-5 affected files, got {self.affected_files_count}")
        elif self.tier == "Tier 3" and not (5 <= self.affected_files_count <= 8):
            errors.append(f"Tier 3 requires 5-8 affected files, got {self.affected_files_count}")

        if self.affected_files_count < 2:
            errors.append(f"Affected files count must be >= 2, got {self.affected_files_count}")
        if self.relevant_modules_count < 2:
            errors.append(f"Relevant modules count must be >= 2, got {self.relevant_modules_count}")

        min_lengths = {
            "dependency_graph_characteristics": 20,
            "cross_boundary_contracts": 20,
            "state_concurrency_requirements": 20,
            "expected_reasoning_horizon": 20,
            "expected_non_local_failure_modes": 20,
            "why_int5_alone_insufficient": 30,
            "why_not_merely_more_tokens": 30,
        }
        for k, min_len in min_lengths.items():
            val = getattr(self, k, "")
            if len(val) < min_len:
                errors.append(f"Field '{k}' length {len(val)} < required minimum {min_len}")

        return (len(errors) == 0, errors)


@dataclass(frozen=True)
class GateResult:
    gate_id: str
    gate_name: str
    status: GateStatus
    evidence: dict[str, Any]
    error_message: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "gate_id": self.gate_id,
            "gate_name": self.gate_name,
            "status": self.status.value,
            "evidence": self.evidence,
            "error_message": self.error_message,
        }


@dataclass
class CandidateTaskPackage:
    task_id: str
    title: str
    tier: str
    domain_family: str
    description: str
    acceptance_criteria: tuple[str, ...]
    invariant_criteria: tuple[str, ...]
    initial_files: dict[str, str]  # relative_path -> content
    reference_solution: dict[str, str]  # relative_path -> content
    test_acceptance_code: str
    test_invariants_code: str
    difficulty_record: StructuredDifficultyRecord
    expected_files: tuple[str, ...]
    verification_command: str = "python -m pytest tests/test_acceptance.py tests/test_invariants.py"

    def to_manifest_dict(self) -> dict[str, Any]:
        initial_file_hashes = {k: compute_sha256(v) for k, v in self.initial_files.items()}
        ref_file_hashes = {k: compute_sha256(v) for k, v in self.reference_solution.items()}
        return {
            "task_id": self.task_id,
            "title": self.title,
            "tier": self.tier,
            "domain_family": self.domain_family,
            "description": self.description,
            "acceptance_criteria": list(self.acceptance_criteria),
            "invariant_criteria": list(self.invariant_criteria),
            "initial_file_hashes": initial_file_hashes,
            "reference_file_hashes": ref_file_hashes,
            "test_acceptance_hash": compute_sha256(self.test_acceptance_code),
            "test_invariants_hash": compute_sha256(self.test_invariants_code),
            "verification_command": self.verification_command,
            "expected_files": list(self.expected_files),
            "difficulty_record": self.difficulty_record.to_dict(),
        }


@dataclass
class QualificationRecord:
    task_id: str
    tier: str
    qualification_stage: str = "non-inferential"
    experimental_eligible: bool = False
    gates: dict[str, dict[str, Any]] = field(default_factory=dict)
    workspace_hash: str = ""
    test_hashes: dict[str, str] = field(default_factory=dict)
    manifest_hash: str = ""
    qualification_timestamp: str = field(default_factory=utc_now_iso)
    rejection_reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "tier": self.tier,
            "qualification_stage": self.qualification_stage,
            "experimental_eligible": self.experimental_eligible,
            "gates": self.gates,
            "workspace_hash": self.workspace_hash,
            "test_hashes": self.test_hashes,
            "manifest_hash": self.manifest_hash,
            "qualification_timestamp": self.qualification_timestamp,
            "rejection_reason": self.rejection_reason,
        }
