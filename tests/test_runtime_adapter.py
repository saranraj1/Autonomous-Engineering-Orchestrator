"""Tests for AgentRuntime interface, AntigravitySDKAdapter lifecycle, event streaming, and SDK isolation."""

import os
from pathlib import Path
import pytest
from src.runtime import (
    AgentRuntime,
    AntigravitySDKAdapter,
    RuntimeConfig,
    RuntimeStatus,
    AgentExecutionResult,
    AuthenticationError,
    AgentStarted,
    AgentMessage,
    UsageUpdated,
    AgentCompleted,
    AgentCancelled,
    AgentFailed,
    EventType,
)


def test_adapter_implements_agent_runtime_interface():
    """Verifies that AntigravitySDKAdapter satisfies the AgentRuntime abstract contract."""
    adapter = AntigravitySDKAdapter()
    assert isinstance(adapter, AgentRuntime)


def test_adapter_config_validation_missing_gemini_key(monkeypatch):
    """Verifies that selecting endpoint_type='gemini' without an API key raises AuthenticationError."""
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    adapter = AntigravitySDKAdapter()
    config = RuntimeConfig(endpoint_type="gemini", api_key=None)
    adapter.config = config

    with pytest.raises(AuthenticationError) as exc_info:
        adapter._build_agent_config("C:/test/workspace", lambda *_: None)

    assert "Gemini API key is required" in str(exc_info.value)


def test_adapter_config_validation_missing_vertex_config(monkeypatch):
    """Verifies that selecting endpoint_type='vertex' without project/location/key raises AuthenticationError."""
    monkeypatch.delenv("GOOGLE_CLOUD_PROJECT", raising=False)
    monkeypatch.delenv("GOOGLE_CLOUD_LOCATION", raising=False)
    adapter = AntigravitySDKAdapter()
    config = RuntimeConfig(endpoint_type="vertex", project=None, location=None, api_key=None)
    adapter.config = config

    with pytest.raises(AuthenticationError) as exc_info:
        adapter._build_agent_config("C:/test/workspace", lambda *_: None)

    assert "Vertex AI requires" in str(exc_info.value)


def test_adapter_builds_valid_local_config():
    """Verifies that local endpoint configuration creates a valid LocalOpenAIAgentConfig."""
    adapter = AntigravitySDKAdapter()
    config = RuntimeConfig(
        endpoint_type="local",
        model="gemma4:31b-cloud",
        base_url="http://127.0.0.1:11434/v1",
        workspaces=["C:/test/workspace"],
    )
    adapter.config = config
    agent_config = adapter._build_agent_config("C:/test/workspace", lambda *_: None)

    assert agent_config.model == "gemma4:31b-cloud"
    assert len(agent_config.policies) > 0


def test_sdk_isolation_across_orchestrator_modules():
    """Strictly verifies that no domain module outside src/runtime/ and src/policies/ imports google.antigravity."""
    src_root = Path("src").resolve()
    forbidden_import = "google.antigravity"

    violations = []
    for py_file in src_root.rglob("*.py"):
        rel_path = py_file.relative_to(src_root).as_posix()
        # Only src/runtime/ and src/policies/ are permitted to interact with the SDK
        if rel_path.startswith("runtime/") or rel_path.startswith("policies/"):
            continue

        content = py_file.read_text(encoding="utf-8")
        if forbidden_import in content or "from google import antigravity" in content:
            violations.append(str(py_file))

    assert not violations, f"SDK encapsulation violated! Found {forbidden_import} in: {violations}"


def test_event_hierarchy_and_serialization():
    """Verifies that all normalized execution events serialize required fields."""
    e_start = AgentStarted(conversation_id="conv-123", workspace_path="/test")
    assert e_start.event_type == EventType.AGENT_STARTED
    assert e_start.details["conversation_id"] == "conv-123"

    e_msg = AgentMessage(content="Hello world")
    assert e_msg.event_type == EventType.AGENT_MESSAGE
    assert e_msg.details["content"] == "Hello world"

    e_usage = UsageUpdated(prompt_tokens=100, candidates_tokens=50, total_tokens=150)
    assert e_usage.event_type == EventType.USAGE_UPDATED
    assert e_usage.details["total_tokens"] == 150

    e_done = AgentCompleted(text_output="Done", duration_seconds=1.5)
    assert e_done.event_type == EventType.AGENT_COMPLETED
    assert e_done.details["duration_seconds"] == 1.5

    e_cancel = AgentCancelled(reason="User abort")
    assert e_cancel.event_type == EventType.AGENT_CANCELLED
    assert e_cancel.details["reason"] == "User abort"

    e_fail = AgentFailed(error_type="Timeout", error_message="Exceeded limit")
    assert e_fail.event_type == EventType.AGENT_FAILED
    assert e_fail.details["error_type"] == "Timeout"
