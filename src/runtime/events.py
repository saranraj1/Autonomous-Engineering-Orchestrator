"""Normalized observable execution events emitted by the agent runtime."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import uuid


def utc_now_iso() -> str:
    """Returns current UTC timestamp in ISO 8601 format."""
    return datetime.now(timezone.utc).isoformat()


class EventType(str, Enum):
    """Enumeration of all observable agent runtime events."""

    AGENT_STARTED = "AGENT_STARTED"
    AGENT_MESSAGE = "AGENT_MESSAGE"
    TOOL_CALL_STARTED = "TOOL_CALL_STARTED"
    TOOL_CALL_COMPLETED = "TOOL_CALL_COMPLETED"
    POLICY_DECISION = "POLICY_DECISION"
    USAGE_UPDATED = "USAGE_UPDATED"
    AGENT_COMPLETED = "AGENT_COMPLETED"
    AGENT_FAILED = "AGENT_FAILED"
    AGENT_CANCELLED = "AGENT_CANCELLED"


@dataclass
class AgentEvent:
    """Base event emitted during agent runtime execution."""

    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    event_type: EventType = EventType.AGENT_STARTED
    timestamp: str = field(default_factory=utc_now_iso)
    details: dict = field(default_factory=dict)


@dataclass
class AgentStarted(AgentEvent):
    """Emitted when an agent session begins execution."""

    conversation_id: str = ""
    workspace_path: str = ""

    def __post_init__(self):
        self.event_type = EventType.AGENT_STARTED
        self.details.update({"conversation_id": self.conversation_id, "workspace_path": self.workspace_path})


@dataclass
class AgentMessage(AgentEvent):
    """Emitted when the agent generates a text message or assistant response."""

    content: str = ""

    def __post_init__(self):
        self.event_type = EventType.AGENT_MESSAGE
        self.details.update({"content": self.content})


@dataclass
class ToolCallStarted(AgentEvent):
    """Emitted when the agent requests a tool invocation."""

    tool_name: str = ""
    arguments: dict = field(default_factory=dict)

    def __post_init__(self):
        self.event_type = EventType.TOOL_CALL_STARTED
        self.details.update({"tool_name": self.tool_name, "arguments": self.arguments})


@dataclass
class ToolCallCompleted(AgentEvent):
    """Emitted when a tool invocation finishes execution."""

    tool_name: str = ""
    result: str = ""
    exit_code: int | None = None

    def __post_init__(self):
        self.event_type = EventType.TOOL_CALL_COMPLETED
        self.details.update({"tool_name": self.tool_name, "result": self.result, "exit_code": self.exit_code})


@dataclass
class PolicyDecision(AgentEvent):
    """Emitted when the wire policy evaluates a tool action."""

    tool_name: str = ""
    decision: str = ""  # "APPROVE", "DENY", "ASK_USER"
    rule_name: str = ""
    reason: str = ""

    def __post_init__(self):
        self.event_type = EventType.POLICY_DECISION
        self.details.update({"tool_name": self.tool_name, "decision": self.decision, "rule_name": self.rule_name, "reason": self.reason})


@dataclass
class UsageUpdated(AgentEvent):
    """Emitted when token usage or resource consumption metrics are updated."""

    prompt_tokens: int = 0
    candidates_tokens: int = 0
    total_tokens: int = 0

    def __post_init__(self):
        self.event_type = EventType.USAGE_UPDATED
        self.details.update({
            "prompt_tokens": self.prompt_tokens,
            "candidates_tokens": self.candidates_tokens,
            "total_tokens": self.total_tokens,
        })


@dataclass
class AgentCompleted(AgentEvent):
    """Emitted when an agent session completes its turn successfully."""

    text_output: str = ""
    duration_seconds: float = 0.0

    def __post_init__(self):
        self.event_type = EventType.AGENT_COMPLETED
        self.details.update({"text_output": self.text_output, "duration_seconds": self.duration_seconds})


@dataclass
class AgentFailed(AgentEvent):
    """Emitted when an agent session fails."""

    error_type: str = ""
    error_message: str = ""

    def __post_init__(self):
        self.event_type = EventType.AGENT_FAILED
        self.details.update({"error_type": self.error_type, "error_message": self.error_message})


@dataclass
class AgentCancelled(AgentEvent):
    """Emitted when an agent session is cancelled or timed out."""

    reason: str = ""

    def __post_init__(self):
        self.event_type = EventType.AGENT_CANCELLED
        self.details.update({"reason": self.reason})
