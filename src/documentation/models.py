"""Domain models and schemas for Living Documentation & Ground-Truth Verification Engine."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
from typing import Any
import uuid


def utc_now_iso() -> str:
    """Returns current UTC timestamp in ISO 8601 format."""
    return datetime.now(timezone.utc).isoformat()


class DocumentationClass(str, Enum):
    """Categorization of engineering documentation artifacts."""

    README = "README"
    ARCHITECTURE = "ARCHITECTURE"
    API_REFERENCE = "API_REFERENCE"
    CONFIGURATION = "CONFIGURATION"
    ENVIRONMENT_VARIABLES = "ENVIRONMENT_VARIABLES"
    DEVELOPMENT_GUIDE = "DEVELOPMENT_GUIDE"
    TESTING_GUIDE = "TESTING_GUIDE"
    DEPLOYMENT_GUIDE = "DEPLOYMENT_GUIDE"
    TROUBLESHOOTING = "TROUBLESHOOTING"
    SECURITY = "SECURITY"
    CONTRIBUTING = "CONTRIBUTING"
    CHANGELOG = "CHANGELOG"
    ADR = "ADR"


class DocFindingSeverity(str, Enum):
    """Severity classification of documentation verification findings."""

    ERROR = "ERROR"        # Hard ground-truth defect (broken path, failed command, secret leak)
    WARNING = "WARNING"    # Informational documentation smell or non-blocking drift


class DocFindingType(str, Enum):
    """Types of documentation verification findings."""

    PATH_NOT_FOUND = "path_not_found"
    API_ENDPOINT_MISMATCH = "api_endpoint_mismatch"
    ENV_VAR_MISMATCH = "env_var_mismatch"
    EXECUTABLE_COMMAND_FAILED = "executable_command_failed"
    SECRET_LEAK = "secret_leak"
    CONSTITUTION_VIOLATION = "constitution_violation"
    MISSING_MANDATORY_SECTION = "missing_mandatory_section"
    INVALID_STRUCTURE = "invalid_structure"


@dataclass(frozen=True)
class DocValidationFinding:
    """A discrete defect or advisory discovered during documentation verification."""

    finding_type: DocFindingType
    severity: DocFindingSeverity
    file_path: str
    message: str
    line_number: int | None = None
    evidence: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "finding_type": self.finding_type.value,
            "severity": self.severity.value,
            "file_path": self.file_path,
            "message": self.message,
            "line_number": self.line_number,
            "evidence": self.evidence,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "DocValidationFinding":
        return cls(
            finding_type=DocFindingType(data["finding_type"]),
            severity=DocFindingSeverity(data["severity"]),
            file_path=data["file_path"],
            message=data["message"],
            line_number=data.get("line_number"),
            evidence=data.get("evidence", ""),
        )


@dataclass(frozen=True)
class ExtractedCommandSnippet:
    """Command snippet parsed from markdown documentation."""

    command: str
    language: str
    source_file: str
    line_number: int
    is_executable: bool = True


@dataclass(frozen=True)
class DocumentSpec:
    """Specification of an expected documentation artifact."""

    doc_class: DocumentationClass
    file_path: str
    title: str
    required_sections: tuple[str, ...] = field(default_factory=tuple)
    is_mandatory: bool = True


@dataclass(frozen=True)
class DocumentationAuditReport:
    """Immutable report representing ground-truth documentation audit results."""

    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    project_id: str = ""
    graph_version: int = 1
    task_id: str | None = None
    is_valid: bool = True
    errors_count: int = 0
    warnings_count: int = 0
    findings: tuple[DocValidationFinding, ...] = field(default_factory=tuple)
    tested_commands_count: int = 0
    evidence_hash: str = ""
    created_at: str = field(default_factory=utc_now_iso)
    metadata: dict[str, Any] = field(default_factory=dict)

    def compute_evidence_hash(self) -> str:
        """Computes a deterministic cryptographic SHA-256 evidence hash over audit results."""
        payload = {
            "project_id": self.project_id,
            "graph_version": self.graph_version,
            "task_id": self.task_id,
            "is_valid": self.is_valid,
            "errors_count": self.errors_count,
            "warnings_count": self.warnings_count,
            "findings": [f.to_dict() for f in self.findings],
            "tested_commands_count": self.tested_commands_count,
        }
        serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


class ReleaseGateStatus(str, Enum):
    """Overall status outcome of release verification gate."""

    PASS = "PASS"
    FAIL = "FAIL"
    BLOCKED = "BLOCKED"


@dataclass(frozen=True)
class ReleaseGateCheck:
    """Individual verification check evaluated by the release gate."""

    name: str
    passed: bool
    status: ReleaseGateStatus
    message: str
    evidence: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "passed": self.passed,
            "status": self.status.value,
            "message": self.message,
            "evidence": self.evidence,
        }


@dataclass(frozen=True)
class ReleaseGateReport:
    """Immutable report aggregated by ReleaseVerificationGate before release authorization."""

    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    project_id: str = ""
    graph_version: int = 1
    status: ReleaseGateStatus = ReleaseGateStatus.BLOCKED
    checks: tuple[ReleaseGateCheck, ...] = field(default_factory=tuple)
    summary: str = ""
    evidence_hash: str = ""
    created_at: str = field(default_factory=utc_now_iso)
    metadata: dict[str, Any] = field(default_factory=dict)

    def compute_evidence_hash(self) -> str:
        """Computes a deterministic cryptographic SHA-256 hash across all release gate check outcomes."""
        payload = {
            "project_id": self.project_id,
            "graph_version": self.graph_version,
            "status": self.status.value,
            "summary": self.summary,
            "checks": [c.to_dict() for c in self.checks],
        }
        serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "project_id": self.project_id,
            "graph_version": self.graph_version,
            "status": self.status.value,
            "summary": self.summary,
            "checks": [c.to_dict() for c in self.checks],
            "evidence_hash": self.evidence_hash or self.compute_evidence_hash(),
            "created_at": self.created_at,
            "metadata": self.metadata,
        }
