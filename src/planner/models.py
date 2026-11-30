"""Planning data models, request/response contracts, and planning exception types."""

from dataclasses import dataclass, field
from enum import Enum
from typing import Any
from src.tasks.graph import PlanningBudget


class PlanningErrorCode(str, Enum):
    """Standardized error codes for planning diagnostics and failures."""

    SCHEMA_VIOLATION = "SCHEMA_VIOLATION"
    JSON_SYNTAX_ERROR = "JSON_SYNTAX_ERROR"
    CYCLE_DETECTED = "CYCLE_DETECTED"
    SELF_DEPENDENCY = "SELF_DEPENDENCY"
    MISSING_TASK_REFERENCE = "MISSING_TASK_REFERENCE"
    DUPLICATE_TASK_ID = "DUPLICATE_TASK_ID"
    DUPLICATE_DEPENDENCY = "DUPLICATE_DEPENDENCY"
    INVALID_DEPENDENCY_TYPE = "INVALID_DEPENDENCY_TYPE"
    TASK_QUALITY_HARD_VIOLATION = "TASK_QUALITY_HARD_VIOLATION"
    TRANSITIVE_REDUNDANCY = "TRANSITIVE_REDUNDANCY"
    BUDGET_TASKS_EXCEEDED = "BUDGET_TASKS_EXCEEDED"
    BUDGET_DEPTH_EXCEEDED = "BUDGET_DEPTH_EXCEEDED"
    BUDGET_FANOUT_EXCEEDED = "BUDGET_FANOUT_EXCEEDED"
    PROVIDER_UNAVAILABLE = "PROVIDER_UNAVAILABLE"
    AUTHENTICATION_FAILURE = "AUTHENTICATION_FAILURE"
    SECURITY_VIOLATION = "SECURITY_VIOLATION"


@dataclass(frozen=True)
class QualityFinding:
    """Represents a discrete rule finding from decomposition quality analysis."""

    rule_id: str
    severity: str  # "HARD" or "WARNING"
    message: str
    task_ids: tuple[str, ...] = field(default_factory=tuple)
    instruction: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "severity": self.severity,
            "message": self.message,
            "task_ids": list(self.task_ids),
            "instruction": self.instruction,
        }


@dataclass(frozen=True)
class PlanningDiagnostic:
    """Structured, bounded diagnostic item provided as feedback to the planner."""

    code: PlanningErrorCode
    message: str
    task_ids: tuple[str, ...] = field(default_factory=tuple)
    instruction: str = ""

    def format_diagnostic(self) -> str:
        """Renders diagnostic into a standardized, bounded feedback text block."""
        parts = [
            "=== PLANNING_VALIDATION_ERROR ===",
            f"CODE: {self.code.value}",
            f"DETAILS: {self.message}",
        ]
        if self.task_ids:
            parts.append(f"AFFECTED_TASKS: {', '.join(self.task_ids)}")
        if self.instruction:
            parts.append(f"INSTRUCTION: {self.instruction}")
        parts.append("=================================")
        return "\n".join(parts)


@dataclass
class PlannerRequest:
    """Input contract provided to the planning subsystem."""

    project_id: str
    specification: str
    existing_repo_summary: str = ""
    budget: PlanningBudget = field(default_factory=PlanningBudget)
    metadata: dict[str, Any] = field(default_factory=dict)
    feedback_diagnostics: list[PlanningDiagnostic] = field(default_factory=list)


@dataclass
class PlannerResponse:
    """Output contract returned by a PlannerProvider."""

    raw_response: str
    provider_id: str
    model_name: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    duration_seconds: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)
    error_message: str | None = None


class PlanningError(Exception):
    """Base exception for all planning failures."""

    def __init__(self, message: str, error_code: PlanningErrorCode | None = None, is_retryable: bool = True):
        super().__init__(message)
        self.message = message
        self.error_code = error_code
        self.is_retryable = is_retryable


class PlanSchemaValidationError(PlanningError):
    """Raised when the planner output fails JSON or Pydantic schema validation."""

    def __init__(self, message: str, details: str = ""):
        super().__init__(message, error_code=PlanningErrorCode.SCHEMA_VIOLATION, is_retryable=True)
        self.details = details


class PlanningFatalError(PlanningError):
    """Non-retryable planning failure (e.g. auth failure, provider unreachable, security breach)."""

    def __init__(self, message: str, error_code: PlanningErrorCode = PlanningErrorCode.PROVIDER_UNAVAILABLE):
        super().__init__(message, error_code=error_code, is_retryable=False)


class PlanningFailedException(PlanningError):
    """Raised when maximum planning retry attempts are exhausted without producing a valid graph."""

    def __init__(self, message: str, attempts: int, last_diagnostics: list[PlanningDiagnostic]):
        super().__init__(message, is_retryable=False)
        self.attempts = attempts
        self.last_diagnostics = last_diagnostics
