"""Controlled real smoke test for AntigravitySDKAdapter against isolated test directory."""

import asyncio
import os
import pytest
from src.runtime import (
    AntigravitySDKAdapter,
    RuntimeConfig,
    RuntimeStatus,
    EventType,
)


@pytest.mark.skipif(
    not os.environ.get("AEO_ENABLE_LIVE_SMOKE"),
    reason="Live Antigravity smoke test requires local daemon and AEO_ENABLE_LIVE_SMOKE=1",
)
@pytest.mark.asyncio
async def test_real_antigravity_sdk_adapter_smoke(tmp_path):
    """Executes a real controlled coding task through AntigravitySDKAdapter in an isolated test workspace."""
    workspace = tmp_path / "smoke_ws"
    workspace.mkdir(parents=True, exist_ok=True)
    ws_path = str(workspace)

    config = RuntimeConfig(
        endpoint_type="local",
        model="gemma4:31b-cloud",
        base_url="http://127.0.0.1:11434/v1",
        timeout_seconds=120.0,
    )

    adapter = AntigravitySDKAdapter(config)
    emitted_events = []

    def on_event(ev):
        emitted_events.append(ev)

    prompt = (
        "Create a file named 'smoke_output.txt' containing 'antigravity_runtime_verified' "
        "using the file creation tool."
    )

    result = await adapter.execute_task(
        prompt=prompt,
        workspace_path=ws_path,
        event_callback=on_event,
    )

    # Verify execution outcome
    assert result.status == RuntimeStatus.COMPLETED
    assert result.conversation_id != ""
    assert result.duration_seconds > 0.0

    # Verify event streaming was captured
    event_types = [e.event_type for e in emitted_events]
    assert EventType.AGENT_STARTED in event_types
    assert EventType.AGENT_COMPLETED in event_types

    # Verify file was actually created on disk in workspace
    created_file = workspace / "smoke_output.txt"
    assert created_file.exists()
    content = created_file.read_text(encoding="utf-8").strip()
    assert "antigravity_runtime_verified" in content
