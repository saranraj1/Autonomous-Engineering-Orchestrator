"""Custom model registry and endpoint configuration supporting multi-key rotation and arbitrary inference providers."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import logging
import os
import threading
from typing import Any, Dict, List, Optional
from src.diagnostics.redaction import SecretRedactor

logger = logging.getLogger(__name__)


@dataclass
class ModelEndpointConfig:
    """Configuration for a specific model endpoint supporting multiple API keys."""

    name: str
    provider: str  # "gemini", "dahl", "openai_compatible", "ollama", "antigravity", "custom"
    model_id: str
    base_url: Optional[str] = None
    api_keys: List[str] = field(default_factory=list)
    temperature: float = 0.2
    max_tokens: int = 4096
    timeout_seconds: float = 60.0
    extra_headers: Dict[str, str] = field(default_factory=dict)
    _active_key_index: int = 0
    _lock: threading.RLock = field(default_factory=threading.RLock, repr=False)

    def get_active_api_key(self) -> Optional[str]:
        """Returns the currently active API key, or None if no keys configured."""
        with self._lock:
            if not self.api_keys:
                return None
            return self.api_keys[self._active_key_index % len(self.api_keys)]

    def rotate_key(self, failed_key: Optional[str] = None) -> Optional[str]:
        """Rotates to the next available API key in the pool upon rate limit or exhaustion."""
        with self._lock:
            if not self.api_keys:
                return None
            if len(self.api_keys) == 1:
                return self.api_keys[0]

            current = self.api_keys[self._active_key_index % len(self.api_keys)]
            if failed_key is None or failed_key == current:
                self._active_key_index = (self._active_key_index + 1) % len(self.api_keys)

            return self.api_keys[self._active_key_index % len(self.api_keys)]

    def key_count(self) -> int:
        return len(self.api_keys)


class CustomModelRegistry:
    """Thread-safe registry managing custom model endpoints and multi-provider credentials."""

    def __init__(self) -> None:
        self._endpoints: Dict[str, ModelEndpointConfig] = {}
        self._lock = threading.RLock()

    def register_endpoint(self, config: ModelEndpointConfig) -> None:
        """Registers or replaces a model endpoint configuration."""
        with self._lock:
            self._endpoints[config.name] = config

    def get_endpoint(self, name: str) -> Optional[ModelEndpointConfig]:
        """Retrieves a model endpoint configuration by name."""
        with self._lock:
            return self._endpoints.get(name)

    def has_endpoint(self, name: str) -> bool:
        with self._lock:
            return name in self._endpoints

    def list_endpoints(self) -> List[ModelEndpointConfig]:
        """Returns a snapshot of all registered model endpoint configurations."""
        with self._lock:
            return list(self._endpoints.values())

    def load_from_environment(self) -> None:
        """Scans environment variables and registers standard and custom inference endpoints."""
        # 1. Google Gemini (single key or comma-separated list of keys)
        gemini_keys_raw = os.environ.get("GEMINI_API_KEYS") or os.environ.get("GEMINI_API_KEY") or ""
        gemini_keys = [k.strip() for k in gemini_keys_raw.split(",") if k.strip()]
        gemini_model = os.environ.get("GEMINI_MODEL", "gemini-3.1-pro-preview")
        if gemini_keys:
            self.register_endpoint(
                ModelEndpointConfig(
                    name="gemini",
                    provider="gemini",
                    model_id=gemini_model,
                    api_keys=gemini_keys,
                    base_url="https://generativelanguage.googleapis.com/v1beta",
                )
            )
            # Register specific model aliases
            self.register_endpoint(
                ModelEndpointConfig(
                    name=gemini_model,
                    provider="gemini",
                    model_id=gemini_model,
                    api_keys=gemini_keys,
                    base_url="https://generativelanguage.googleapis.com/v1beta",
                )
            )

        # 2. Dahl Inference (OpenAI-compatible high-performance inference)
        dahl_keys_raw = os.environ.get("DAHL_API_KEYS") or os.environ.get("DAHL_API_KEY") or ""
        dahl_keys = [k.strip() for k in dahl_keys_raw.split(",") if k.strip()]
        dahl_base_url = os.environ.get("DAHL_BASE_URL", "https://api.dahl.ai/v1")
        dahl_model = os.environ.get("DAHL_MODEL", "deepseek-ai/DeepSeek-V4-Flash-0731")
        if dahl_keys or os.environ.get("DAHL_BASE_URL"):
            self.register_endpoint(
                ModelEndpointConfig(
                    name="dahl",
                    provider="dahl",
                    model_id=dahl_model,
                    base_url=dahl_base_url,
                    api_keys=dahl_keys,
                )
            )
            self.register_endpoint(
                ModelEndpointConfig(
                    name=dahl_model,
                    provider="dahl",
                    model_id=dahl_model,
                    base_url=dahl_base_url,
                    api_keys=dahl_keys,
                )
            )

        # 3. Generic Custom Model Configuration
        custom_name = os.environ.get("CUSTOM_MODEL_NAME")
        custom_base_url = os.environ.get("CUSTOM_MODEL_BASE_URL")
        custom_key_raw = os.environ.get("CUSTOM_MODEL_API_KEYS") or os.environ.get("CUSTOM_MODEL_API_KEY") or ""
        custom_keys = [k.strip() for k in custom_key_raw.split(",") if k.strip()]
        custom_provider = os.environ.get("CUSTOM_MODEL_PROVIDER", "openai_compatible")
        if custom_name:
            self.register_endpoint(
                ModelEndpointConfig(
                    name=custom_name,
                    provider=custom_provider,
                    model_id=custom_name,
                    base_url=custom_base_url,
                    api_keys=custom_keys,
                )
            )

        # 4. Local Ollama Endpoint
        ollama_base_url = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
        ollama_model = os.environ.get("OLLAMA_MODEL", "qwen2.5-coder:7b")
        self.register_endpoint(
            ModelEndpointConfig(
                name="ollama",
                provider="ollama",
                model_id=ollama_model,
                base_url=ollama_base_url,
                api_keys=[],
            )
        )

        # 5. Optional JSON config file or environment variable
        def _register_from_parsed_payload(payload: Any) -> None:
            if isinstance(payload, dict) and isinstance(payload.get("endpoints"), dict):
                for ep_name, ep_cfg in payload["endpoints"].items():
                    if not isinstance(ep_cfg, dict):
                        continue
                    keys = ep_cfg.get("api_keys") or ([] if not ep_cfg.get("api_key") else [ep_cfg["api_key"]])
                    if isinstance(keys, str):
                        keys = [k.strip() for k in keys.split(",") if k.strip()]
                    model_id = ep_cfg.get("model_id") or ep_cfg.get("default_model") or ep_name
                    ep = ModelEndpointConfig(
                        name=str(ep_cfg.get("name", ep_name)),
                        provider=str(ep_cfg.get("provider") or ep_cfg.get("provider_name") or "openai_compatible"),
                        model_id=str(model_id),
                        base_url=ep_cfg.get("base_url"),
                        api_keys=list(keys),
                        temperature=float(ep_cfg.get("temperature", 0.2)),
                        max_tokens=int(ep_cfg.get("max_tokens", 4096)),
                    )
                    self.register_endpoint(ep)
                return

            items = payload.get("models", payload) if isinstance(payload, dict) else payload
            if isinstance(items, list):
                for item in items:
                    if not isinstance(item, dict) or "name" not in item:
                        continue
                    keys = item.get("api_keys") or ([] if not item.get("api_key") else [item["api_key"]])
                    if isinstance(keys, str):
                        keys = [k.strip() for k in keys.split(",") if k.strip()]
                    ep = ModelEndpointConfig(
                        name=item["name"],
                        provider=item.get("provider") or item.get("provider_name") or "openai_compatible",
                        model_id=item.get("model_id") or item.get("default_model") or item["name"],
                        base_url=item.get("base_url"),
                        api_keys=list(keys),
                        temperature=float(item.get("temperature", 0.2)),
                        max_tokens=int(item.get("max_tokens", 4096)),
                    )
                    self.register_endpoint(ep)

        custom_json = os.environ.get("AEO_CUSTOM_MODELS")
        if custom_json:
            try:
                _register_from_parsed_payload(json.loads(custom_json))
            except Exception as err:
                logger.warning("Failed to parse AEO_CUSTOM_MODELS JSON: %s", err)

        config_path = os.environ.get("AEO_MODELS_CONFIG") or ("models.json" if os.path.exists("models.json") else None)
        if config_path and os.path.exists(config_path):
            try:
                with open(config_path, "r", encoding="utf-8") as f:
                    _register_from_parsed_payload(json.load(f))
            except Exception as err:
                logger.warning("Failed to load models config from '%s': %s", config_path, err)


# Global singleton registry
GLOBAL_MODEL_REGISTRY = CustomModelRegistry()
GLOBAL_MODEL_REGISTRY.load_from_environment()
