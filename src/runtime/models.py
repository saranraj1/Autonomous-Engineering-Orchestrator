"""Runtime models, configuration classes, and normalized exception hierarchy."""

from dataclasses import dataclass, field
from enum import Enum
from typing import Any
from src.runtime.events import AgentEvent


class RuntimeStatus(str, Enum):
    """Execution status of an agent runtime invocation."""

    INITIALIZING = "INITIALIZING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    TIMEOUT = "TIMEOUT"


@dataclass
class RuntimeConfig:
    """Configuration parameters for instantiating an Agent runtime session."""

    endpoint_type: str = "local"  # "local", "gemini", "vertex"
    model: str = "gemma4:31b-cloud"
    base_url: str | None = "http://127.0.0.1:11434/v1"
    api_key: str | None = None
    project: str | None = None
    location: str | None = None
    workspaces: list[str] = field(default_factory=list)
    timeout_seconds: float = 300.0
    allowed_commands: list[str] = field(
        default_factory=lambda: [
            "pytest",
            "python",
            "python -m pytest",
            "ruff",
            "black",
            "git status",
            "git diff",
            "git log",
            "git add",
            "git commit",
        ]
    )
    extra_options: dict[str, Any] = field(default_factory=dict)


@dataclass
class AgentExecutionResult:
    """Normalized outcome of an agent execution turn."""

    status: RuntimeStatus = RuntimeStatus.COMPLETED
    text_output: str = ""
    conversation_id: str = ""
    duration_seconds: float = 0.0
    events: list[AgentEvent] = field(default_factory=list)
    tool_calls_count: int = 0
    prompt_tokens: int = 0
    candidates_tokens: int = 0
    total_tokens: int = 0
    policy_violations: list[dict] = field(default_factory=list)
    error_message: str | None = None

    @property
    def is_success(self) -> bool:
        return self.status == RuntimeStatus.COMPLETED and self.error_message is None


# =============================================================================
# Normalized Exception Hierarchy
# =============================================================================

class AgentRuntimeError(Exception):
    """Base exception for all agent runtime errors."""

    def __init__(self, message: str, details: dict | None = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}


class RuntimeTimeoutError(AgentRuntimeError):
    """Raised when an agent execution exceeds its allocated wall-clock budget."""


class RuntimeCancelledError(AgentRuntimeError):
    """Raised when an in-flight agent execution is cancelled."""


class PolicyViolationError(AgentRuntimeError):
    """Raised or recorded when a fail-closed wire policy blocks a prohibited tool action."""


class AuthenticationError(AgentRuntimeError):
    """Raised when required endpoint credentials (e.g. GEMINI_API_KEY) are missing or invalid."""
