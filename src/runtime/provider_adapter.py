"""Provider runtime adapter interfaces and concrete implementations."""

from abc import ABC, abstractmethod
import asyncio
import json
import os
import socket
import time
import urllib.error
import urllib.request
from typing import Any
from src.diagnostics.redaction import SecretRedactor
from src.economics.models import MetricOrigin
from src.routing.models import ProviderHealth, TaskCategory
from src.runtime.custom_models import CustomModelRegistry, GLOBAL_MODEL_REGISTRY, ModelEndpointConfig
from src.runtime.interface import AgentRuntime
from src.runtime.models import (
    AgentExecutionResult,
    RuntimeConfig,
    RuntimeStatus,
    RuntimeTimeoutError,
    RuntimeCancelledError,
    AuthenticationError,
)
from src.runtime.noninferential_guard import check_noninferential_guard
from src.runtime.adapter import (
    AntigravitySDKAdapter,
    AntigravityCLIAdapter,
    AgyCLIAdapter,
    GeminiCLIAdapter,
)
from src.runtime.provider_models import (
    ModelExecutionRequest,
    ModelExecutionResult,
    ProviderRuntimeError,
    ProviderAuthenticationError,
    ProviderConfigurationError,
    ProviderExecutionError,
    ProviderMismatchError,
    ProviderProtocolError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)


class ProviderRuntimeAdapter(ABC):
    """Abstract interface defining the uniform provider execution contract."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Returns the canonical provider name (e.g. 'antigravity', 'anthropic', 'google', 'ollama', 'mock')."""
        pass

    @abstractmethod
    async def execute(self, request: ModelExecutionRequest) -> ModelExecutionResult:
        """Executes the requested model invocation and returns a normalized result."""
        pass

    @abstractmethod
    async def check_health(self, model: str | None = None) -> ProviderHealth:
        """Checks the availability and health status of the provider."""
        pass


class AntigravityProviderAdapter(ProviderRuntimeAdapter):
    """Adapter wrapping the primary Antigravity SDK or CLI agent runtime."""

    def __init__(
        self,
        runtime: AgentRuntime | None = None,
        is_healthy: bool = True,
        mode: str = "sdk",
        cli_executable: str | None = None,
        default_config: RuntimeConfig | None = None,
    ):
        if runtime is not None:
            self._runtime = runtime
        elif mode == "cli":
            self._runtime = AntigravityCLIAdapter(default_config=default_config, cli_executable=cli_executable)
        else:
            self._runtime = AntigravitySDKAdapter(default_config=default_config)
        self._is_healthy = is_healthy
        self._mode = mode

    @property
    def provider_name(self) -> str:
        return "antigravity"

    async def check_health(self, model: str | None = None) -> ProviderHealth:
        if not self._is_healthy or self._runtime is None:
            return ProviderHealth(
                provider=self.provider_name,
                model=model or f"primary-{self._mode}",
                is_available=False,
                reason="Primary Antigravity runtime is unavailable.",
            )
        if hasattr(self._runtime, "check_health"):
            return await self._runtime.check_health(model)
        return ProviderHealth(
            provider=self.provider_name,
            model=model or f"primary-{self._mode}",
            is_available=True,
            reason=f"Primary Antigravity {self._mode.upper()} runtime available",
        )

    async def execute(self, request: ModelExecutionRequest) -> ModelExecutionResult:
        check_noninferential_guard(
            f"AntigravityProviderAdapter.execute(provider={request.selected_provider}, model={request.selected_model})"
        )
        if request.selected_provider != self.provider_name:
            raise ProviderMismatchError(
                f"AntigravityProviderAdapter cannot execute provider '{request.selected_provider}'.",
                provider=request.selected_provider,
                model=request.selected_model,
            )

        if not self._is_healthy or self._runtime is None:
            raise ProviderUnavailableError(
                "Antigravity primary runtime is unavailable.",
                provider=self.provider_name,
                model=request.selected_model,
            )

        start_time = time.perf_counter()
        workspace = request.workspace_path or os.getcwd()

        try:
            import inspect
            sig = inspect.signature(self._runtime.execute_task)
            call_kwargs = {"prompt": request.prompt_text, "workspace_path": workspace}
            if "timeout_seconds" in sig.parameters or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()):
                call_kwargs["timeout_seconds"] = request.timeout_seconds
            if "event_callback" in sig.parameters or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()):
                call_kwargs["event_callback"] = request.event_callback

            agent_result: AgentExecutionResult = await asyncio.wait_for(
                self._runtime.execute_task(**call_kwargs),
                timeout=request.timeout_seconds + 5.0,
            )
            duration_ms = (time.perf_counter() - start_time) * 1000.0

            redacted_output = SecretRedactor.redact(agent_result.text_output)
            if agent_result.total_tokens > 0 or agent_result.prompt_tokens > 0 or agent_result.candidates_tokens > 0:
                token_origin = MetricOrigin.PROVIDER_REPORTED
                input_tokens = agent_result.prompt_tokens
                output_tokens = agent_result.candidates_tokens
            else:
                token_origin = MetricOrigin.ESTIMATED
                from src.economics.meter import UsageMeter
                meter = UsageMeter()
                input_tokens = meter.estimate_prompt_tokens(request.prompt_text)
                output_tokens = meter.estimate_prompt_tokens(redacted_output)

            is_success = agent_result.status == RuntimeStatus.COMPLETED
            err_type = "AgentExecutionFailure" if not is_success else None
            err_msg = agent_result.error_message if not is_success else None

            return ModelExecutionResult(
                provider=self.provider_name,
                model=request.selected_model,
                category=request.category,
                text_output=redacted_output,
                stdout=redacted_output,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                token_usage_origin=token_origin,
                latency_ms=duration_ms,
                is_success=is_success,
                error_type=err_type,
                error_message=err_msg,
                raw_response_metadata={"conversation_id": agent_result.conversation_id},
            )

        except asyncio.TimeoutError:
            duration_ms = (time.perf_counter() - start_time) * 1000.0
            raise ProviderTimeoutError(
                f"Antigravity runtime invocation timed out after {request.timeout_seconds}s.",
                provider=self.provider_name,
                model=request.selected_model,
            )
        except RuntimeTimeoutError:
            duration_ms = (time.perf_counter() - start_time) * 1000.0
            raise ProviderTimeoutError(
                f"Antigravity runtime invocation timed out after {request.timeout_seconds}s.",
                provider=self.provider_name,
                model=request.selected_model,
            )
        except AuthenticationError as e:
            raise ProviderAuthenticationError(
                f"Antigravity authentication failed: {e}",
                provider=self.provider_name,
                model=request.selected_model,
            )
        except Exception as e:
            raise ProviderExecutionError(
                f"Antigravity execution failed: {e}",
                provider=self.provider_name,
                model=request.selected_model,
            )


class AgyCLIProviderAdapter(AntigravityProviderAdapter):
    """ProviderRuntimeAdapter backed by the signed-in native Antigravity CLI (`agy`)."""

    def __init__(
        self,
        runtime: AgyCLIAdapter | None = None,
        cli_executable: str | None = None,
        default_config: RuntimeConfig | None = None,
    ):
        cli_rt = runtime or AgyCLIAdapter(default_config=default_config, cli_executable=cli_executable)
        super().__init__(runtime=cli_rt, is_healthy=True, mode="cli")

    @property
    def provider_name(self) -> str:
        return "agy-cli"


class GeminiCLIProviderAdapter(AntigravityProviderAdapter):
    """ProviderRuntimeAdapter backed by the native Gemini CLI (`gemini`)."""

    def __init__(
        self,
        runtime: GeminiCLIAdapter | None = None,
        cli_executable: str | None = None,
        default_config: RuntimeConfig | None = None,
    ):
        cli_rt = runtime or GeminiCLIAdapter(default_config=default_config, cli_executable=cli_executable)
        super().__init__(runtime=cli_rt, is_healthy=True, mode="cli")

    @property
    def provider_name(self) -> str:
        return "gemini-cli"


_OLLAMA_PROBE_CACHE: dict[str, tuple[bool, tuple[str, ...], str, float]] = {}
_OLLAMA_PROBE_TTL_SECONDS = 30.0
_OLLAMA_PROBE_CACHE_MAX = 64


def probe_ollama_daemon(
    base_url: str = "http://127.0.0.1:11434",
    timeout_seconds: float = 1.0,
) -> tuple[bool, list[str], str]:
    """Probes local Ollama `/api/tags` endpoint without raising and caches briefly."""
    clean_base = (base_url or "http://127.0.0.1:11434").rstrip("/")
    now = time.monotonic()
    cached = _OLLAMA_PROBE_CACHE.get(clean_base)
    if cached is not None and (now - cached[3]) < _OLLAMA_PROBE_TTL_SECONDS:
        return cached[0], list(cached[1]), cached[2]

    url = f"{clean_base}/api/tags"
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            models = [
                str(m.get("name"))
                for m in (data.get("models") or [])
                if isinstance(m, dict) and m.get("name")
            ]
            res = (True, tuple(models), f"Local Ollama daemon responsive ({len(models)} model(s) loaded)")
    except Exception as err:
        res = (False, (), f"Local Ollama daemon unreachable: {SecretRedactor.redact(str(err))}")
    if len(_OLLAMA_PROBE_CACHE) >= _OLLAMA_PROBE_CACHE_MAX and clean_base not in _OLLAMA_PROBE_CACHE:
        stale_keys = [k for k, v in _OLLAMA_PROBE_CACHE.items() if (now - v[3]) >= _OLLAMA_PROBE_TTL_SECONDS]
        for k in stale_keys or [next(iter(_OLLAMA_PROBE_CACHE))]:
            _OLLAMA_PROBE_CACHE.pop(k, None)
    _OLLAMA_PROBE_CACHE[clean_base] = (res[0], res[1], res[2], time.monotonic())
    return res[0], list(res[1]), res[2]


def select_preferred_ollama_model(models: list[str], configured: str | None = None) -> str:
    """Chooses configured or best non-embedding local Ollama model."""
    req = (configured or "").strip()
    if req and (not models or req in models):
        return req
    candidates = [
        m for m in models
        if "embed" not in m.lower() and not m.lower().endswith("-cloud")
    ]
    for pref in ("qwen2.5-coder", "qwen2.5:1.5b", "qwen3.5", "qwen2.5", "llama", "deepseek"):
        for m in candidates:
            if pref in m.lower():
                return m
    if candidates:
        return candidates[0]
    return req or (models[0] if models else "qwen2.5-coder:7b")


class OllamaProviderAdapter(ProviderRuntimeAdapter):
    """Local Ollama provider adapter for bounded local model execution."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:11434",
        is_available: bool = False,
        mock_response_text: str | None = None,
        use_live_http: bool = False,
        default_model: str = "qwen2.5-coder:7b",
        auto_probe: bool = False,
    ):
        self.base_url = base_url
        self._is_available = is_available
        self._mock_response_text = mock_response_text
        self._use_live_http = use_live_http
        self.default_model = default_model
        self._auto_probe = auto_probe
        self._last_tokens_reported = True
        if auto_probe:
            ok, models, _ = probe_ollama_daemon(self.base_url, timeout_seconds=1.0)
            if ok:
                self._is_available = True
                self.default_model = select_preferred_ollama_model(models, configured=default_model)

    @property
    def provider_name(self) -> str:
        return "ollama"

    def set_available(self, is_available: bool) -> None:
        self._is_available = is_available

    async def check_health(self, model: str | None = None) -> ProviderHealth:
        if self._auto_probe:
            ok, models, detail = await asyncio.to_thread(probe_ollama_daemon, self.base_url, 1.0)
            self._is_available = ok
            eff_model = model or select_preferred_ollama_model(models, configured=self.default_model)
            return ProviderHealth(
                provider=self.provider_name,
                model=eff_model,
                is_available=ok,
                reason=detail,
            )
        return ProviderHealth(
            provider=self.provider_name,
            model=model or self.default_model,
            is_available=self._is_available,
            reason="Local Ollama daemon responsive" if self._is_available else "Local Ollama daemon not found or offline",
        )

    def _execute_http_sync(self, prompt: str, model: str, timeout: float) -> tuple[str, int, int]:
        url = f"{self.base_url.rstrip('/')}/api/generate"
        payload = {"model": model, "prompt": prompt, "stream": False}
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                out = data.get("response", "")
                has_usage = ("prompt_eval_count" in data) or ("eval_count" in data)
                self._last_tokens_reported = bool(has_usage)
                p_tok = data.get("prompt_eval_count", len(prompt.split()))
                c_tok = data.get("eval_count", len(out.split()))
                return out, p_tok, c_tok
        except (TimeoutError, socket.timeout) as err:
            raise ProviderTimeoutError(
                f"Ollama request timed out after {timeout}s: {err}",
                provider=self.provider_name,
                model=model,
            )
        except urllib.error.HTTPError as err:
            err_body = err.read().decode("utf-8", errors="replace")
            raise ProviderExecutionError(
                f"Ollama returned HTTP {err.code}: {SecretRedactor.redact(err_body)}",
                provider=self.provider_name,
                model=model,
            )
        except urllib.error.URLError as err:
            if isinstance(err.reason, (TimeoutError, socket.timeout)):
                raise ProviderTimeoutError(
                    f"Ollama request timed out: {err.reason}",
                    provider=self.provider_name,
                    model=model,
                )
            raise ProviderUnavailableError(
                f"Ollama endpoint unreachable at {self.base_url}: {err.reason}",
                provider=self.provider_name,
                model=model,
            )

    async def execute(self, request: ModelExecutionRequest) -> ModelExecutionResult:
        if request.selected_provider != self.provider_name:
            raise ProviderMismatchError(
                f"OllamaProviderAdapter cannot execute provider '{request.selected_provider}'.",
                provider=request.selected_provider,
                model=request.selected_model,
            )

        if self._auto_probe and not self._is_available:
            ok, _, _ = await asyncio.to_thread(probe_ollama_daemon, self.base_url, 1.0)
            self._is_available = ok

        if not self._is_available:
            raise ProviderUnavailableError(
                "Local Ollama provider is offline or unreachable.",
                provider=request.selected_provider,
                model=request.selected_model,
            )

        target_model = request.selected_model or self.default_model
        start_time = time.perf_counter()
        if self._use_live_http and not self._mock_response_text:
            self._last_tokens_reported = True
            out_text, p_tok, c_tok = await asyncio.to_thread(
                self._execute_http_sync,
                request.prompt_text,
                target_model,
                request.timeout_seconds,
            )
            token_origin = MetricOrigin.PROVIDER_REPORTED if self._last_tokens_reported else MetricOrigin.ESTIMATED
        else:
            out_text = self._mock_response_text or f"Ollama local output for {request.category}"
            p_tok = len(request.prompt_text.split())
            c_tok = len(out_text.split())
            token_origin = MetricOrigin.PROVIDER_REPORTED
        redacted_output = SecretRedactor.redact_credentials_only(out_text)
        duration_ms = (time.perf_counter() - start_time) * 1000.0

        return ModelExecutionResult(
            provider=self.provider_name,
            model=target_model,
            category=request.category,
            text_output=redacted_output,
            stdout=redacted_output,
            input_tokens=p_tok,
            output_tokens=c_tok,
            token_usage_origin=token_origin,
            latency_ms=duration_ms,
            is_success=True,
            raw_response_metadata={"endpoint": self.base_url},
        )


class OpenAICompatibleProviderAdapter(ProviderRuntimeAdapter):
    """Generic cloud / OpenAI-compatible API provider adapter with strict secret redaction."""

    def __init__(
        self,
        provider_name: str,
        api_key: str | None = None,
        base_url: str | None = None,
        is_healthy: bool = True,
    ):
        self._provider_name = provider_name
        self._api_key = api_key
        self._base_url = base_url
        self._is_healthy = is_healthy

    @property
    def provider_name(self) -> str:
        return self._provider_name

    async def check_health(self, model: str | None = None) -> ProviderHealth:
        return ProviderHealth(
            provider=self.provider_name,
            model=model or "default-model",
            is_available=self._is_healthy,
            reason=f"{self.provider_name} online" if self._is_healthy else f"{self.provider_name} unavailable",
        )

    def _execute_http_sync(self, prompt: str, model: str, timeout: float) -> tuple[str, int, int]:
        url = f"{self._base_url.rstrip('/')}/chat/completions"
        payload = {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
        }
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                choices = data.get("choices", [])
                out = choices[0].get("message", {}).get("content", "") if choices else ""
                usage = data.get("usage", {})
                p_tok = usage.get("prompt_tokens", len(prompt.split()))
                c_tok = usage.get("completion_tokens", len(out.split()))
                return out, p_tok, c_tok
        except urllib.error.HTTPError as err:
            err_body = err.read().decode("utf-8", errors="replace")
            if err.code in (401, 403):
                raise ProviderAuthenticationError(
                    f"{self.provider_name} authentication failed (HTTP {err.code}): {SecretRedactor.redact(err_body)}",
                    provider=self.provider_name,
                    model=model,
                )
            raise ProviderExecutionError(
                f"{self.provider_name} returned HTTP {err.code}: {SecretRedactor.redact(err_body)}",
                provider=self.provider_name,
                model=model,
            )
        except urllib.error.URLError as err:
            raise ProviderUnavailableError(
                f"{self.provider_name} endpoint unreachable: {err.reason}",
                provider=self.provider_name,
                model=model,
            )

    async def execute(self, request: ModelExecutionRequest) -> ModelExecutionResult:
        if request.selected_provider != self.provider_name:
            raise ProviderMismatchError(
                f"{self.provider_name} adapter cannot execute provider '{request.selected_provider}'.",
                provider=request.selected_provider,
                model=request.selected_model,
            )

        if not self._is_healthy:
            raise ProviderUnavailableError(
                f"Provider '{self.provider_name}' is currently unavailable.",
                provider=self.provider_name,
                model=request.selected_model,
            )

        start_time = time.perf_counter()
        redacted_prompt = SecretRedactor.redact(request.prompt_text)
        if self._base_url:
            out_text, p_tok, c_tok = await asyncio.to_thread(
                self._execute_http_sync,
                request.prompt_text,
                request.selected_model,
                request.timeout_seconds,
            )
        else:
            # Explicit in-memory stub mode for unit testing without network configuration
            out_text = f"Simulated response from {self.provider_name} model {request.selected_model} for category {request.category}"
            p_tok = len(redacted_prompt.split())
            c_tok = len(out_text.split())
        redacted_output = SecretRedactor.redact_credentials_only(out_text)
        duration_ms = (time.perf_counter() - start_time) * 1000.0

        return ModelExecutionResult(
            provider=self.provider_name,
            model=request.selected_model,
            category=request.category,
            text_output=redacted_output,
            stdout=redacted_output,
            input_tokens=p_tok,
            output_tokens=c_tok,
            token_usage_origin=MetricOrigin.PROVIDER_REPORTED,
            latency_ms=duration_ms,
            is_success=True,
            raw_response_metadata={"provider": self.provider_name},
        )


class MockProviderRuntimeAdapter(ProviderRuntimeAdapter):
    """Deterministic mock provider adapter for unit testing all failure and success scenarios."""

    def __init__(
        self,
        provider_name: str = "mock",
        is_healthy: bool = True,
        mock_output: str = "Mock execution output",
        simulated_input_tokens: int = 100,
        simulated_output_tokens: int = 50,
        simulated_origin: MetricOrigin = MetricOrigin.PROVIDER_REPORTED,
        simulated_latency_ms: float = 150.0,
        fail_with_error: Exception | None = None,
    ):
        self._provider_name = provider_name
        self.is_healthy = is_healthy
        self.mock_output = mock_output
        self.simulated_input_tokens = simulated_input_tokens
        self.simulated_output_tokens = simulated_output_tokens
        self.simulated_origin = simulated_origin
        self.simulated_latency_ms = simulated_latency_ms
        self.fail_with_error = fail_with_error
        self.executed_requests: list[ModelExecutionRequest] = []

    @property
    def provider_name(self) -> str:
        return self._provider_name

    async def check_health(self, model: str | None = None) -> ProviderHealth:
        return ProviderHealth(
            provider=self.provider_name,
            model=model or "test-model",
            is_available=self.is_healthy,
            reason="Mock healthy" if self.is_healthy else "Mock provider unhealthy",
        )

    async def execute(self, request: ModelExecutionRequest) -> ModelExecutionResult:
        self.executed_requests.append(request)

        if request.selected_provider != self.provider_name:
            raise ProviderMismatchError(
                f"Mock adapter for '{self.provider_name}' received request for '{request.selected_provider}'.",
                provider=request.selected_provider,
                model=request.selected_model,
            )

        if not self.is_healthy:
            raise ProviderUnavailableError(
                f"Mock provider '{self.provider_name}' is marked unhealthy.",
                provider=self.provider_name,
                model=request.selected_model,
            )

        if self.fail_with_error is not None:
            raise self.fail_with_error

        redacted_output = SecretRedactor.redact(self.mock_output)
        return ModelExecutionResult(
            provider=self.provider_name,
            model=request.selected_model,
            category=request.category,
            text_output=redacted_output,
            stdout=redacted_output,
            input_tokens=self.simulated_input_tokens,
            output_tokens=self.simulated_output_tokens,
            token_usage_origin=self.simulated_origin,
            latency_ms=self.simulated_latency_ms,
            is_success=True,
            raw_response_metadata={"mock": True},
        )


class ProviderRuntimeRegistry:
    """Registry maintaining available ProviderRuntimeAdapter instances."""

    def __init__(self) -> None:
        self._adapters: dict[str, ProviderRuntimeAdapter] = {}

    def register_adapter(self, adapter: ProviderRuntimeAdapter) -> None:
        """Registers a provider adapter instance."""
        self._adapters[adapter.provider_name] = adapter

    def get_adapter(self, provider: str) -> ProviderRuntimeAdapter:
        """Retrieves the adapter for a provider. Fails closed with ProviderUnavailableError if missing."""
        if provider not in self._adapters:
            raise ProviderUnavailableError(
                f"No runtime adapter registered for provider '{provider}'. Registered providers: {list(self._adapters.keys())}.",
                provider=provider,
            )
        return self._adapters[provider]

    def has_adapter(self, provider: str) -> bool:
        return provider in self._adapters



# -----------------------------------------------------------------------------
# Multi-Key Gemini, Dahl Inference, and Custom Model Adapters
# -----------------------------------------------------------------------------


class GeminiProviderAdapter(ProviderRuntimeAdapter):
    """Direct Google Gemini REST API adapter supporting multi-key pool rotation and secret redaction."""

    def __init__(
        self,
        api_keys: list[str] | str | None = None,
        default_model: str = "gemini-3.1-pro-preview",
        base_url: str = "https://generativelanguage.googleapis.com/v1beta",
        endpoint_config: ModelEndpointConfig | None = None,
        provider_name: str = "gemini",
    ):
        self._provider_name = provider_name
        self._last_tokens_reported = True
        if endpoint_config:
            self.config = endpoint_config
        else:
            if isinstance(api_keys, str):
                keys = [k.strip() for k in api_keys.split(",") if k.strip()]
            else:
                keys = list(api_keys or [])
            self.config = ModelEndpointConfig(
                name=provider_name,
                provider=provider_name,
                model_id=default_model,
                base_url=base_url,
                api_keys=keys,
            )

    @property
    def provider_name(self) -> str:
        return self._provider_name

    async def check_health(self, model: str | None = None) -> ProviderHealth:
        has_keys = self.config.key_count() > 0
        return ProviderHealth(
            provider=self.provider_name,
            model=model or self.config.model_id,
            is_available=has_keys,
            reason=f"Gemini API configured with {self.config.key_count()} key(s)" if has_keys else "No Gemini API keys configured",
        )

    def _execute_sync(self, prompt: str, model_id: str, timeout_seconds: float) -> tuple[str, int, int]:
        """Synchronous HTTP execution against Google Gemini REST endpoint with key rotation."""
        active_key = self.config.get_active_api_key()
        if not active_key:
            raise ProviderAuthenticationError(
                "No API key available for Gemini provider.",
                provider=self.provider_name,
                model=model_id,
            )

        attempts = 0
        max_attempts = max(1, self.config.key_count())
        transient_retries = 0
        max_transient_retries = 2
        last_error = None

        while attempts < max_attempts:
            attempts += 1
            url = f"{self.config.base_url}/models/{model_id}:generateContent"
            payload = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": self.config.temperature},
            }
            data_bytes = json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(
                url,
                data=data_bytes,
                headers={"Content-Type": "application/json", "x-goog-api-key": active_key},
            )

            try:
                with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
                    resp_data = json.loads(resp.read().decode("utf-8"))
                    candidates = resp_data.get("candidates", [])
                    if not candidates:
                        self._last_tokens_reported = True
                        return "", 0, 0

                    text_parts = candidates[0].get("content", {}).get("parts", [])
                    out_text = "".join(part.get("text", "") for part in text_parts)

                    usage = resp_data.get("usageMetadata", {}) or {}
                    has_usage = ("promptTokenCount" in usage) or ("candidatesTokenCount" in usage)
                    self._last_tokens_reported = bool(has_usage)
                    p_tok = usage.get("promptTokenCount", len(prompt.split()))
                    c_tok = usage.get("candidatesTokenCount", len(out_text.split()))
                    return out_text, p_tok, c_tok

            except urllib.error.HTTPError as err:
                last_error = err
                if err.code in (500, 502, 503, 504) and transient_retries < max_transient_retries:
                    transient_retries += 1
                    attempts = max(0, attempts - 1)
                    time.sleep(0.8 * transient_retries)
                    continue
                if err.code in (429, 403, 401) and self.config.key_count() > 1:
                    # Rotate key and retry
                    active_key = self.config.rotate_key(failed_key=active_key)
                    continue
                else:
                    err_body = err.read().decode("utf-8", errors="replace")
                    if err.code in (401, 403):
                        raise ProviderAuthenticationError(
                            f"Gemini authentication failed (HTTP {err.code}): {SecretRedactor.redact(err_body)}",
                            provider=self.provider_name,
                            model=model_id,
                        )
                    raise ProviderExecutionError(
                        f"Gemini API returned HTTP {err.code}: {SecretRedactor.redact(err_body)}",
                        provider=self.provider_name,
                        model=model_id,
                    )
            except (TimeoutError, socket.timeout) as err:
                raise ProviderTimeoutError(
                    f"Gemini API request timed out after {timeout_seconds}s: {SecretRedactor.redact(str(err))}",
                    provider=self.provider_name,
                    model=model_id,
                )
            except urllib.error.URLError as err:
                if isinstance(err.reason, (TimeoutError, socket.timeout)):
                    raise ProviderTimeoutError(
                        f"Gemini API request timed out: {SecretRedactor.redact(str(err.reason))}",
                        provider=self.provider_name,
                        model=model_id,
                    )
                raise ProviderUnavailableError(
                    f"Gemini API endpoint unreachable: {SecretRedactor.redact(str(err.reason))}",
                    provider=self.provider_name,
                    model=model_id,
                )

        raise ProviderExecutionError(
            f"All Gemini API keys exhausted or rate-limited: {last_error}",
            provider=self.provider_name,
            model=model_id,
        )

    async def execute(self, request: ModelExecutionRequest) -> ModelExecutionResult:
        model_id = request.selected_model or self.config.model_id
        start_time = time.perf_counter()

        try:
            out_text, p_tok, c_tok = await asyncio.to_thread(
                self._execute_sync,
                request.prompt_text,
                model_id,
                request.timeout_seconds,
            )
            redacted_out = SecretRedactor.redact_credentials_only(out_text)
            duration_ms = (time.perf_counter() - start_time) * 1000.0
            reported = getattr(self, "_last_tokens_reported", True)

            return ModelExecutionResult(
                provider=self.provider_name,
                model=model_id,
                category=request.category,
                text_output=redacted_out,
                stdout=redacted_out,
                input_tokens=p_tok,
                output_tokens=c_tok,
                token_usage_origin=MetricOrigin.PROVIDER_REPORTED if reported else MetricOrigin.ESTIMATED,
                latency_ms=duration_ms,
                is_success=True,
                raw_response_metadata={"model": model_id},
            )
        except ProviderRuntimeError:
            raise
        except Exception as e:
            raise ProviderExecutionError(
                f"Unexpected error executing Gemini request: {SecretRedactor.redact(str(e))}",
                provider=self.provider_name,
                model=model_id,
            )


class DahlInferenceProviderAdapter(ProviderRuntimeAdapter):
    """Dahl Inference / OpenAI-compatible endpoint adapter supporting multi-key rotation and custom models."""

    def __init__(
        self,
        api_keys: list[str] | str | None = None,
        base_url: str = "https://api.dahl.ai/v1",
        default_model: str = "deepseek-ai/DeepSeek-V4-Flash-0731",
        provider_name: str = "dahl",
        endpoint_config: ModelEndpointConfig | None = None,
    ):
        self._provider_name = provider_name
        self._last_tokens_reported = True
        if endpoint_config:
            self.config = endpoint_config
        else:
            if isinstance(api_keys, str):
                keys = [k.strip() for k in api_keys.split(",") if k.strip()]
            else:
                keys = list(api_keys or [])
            self.config = ModelEndpointConfig(
                name=provider_name,
                provider=provider_name,
                model_id=default_model,
                base_url=base_url,
                api_keys=keys,
            )

    @property
    def provider_name(self) -> str:
        return self._provider_name

    async def check_health(self, model: str | None = None) -> ProviderHealth:
        has_keys = self.config.key_count() > 0 or self.config.base_url is not None
        return ProviderHealth(
            provider=self.provider_name,
            model=model or self.config.model_id,
            is_available=has_keys,
            reason=f"{self.provider_name} inference configured with {self.config.key_count()} key(s)" if has_keys else f"No {self.provider_name} configuration found",
        )

    def _execute_sync(self, prompt: str, model_id: str, timeout_seconds: float) -> tuple[str, int, int]:
        """Synchronous HTTP execution against OpenAI-compatible chat completions endpoint."""
        active_key = self.config.get_active_api_key()
        base = (self.config.base_url or "https://api.dahl.ai/v1").rstrip("/")
        url = f"{base}/chat/completions"

        attempts = 0
        max_attempts = max(1, self.config.key_count())
        transient_retries = 0
        max_transient_retries = 2
        last_error = None

        while attempts < max_attempts:
            attempts += 1
            payload = {
                "model": model_id,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": self.config.temperature,
                "max_tokens": self.config.max_tokens,
            }
            data_bytes = json.dumps(payload).encode("utf-8")
            headers = {"Content-Type": "application/json"}
            if active_key:
                headers["Authorization"] = f"Bearer {active_key}"
            for k, v in self.config.extra_headers.items():
                headers[k] = v

            req = urllib.request.Request(url, data=data_bytes, headers=headers)

            try:
                with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
                    resp_data = json.loads(resp.read().decode("utf-8"))
                    choices = resp_data.get("choices", [])
                    if not choices:
                        self._last_tokens_reported = True
                        return "", 0, 0

                    out_text = choices[0].get("message", {}).get("content", "")
                    usage = resp_data.get("usage", {}) or {}
                    has_usage = ("prompt_tokens" in usage) or ("completion_tokens" in usage)
                    self._last_tokens_reported = bool(has_usage)
                    p_tok = usage.get("prompt_tokens", len(prompt.split()))
                    c_tok = usage.get("completion_tokens", len(out_text.split()))
                    return out_text, p_tok, c_tok

            except urllib.error.HTTPError as err:
                last_error = err
                if err.code in (500, 502, 503, 504) and transient_retries < max_transient_retries:
                    transient_retries += 1
                    attempts = max(0, attempts - 1)
                    time.sleep(0.8 * transient_retries)
                    continue
                if err.code in (429, 403, 401) and self.config.key_count() > 1:
                    active_key = self.config.rotate_key(failed_key=active_key)
                    continue
                else:
                    err_body = err.read().decode("utf-8", errors="replace")
                    if err.code in (401, 403):
                        raise ProviderAuthenticationError(
                            f"{self.provider_name} authentication failed (HTTP {err.code}): {SecretRedactor.redact(err_body)}",
                            provider=self.provider_name,
                            model=model_id,
                        )
                    raise ProviderExecutionError(
                        f"{self.provider_name} returned HTTP {err.code}: {SecretRedactor.redact(err_body)}",
                        provider=self.provider_name,
                        model=model_id,
                    )
            except (TimeoutError, socket.timeout) as err:
                raise ProviderTimeoutError(
                    f"{self.provider_name} request timed out after {timeout_seconds}s: {err}",
                    provider=self.provider_name,
                    model=model_id,
                )
            except urllib.error.URLError as err:
                if isinstance(err.reason, (TimeoutError, socket.timeout)):
                    raise ProviderTimeoutError(
                        f"{self.provider_name} request timed out: {err.reason}",
                        provider=self.provider_name,
                        model=model_id,
                    )
                raise ProviderUnavailableError(
                    f"{self.provider_name} endpoint unreachable: {err.reason}",
                    provider=self.provider_name,
                    model=model_id,
                )

        raise ProviderExecutionError(
            f"All {self.provider_name} keys exhausted or rate-limited: {last_error}",
            provider=self.provider_name,
            model=model_id,
        )

    async def execute(self, request: ModelExecutionRequest) -> ModelExecutionResult:
        model_id = request.selected_model or self.config.model_id
        start_time = time.perf_counter()

        try:
            out_text, p_tok, c_tok = await asyncio.to_thread(
                self._execute_sync,
                request.prompt_text,
                model_id,
                request.timeout_seconds,
            )
            redacted_out = SecretRedactor.redact_credentials_only(out_text)
            duration_ms = (time.perf_counter() - start_time) * 1000.0
            reported = getattr(self, "_last_tokens_reported", True)

            return ModelExecutionResult(
                provider=self.provider_name,
                model=model_id,
                category=request.category,
                text_output=redacted_out,
                stdout=redacted_out,
                input_tokens=p_tok,
                output_tokens=c_tok,
                token_usage_origin=MetricOrigin.PROVIDER_REPORTED if reported else MetricOrigin.ESTIMATED,
                latency_ms=duration_ms,
                is_success=True,
                raw_response_metadata={"model": model_id, "endpoint": self.config.base_url},
            )
        except ProviderRuntimeError:
            raise
        except Exception as e:
            raise ProviderExecutionError(
                f"Unexpected error executing {self.provider_name} request: {SecretRedactor.redact(str(e))}",
                provider=self.provider_name,
                model=model_id,
            )


class CustomModelProviderAdapter(ProviderRuntimeAdapter):
    """Dynamic adapter capable of dispatching to any model registered in CustomModelRegistry."""

    def __init__(self, registry: CustomModelRegistry | None = None, provider_name: str = "custom"):
        self.registry = registry or GLOBAL_MODEL_REGISTRY
        self._provider_name = provider_name

    @property
    def provider_name(self) -> str:
        return self._provider_name

    async def check_health(self, model: str | None = None) -> ProviderHealth:
        if model and self.registry.has_endpoint(model):
            return ProviderHealth(provider=self.provider_name, model=model, is_available=True, reason=f"Custom model '{model}' registered")
        return ProviderHealth(
            provider=self.provider_name,
            model=model or "custom-default",
            is_available=len(self.registry.list_endpoints()) > 0,
            reason=f"{len(self.registry.list_endpoints())} custom endpoint(s) registered",
        )

    async def execute(self, request: ModelExecutionRequest) -> ModelExecutionResult:
        ep = self.registry.get_endpoint(request.selected_model) or self.registry.get_endpoint(self.provider_name)
        if not ep:
            raise ProviderUnavailableError(
                f"No custom model endpoint found for '{request.selected_model}'. Registered: {[e.name for e in self.registry.list_endpoints()]}",
                provider=self.provider_name,
                model=request.selected_model,
            )

        if ep.provider == "gemini":
            delegate = GeminiProviderAdapter(endpoint_config=ep)
        else:
            delegate = DahlInferenceProviderAdapter(endpoint_config=ep, provider_name=self.provider_name)

        return await delegate.execute(request)


class FallbackProviderAdapter(ProviderRuntimeAdapter):
    """Composite provider adapter that sequentially attempts fallback providers when primary fails."""

    def __init__(
        self,
        adapters: list[ProviderRuntimeAdapter],
        provider_name: str = "fallback",
    ):
        if not adapters:
            raise ValueError("FallbackProviderAdapter requires at least one adapter.")
        self.adapters = list(adapters)
        self._provider_name = provider_name

    @property
    def provider_name(self) -> str:
        return self._provider_name

    async def check_health(self, model: str | None = None) -> ProviderHealth:
        for adapter in self.adapters:
            health = await adapter.check_health(model)
            if health.is_available:
                return ProviderHealth(
                    provider=self.provider_name,
                    model=model or health.model,
                    is_available=True,
                    reason=f"Active tier '{adapter.provider_name}': {health.reason}",
                )
        return ProviderHealth(
            provider=self.provider_name,
            model=model or "unknown",
            is_available=False,
            reason="All fallback tiers reported unavailable",
        )

    async def execute(self, request: ModelExecutionRequest) -> ModelExecutionResult:
        errors = []
        for i, adapter in enumerate(self.adapters):
            try:
                # Adapt request to match candidate adapter provider name
                candidate_request = ModelExecutionRequest(
                    project_id=request.project_id,
                    graph_version=request.graph_version,
                    run_id=request.run_id,
                    selected_provider=adapter.provider_name,
                    selected_model=request.selected_model,
                    category=request.category,
                    prompt_text=request.prompt_text,
                    max_output_tokens=request.max_output_tokens,
                    temperature=request.temperature,
                    timeout_seconds=request.timeout_seconds,
                    task_id=request.task_id,
                    workspace_path=request.workspace_path,
                    event_callback=request.event_callback,
                    reservation_id=request.reservation_id,
                )
                return await adapter.execute(candidate_request)
            except (ProviderUnavailableError, ProviderAuthenticationError, ProviderTimeoutError, ProviderExecutionError) as err:
                errors.append(f"Tier {i+1} ({adapter.provider_name}) failed: {err}")
                continue

        raise ProviderExecutionError(
            f"All fallback tiers exhausted without successful execution:\n" + "\n".join(errors),
            provider=self.provider_name,
            model=request.selected_model,
        )
