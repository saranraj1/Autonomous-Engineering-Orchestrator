"""Comprehensive tests for multi-provider fallback engine, multi-key rotation, and custom model endpoints."""

import asyncio
import io
import json
import os
import urllib.error
import urllib.request
from unittest.mock import MagicMock, patch
import pytest

from src.diagnostics.redaction import SecretRedactor
from src.runtime.custom_models import CustomModelRegistry, ModelEndpointConfig
from src.runtime.events import AgentEvent, AgentStarted, AgentCompleted
from src.runtime.interface import AgentRuntime
from src.runtime.local_action_runtime import LocalWorkspaceActionRuntime
from src.runtime.models import (
    AgentExecutionResult,
    AuthenticationError,
    RuntimeConfig,
    RuntimeStatus,
)
from src.runtime.provider_adapter import (
    CustomModelProviderAdapter,
    DahlInferenceProviderAdapter,
    FallbackProviderAdapter,
    GeminiProviderAdapter,
    ModelExecutionRequest,
    ModelExecutionResult,
    ProviderAuthenticationError,
    ProviderExecutionError,
    ProviderRuntimeAdapter,
    ProviderUnavailableError,
)
from src.runtime.resilient_runtime import LLMDrivenActionRuntime, ResilientAgentRuntime
from src.routing.models import ProviderHealth


class TestModelEndpointConfigAndRegistry:
    def test_multi_key_rotation(self):
        config = ModelEndpointConfig(
            name="test-model",
            provider="gemini",
            model_id="gemini-2.5-pro",
            api_keys=["key1", "key2", "key3"],
        )
        assert config.key_count() == 3
        assert config.get_active_api_key() == "key1"

        # Rotate after failure on key1
        next_key = config.rotate_key("key1")
        assert next_key == "key2"
        assert config.get_active_api_key() == "key2"

        # Rotate after failure on key2
        next_key = config.rotate_key("key2")
        assert next_key == "key3"
        assert config.get_active_api_key() == "key3"

        # Cycles back to key1
        next_key = config.rotate_key("key3")
        assert next_key == "key1"
        assert config.get_active_api_key() == "key1"

    def test_single_key_no_crash_on_rotation(self):
        config = ModelEndpointConfig(
            name="single",
            provider="gemini",
            model_id="gemini-flash",
            api_keys=["only-key"],
        )
        assert config.get_active_api_key() == "only-key"
        rotated = config.rotate_key("only-key")
        assert rotated == "only-key"

    def test_custom_model_registry(self):
        registry = CustomModelRegistry()
        ep = ModelEndpointConfig(
            name="deepseek-v3",
            provider="openai_compatible",
            model_id="deepseek-ai/DeepSeek-V3",
            base_url="https://api.deepinfra.com/v1/openai",
            api_keys=["di-key-123"],
        )
        registry.register_endpoint(ep)

        assert registry.has_endpoint("deepseek-v3")
        retrieved = registry.get_endpoint("deepseek-v3")
        assert retrieved is not None
        assert retrieved.base_url == "https://api.deepinfra.com/v1/openai"
        assert len(registry.list_endpoints()) == 1

    def test_registry_load_from_environment(self, monkeypatch):
        monkeypatch.setenv("GEMINI_API_KEYS", "gem_key_1, gem_key_2")
        monkeypatch.setenv("DAHL_API_KEY", "dahl_secret_key")
        monkeypatch.setenv("DAHL_BASE_URL", "https://custom.dahl.net/v1")
        monkeypatch.setenv("DAHL_MODEL", "dahl-heavy-70b")
        monkeypatch.setenv("AEO_CUSTOM_MODELS", json.dumps([
            {
                "name": "local-mistral",
                "provider": "ollama",
                "model_id": "mistral:latest",
                "base_url": "http://localhost:11434/v1"
            }
        ]))

        reg = CustomModelRegistry()
        reg.load_from_environment()

        # Check Gemini registered with 2 keys
        gemini_ep = reg.get_endpoint("gemini")
        assert gemini_ep is not None
        assert gemini_ep.key_count() == 2
        assert gemini_ep.api_keys == ["gem_key_1", "gem_key_2"]

        # Check Dahl registered
        dahl_ep = reg.get_endpoint("dahl")
        assert dahl_ep is not None
        assert dahl_ep.model_id == "dahl-heavy-70b"
        assert dahl_ep.base_url == "https://custom.dahl.net/v1"
        assert dahl_ep.api_keys == ["dahl_secret_key"]

        # Check custom model
        mistral_ep = reg.get_endpoint("local-mistral")
        assert mistral_ep is not None
        assert mistral_ep.base_url == "http://localhost:11434/v1"


class TestGeminiProviderAdapter:
    @pytest.mark.asyncio
    async def test_gemini_health_check(self):
        adapter = GeminiProviderAdapter(api_keys=["valid_key_123"])
        health = await adapter.check_health()
        assert health.is_available is True
        assert "1 key" in health.reason

        empty_adapter = GeminiProviderAdapter(api_keys=[])
        empty_health = await empty_adapter.check_health()
        assert empty_health.is_available is False

    @pytest.mark.asyncio
    async def test_gemini_key_rotation_on_429(self):
        adapter = GeminiProviderAdapter(
            api_keys=["key1_exhausted", "key2_working"],
            default_model="gemini-2.5-pro",
        )

        mock_resp_data = {
            "candidates": [
                {
                    "content": {
                        "parts": [{"text": "Gemini response from key2"}]
                    }
                }
            ],
            "usageMetadata": {
                "promptTokenCount": 15,
                "candidatesTokenCount": 8,
            }
        }

        call_count = 0

        def fake_urlopen(req, timeout):
            nonlocal call_count
            call_count += 1
            if req.get_header("X-goog-api-key") == "key1_exhausted":
                fp = io.BytesIO(b'{"error": {"code": 429, "message": "Resource exhausted"}}')
                raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", {}, fp)
            else:
                resp = MagicMock()
                resp.read.return_value = json.dumps(mock_resp_data).encode("utf-8")
                resp.__enter__.return_value = resp
                return resp

        with patch("urllib.request.urlopen", side_effect=fake_urlopen):
            req = ModelExecutionRequest(
                project_id="p1",
                graph_version=1,
                run_id="r1",
                selected_provider="gemini",
                selected_model="gemini-2.5-pro",
                category="test",
                prompt_text="Hello world",
                timeout_seconds=5.0,
            )
            result = await adapter.execute(req)
            assert result.is_success is True
            assert "Gemini response from key2" in result.text_output
            assert call_count == 2
            assert adapter.config.get_active_api_key() == "key2_working"


class TestDahlInferenceProviderAdapter:
    @pytest.mark.asyncio
    async def test_dahl_key_rotation_on_rate_limit(self):
        adapter = DahlInferenceProviderAdapter(
            api_keys=["dahl_k1", "dahl_k2"],
            base_url="https://api.dahl.ai/v1",
            default_model="dahl-code-70b",
        )

        mock_resp_data = {
            "choices": [
                {"message": {"role": "assistant", "content": "Dahl code output"}}
            ],
            "usage": {"prompt_tokens": 20, "completion_tokens": 10}
        }

        call_count = 0

        def fake_urlopen(req, timeout):
            nonlocal call_count
            call_count += 1
            auth_header = req.headers.get("Authorization", "")
            if "dahl_k1" in auth_header:
                fp = io.BytesIO(b'{"error": "rate limit reached"}')
                raise urllib.error.HTTPError(req.full_url, 429, "Rate Limited", {}, fp)
            else:
                resp = MagicMock()
                resp.read.return_value = json.dumps(mock_resp_data).encode("utf-8")
                resp.__enter__.return_value = resp
                return resp

        with patch("urllib.request.urlopen", side_effect=fake_urlopen):
            req = ModelExecutionRequest(
                project_id="p1",
                graph_version=1,
                run_id="r1",
                selected_provider="dahl",
                selected_model="dahl-code-70b",
                category="coding",
                prompt_text="Write a function",
                timeout_seconds=5.0,
            )
            result = await adapter.execute(req)
            assert result.is_success is True
            assert result.text_output == "Dahl code output"
            assert call_count == 2
            assert adapter.config.get_active_api_key() == "dahl_k2"


class TestFallbackProviderAdapter:
    @pytest.mark.asyncio
    async def test_fallback_sequence_when_primary_fails(self):
        # Tier 1 fails
        failing_mock = MagicMock(spec=ProviderRuntimeAdapter)
        failing_mock.provider_name = "failing-gemini"
        failing_mock.check_health = MagicMock(return_value=asyncio.Future())
        failing_mock.check_health.return_value.set_result(ProviderHealth(provider="failing-gemini", model="m1", is_available=False, reason="Quota exhausted"))
        failing_mock.execute = MagicMock(side_effect=ProviderExecutionError("Rate limit 429", provider="failing-gemini"))

        # Tier 2 succeeds
        working_mock = MagicMock(spec=ProviderRuntimeAdapter)
        working_mock.provider_name = "working-dahl"
        working_mock.check_health = MagicMock(return_value=asyncio.Future())
        working_mock.check_health.return_value.set_result(ProviderHealth(provider="working-dahl", model="m2", is_available=True, reason="Operational"))
        working_mock.execute = MagicMock(return_value=asyncio.Future())
        working_mock.execute.return_value.set_result(
            ModelExecutionResult(
                provider="working-dahl",
                model="dahl-code-70b",
                category="coding",
                text_output="Success from Tier 2",
                stdout="Success from Tier 2",
                input_tokens=10,
                output_tokens=5,
                is_success=True,
            )
        )

        composite = FallbackProviderAdapter(adapters=[failing_mock, working_mock])
        health = await composite.check_health()
        assert health.is_available is True
        assert "working-dahl" in health.reason

        req = ModelExecutionRequest(
            project_id="p1",
            graph_version=1,
            run_id="r1",
            selected_provider="fallback",
            selected_model="any",
            category="coding",
            prompt_text="Solve task",
        )
        res = await composite.execute(req)
        assert res.is_success is True
        assert res.text_output == "Success from Tier 2"


class TestResilientAgentRuntime:
    @pytest.mark.asyncio
    async def test_resilient_runtime_tier_failover(self, tmp_path):
        # Primary runtime fails with AuthenticationError
        primary_failing = MagicMock(spec=AgentRuntime)
        primary_failing.initialize = MagicMock(return_value=asyncio.Future())
        primary_failing.initialize.return_value.set_result(None)
        primary_failing.cancel = MagicMock(return_value=asyncio.Future())
        primary_failing.cancel.return_value.set_result(None)
        primary_failing.close = MagicMock(return_value=asyncio.Future())
        primary_failing.close.return_value.set_result(None)
        primary_failing.execute_task = MagicMock(side_effect=AuthenticationError("Invalid API Key for primary"))

        # Fallback runtime succeeds
        action_rt = LocalWorkspaceActionRuntime()
        prompt = (
            "Create a test file:\n"
            "```write_file: hello.txt\n"
            "Hello from AEO Fallback Engine!\n"
            "```\n"
        )

        resilient = ResilientAgentRuntime(
            runtimes=[primary_failing, action_rt],
            tier_names=["tier1-failing-sdk", "tier2-workspace-action"],
        )

        result = await resilient.execute_task(
            prompt=prompt,
            workspace_path=str(tmp_path),
        )

        assert result.is_success is True
        target_file = tmp_path / "hello.txt"
        assert target_file.exists()
        assert target_file.read_text(encoding="utf-8") == "Hello from AEO Fallback Engine!\n"
