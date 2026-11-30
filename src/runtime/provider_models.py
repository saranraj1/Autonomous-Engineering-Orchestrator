"""Provider execution request, result, and exception models."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Callable
import uuid
from src.economics.models import MetricOrigin
from src.runtime.events import AgentEvent


def utc_now_iso() -> str:
    """Returns current UTC timestamp in ISO 8601 format."""
    return datetime.now(timezone.utc).isoformat()


# -----------------------------------------------------------------------------
# Normalized Provider Error Hierarchy
# -----------------------------------------------------------------------------

class ProviderRuntimeError(Exception):
    """Base exception for all provider runtime adapter errors."""

    def __init__(self, message: str, provider: str = "", model: str = "", details: dict[str, Any] | None = None):
        super().__init__(message)
        self.message = message
        self.provider = provider
        self.model = model
        self.details = details or {}


class ProviderExecutionError(ProviderRuntimeError):
    """Raised when the model provider encounters an unrecoverable execution failure."""
    pass


class ProviderTimeoutError(ProviderRuntimeError):
    """Raised when an invocation to a model provider exceeds its wall-clock timeout budget."""
    pass


class ProviderUnavailableError(ProviderRuntimeError):
    """Raised when a requested model provider is offline, unreachable, or unhealthy."""
    pass


class ProviderAuthenticationError(ProviderRuntimeError):
    """Raised when credentials or API keys for a provider are invalid or rejected."""
    pass


class ProviderProtocolError(ProviderRuntimeError):
    """Raised when provider returns an unparseable response or violates wire protocol."""
    pass


class ProviderConfigurationError(ProviderRuntimeError):
    """Raised when provider configuration is missing, malformed, or invalid."""
    pass


class ProviderMismatchError(ProviderRuntimeError):
    """Raised when an adapter is invoked with a request targeting a different provider."""
    pass


# -----------------------------------------------------------------------------
# Request & Result Domain Models
# -----------------------------------------------------------------------------

@dataclass(frozen=True)
class ModelExecutionRequest:
    """Authoritative context required to execute a model invocation through a provider adapter."""

    project_id: str
    graph_version: int
    run_id: str
    selected_provider: str
    selected_model: str
    category: str
    prompt_text: str = ""
    risk_level: str = "LOW"
    temperature: float = 0.2
    task_id: str | None = None
    workspace_path: str | None = None
    timeout_seconds: float = 300.0
    max_output_tokens: int = 4096
    routing_decision_id: str | None = None
    routing_policy_version: str = "v1.0.0"
    reservation_id: str | None = None
    event_callback: Callable[[AgentEvent], None] | None = None
    metadata: dict[str, Any] = field(default_factory=dict)



@dataclass(frozen=True)
class ModelExecutionResult:
    """Standardized outcome of a model provider invocation preserving telemetry and evidence."""

    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    provider: str = ""
    model: str = ""
    category: str = ""
    text_output: str = ""
    stdout: str = ""
    stderr: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    token_usage_origin: MetricOrigin = MetricOrigin.ESTIMATED
    latency_ms: float = 0.0
    is_success: bool = True
    error_type: str | None = None
    error_message: str | None = None
    raw_response_metadata: dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "provider": self.provider,
            "model": self.model,
            "category": self.category,
            "text_output": self.text_output,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "token_usage_origin": self.token_usage_origin.value,
            "latency_ms": self.latency_ms,
            "is_success": self.is_success,
            "error_type": self.error_type,
            "error_message": self.error_message,
            "raw_response_metadata": self.raw_response_metadata,
            "created_at": self.created_at,
        }
