"""Typed structured artifacts passed between agents in the choreography protocol."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import datetime
from typing import Any, Dict, List, Optional
import uuid

from src.agents.roles import AgentRole


def _now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


@dataclass(frozen=True)
class BaseAgentArtifact:
    """Base class for all typed inter-agent artifacts."""

    artifact_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    task_id: str = ""
    sender_role: AgentRole = AgentRole.ARCHITECT
    target_role: AgentRole = AgentRole.CODER
    created_at: str = field(default_factory=_now_iso)
    summary: str = ""

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["sender_role"] = self.sender_role.value if isinstance(self.sender_role, AgentRole) else str(self.sender_role)
        data["target_role"] = self.target_role.value if isinstance(self.target_role, AgentRole) else str(self.target_role)
        return data


@dataclass(frozen=True)
class ArchitectureSpecArtifact(BaseAgentArtifact):
    """Output of the Architect role: interface contracts, module boundaries, and security rules."""

    components: List[Dict[str, Any]] = field(default_factory=list)
    interface_contracts: List[Dict[str, Any]] = field(default_factory=list)
    security_constraints: List[str] = field(default_factory=list)
    file_targets: List[str] = field(default_factory=list)

    def __post_init__(self):
        if not self.components and not self.interface_contracts and not self.summary:
            raise ValueError("ArchitectureSpecArtifact must define components, interface contracts, or a summary.")


@dataclass(frozen=True)
class TestPlanArtifact(BaseAgentArtifact):
    """Output of the Verifier (planning phase): failing test suite definitions before implementation."""

    __test__ = False

    test_files: List[str] = field(default_factory=list)
    test_cases: List[Dict[str, str]] = field(default_factory=list)  # {"name": ..., "target": ..., "expected": ...}
    test_code_snippets: Dict[str, str] = field(default_factory=dict)  # filepath -> test code


@dataclass(frozen=True)
class CodeImplementationArtifact(BaseAgentArtifact):
    """Output of the Coder role: modified or created source files and diffs."""

    files_modified: List[str] = field(default_factory=list)
    files_created: List[str] = field(default_factory=list)
    code_diffs: Dict[str, str] = field(default_factory=dict)  # filepath -> full content or diff
    implementation_notes: str = ""


@dataclass(frozen=True)
class CritiqueIssue:
    """Detailed flaw or vulnerability detected by the Critic role."""

    severity: str  # HIGH, MEDIUM, LOW
    file_path: str
    line_number: Optional[int]
    description: str
    remediation_hint: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class CritiqueArtifact(BaseAgentArtifact):
    """Output of the Critic role: approval verdict, security score, and actionable issues."""

    is_approved: bool = False
    critique_iteration: int = 1
    issues: List[CritiqueIssue] = field(default_factory=list)
    security_score: float = 1.0  # In [0.0, 1.0]
    rejection_reason: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        data = super().to_dict()
        data["issues"] = [iss.to_dict() if hasattr(iss, "to_dict") else iss for iss in self.issues]
        return data


@dataclass(frozen=True)
class VerificationArtifact(BaseAgentArtifact):
    """Output of the Verifier (execution phase): test execution results and coverage proof."""

    tests_passed: int = 0
    tests_failed: int = 0
    test_failures: List[Dict[str, str]] = field(default_factory=list)
    duration_seconds: float = 0.0
    is_successful: bool = True
    stdout_summary: str = ""


@dataclass(frozen=True)
class DocumentationArtifact(BaseAgentArtifact):
    """Output of the Tech Writer role: updated docs and symbol reference mappings."""

    docs_updated: List[str] = field(default_factory=list)
    doc_changes: Dict[str, str] = field(default_factory=dict)
    symbols_documented: List[str] = field(default_factory=list)
