"""Immutable versioned pricing registry for model providers and models."""

from src.economics.models import PricingSchedule, UnboundedPricingError


class PricingRegistry:
    """Authoritative registry mapping (provider, model, version) to immutable PricingSchedules."""

    DEFAULT_VERSION = "2026.08.19-v1"

    def __init__(self, default_version: str = DEFAULT_VERSION) -> None:
        self.default_version = default_version
        # Map: (provider.lower(), model.lower(), version) -> PricingSchedule
        self._schedules: dict[tuple[str, str, str], PricingSchedule] = {}
        self._load_canonical_defaults()

    def _load_canonical_defaults(self) -> None:
        """Loads canonical baseline pricing schedules."""
        canonical = [
            # Antigravity Primary SDK / CLI Runtime
            PricingSchedule(
                version=self.DEFAULT_VERSION,
                provider="antigravity",
                model="primary-sdk",
                input_cost_per_1k_tokens=0.003,
                output_cost_per_1k_tokens=0.015,
                base_request_cost=0.0,
            ),
            PricingSchedule(
                version=self.DEFAULT_VERSION,
                provider="antigravity",
                model="primary-cli",
                input_cost_per_1k_tokens=0.003,
                output_cost_per_1k_tokens=0.015,
                base_request_cost=0.0,
            ),
            # Native CLI Subscriptions ($0 marginal API cost)
            PricingSchedule(
                version=self.DEFAULT_VERSION,
                provider="agy-cli",
                model="agy-subscription",
                input_cost_per_1k_tokens=0.0,
                output_cost_per_1k_tokens=0.0,
                base_request_cost=0.0,
            ),
            PricingSchedule(
                version=self.DEFAULT_VERSION,
                provider="agy-cli",
                model="default",
                input_cost_per_1k_tokens=0.0,
                output_cost_per_1k_tokens=0.0,
                base_request_cost=0.0,
            ),
            PricingSchedule(
                version=self.DEFAULT_VERSION,
                provider="gemini-cli",
                model="gemini-cli-subscription",
                input_cost_per_1k_tokens=0.0,
                output_cost_per_1k_tokens=0.0,
                base_request_cost=0.0,
            ),
            PricingSchedule(
                version=self.DEFAULT_VERSION,
                provider="gemini-cli",
                model="default",
                input_cost_per_1k_tokens=0.0,
                output_cost_per_1k_tokens=0.0,
                base_request_cost=0.0,
            ),
            # Gemini models
            PricingSchedule(
                version=self.DEFAULT_VERSION,
                provider="google",
                model="gemini-1.5-pro",
                input_cost_per_1k_tokens=0.0035,
                output_cost_per_1k_tokens=0.0105,
                base_request_cost=0.0,
            ),
            PricingSchedule(
                version=self.DEFAULT_VERSION,
                provider="google",
                model="gemini-1.5-flash",
                input_cost_per_1k_tokens=0.000075,
                output_cost_per_1k_tokens=0.0003,
                base_request_cost=0.0,
            ),
            PricingSchedule(
                version=self.DEFAULT_VERSION,
                provider="google",
                model="gemini-2.5-pro",
                input_cost_per_1k_tokens=0.0035,
                output_cost_per_1k_tokens=0.0105,
                base_request_cost=0.0,
            ),
            PricingSchedule(
                version=self.DEFAULT_VERSION,
                provider="google",
                model="gemini-2.5-flash",
                input_cost_per_1k_tokens=0.000075,
                output_cost_per_1k_tokens=0.0003,
                base_request_cost=0.0,
            ),
            # Gemini provider alias (matches GeminiProviderAdapter.provider_name == "gemini")
            PricingSchedule(
                version=self.DEFAULT_VERSION,
                provider="gemini",
                model="gemini-1.5-pro",
                input_cost_per_1k_tokens=0.0035,
                output_cost_per_1k_tokens=0.0105,
                base_request_cost=0.0,
            ),
            PricingSchedule(
                version=self.DEFAULT_VERSION,
                provider="gemini",
                model="gemini-1.5-flash",
                input_cost_per_1k_tokens=0.000075,
                output_cost_per_1k_tokens=0.0003,
                base_request_cost=0.0,
            ),
            PricingSchedule(
                version=self.DEFAULT_VERSION,
                provider="gemini",
                model="gemini-2.5-pro",
                input_cost_per_1k_tokens=0.0035,
                output_cost_per_1k_tokens=0.0105,
                base_request_cost=0.0,
            ),
            PricingSchedule(
                version=self.DEFAULT_VERSION,
                provider="gemini",
                model="gemini-2.5-flash",
                input_cost_per_1k_tokens=0.000075,
                output_cost_per_1k_tokens=0.0003,
                base_request_cost=0.0,
            ),
            PricingSchedule(
                version=self.DEFAULT_VERSION,
                provider="gemini",
                model="gemini-3.1-pro",
                input_cost_per_1k_tokens=0.0035,
                output_cost_per_1k_tokens=0.0105,
                base_request_cost=0.0,
            ),
            PricingSchedule(
                version=self.DEFAULT_VERSION,
                provider="gemini",
                model="gemini-3.1-pro-preview",
                input_cost_per_1k_tokens=0.0035,
                output_cost_per_1k_tokens=0.0105,
                base_request_cost=0.0,
            ),
            PricingSchedule(
                version=self.DEFAULT_VERSION,
                provider="gemini",
                model="gemini-3-flash-preview",
                input_cost_per_1k_tokens=0.00015,
                output_cost_per_1k_tokens=0.0006,
                base_request_cost=0.0,
            ),
            PricingSchedule(
                version=self.DEFAULT_VERSION,
                provider="gemini",
                model="gemini-3.1-flash-lite-preview",
                input_cost_per_1k_tokens=0.000075,
                output_cost_per_1k_tokens=0.0003,
                base_request_cost=0.0,
            ),
            PricingSchedule(
                version=self.DEFAULT_VERSION,
                provider="gemini",
                model="gemini-flash-lite-latest",
                input_cost_per_1k_tokens=0.000075,
                output_cost_per_1k_tokens=0.0003,
                base_request_cost=0.0,
            ),
            PricingSchedule(
                version=self.DEFAULT_VERSION,
                provider="gemini",
                model="gemini-3.8-flash",
                input_cost_per_1k_tokens=0.00015,
                output_cost_per_1k_tokens=0.0006,
                base_request_cost=0.0,
            ),
            PricingSchedule(
                version=self.DEFAULT_VERSION,
                provider="gemini",
                model="default",
                input_cost_per_1k_tokens=0.0035,
                output_cost_per_1k_tokens=0.0105,
                base_request_cost=0.0,
            ),
            PricingSchedule(
                version=self.DEFAULT_VERSION,
                provider="dahl",
                model="meta-llama/llama-3.3-70b-instruct",
                input_cost_per_1k_tokens=0.0008,
                output_cost_per_1k_tokens=0.0016,
                base_request_cost=0.0,
            ),
            PricingSchedule(
                version=self.DEFAULT_VERSION,
                provider="dahl",
                model="dahl-code-70b",
                input_cost_per_1k_tokens=0.0008,
                output_cost_per_1k_tokens=0.0016,
                base_request_cost=0.0,
            ),
            PricingSchedule(
                version=self.DEFAULT_VERSION,
                provider="dahl",
                model="deepseek-ai/DeepSeek-V4-Flash-0731",
                input_cost_per_1k_tokens=0.0004,
                output_cost_per_1k_tokens=0.0012,
                base_request_cost=0.0,
            ),
            PricingSchedule(
                version=self.DEFAULT_VERSION,
                provider="dahl",
                model="MiniMaxAI/MiniMax-M2.7",
                input_cost_per_1k_tokens=0.0008,
                output_cost_per_1k_tokens=0.0016,
                base_request_cost=0.0,
            ),
            PricingSchedule(
                version=self.DEFAULT_VERSION,
                provider="dahl",
                model="zai-org/GLM-5.3-Flash",
                input_cost_per_1k_tokens=0.0004,
                output_cost_per_1k_tokens=0.0012,
                base_request_cost=0.0,
            ),
            PricingSchedule(
                version=self.DEFAULT_VERSION,
                provider="dahl",
                model="DeepSeek-V4",
                input_cost_per_1k_tokens=0.0008,
                output_cost_per_1k_tokens=0.0016,
                base_request_cost=0.0,
            ),
            PricingSchedule(
                version=self.DEFAULT_VERSION,
                provider="dahl",
                model="default",
                input_cost_per_1k_tokens=0.001,
                output_cost_per_1k_tokens=0.002,
                base_request_cost=0.0,
            ),
            # Anthropic Claude models
            PricingSchedule(
                version=self.DEFAULT_VERSION,
                provider="anthropic",
                model="claude-3-5-sonnet",
                input_cost_per_1k_tokens=0.003,
                output_cost_per_1k_tokens=0.015,
                base_request_cost=0.0,
            ),
            PricingSchedule(
                version=self.DEFAULT_VERSION,
                provider="anthropic",
                model="claude-3-5-haiku",
                input_cost_per_1k_tokens=0.001,
                output_cost_per_1k_tokens=0.005,
                base_request_cost=0.0,
            ),
            # Local Ollama models (0 USD marginal cloud cost)
            PricingSchedule(
                version=self.DEFAULT_VERSION,
                provider="ollama",
                model="qwen2.5-coder:7b",
                input_cost_per_1k_tokens=0.0,
                output_cost_per_1k_tokens=0.0,
                base_request_cost=0.0,
            ),
            PricingSchedule(
                version=self.DEFAULT_VERSION,
                provider="ollama",
                model="llama3.1:8b",
                input_cost_per_1k_tokens=0.0,
                output_cost_per_1k_tokens=0.0,
                base_request_cost=0.0,
            ),
            PricingSchedule(
                version=self.DEFAULT_VERSION,
                provider="ollama",
                model="default",
                input_cost_per_1k_tokens=0.0,
                output_cost_per_1k_tokens=0.0,
                base_request_cost=0.0,
            ),
            # Mock Provider for unit testing
            PricingSchedule(
                version=self.DEFAULT_VERSION,
                provider="mock",
                model="test-model",
                input_cost_per_1k_tokens=0.001,
                output_cost_per_1k_tokens=0.002,
                base_request_cost=0.0001,
            ),
            PricingSchedule(
                version=self.DEFAULT_VERSION,
                provider="mock",
                model="zero-cost-model",
                input_cost_per_1k_tokens=0.0,
                output_cost_per_1k_tokens=0.0,
                base_request_cost=0.0,
            ),
        ]
        for s in canonical:
            self.register_schedule(s)

    def register_schedule(self, schedule: PricingSchedule) -> None:
        """Registers an immutable pricing schedule. Fails closed on invalid pricing parameters."""
        if schedule.input_cost_per_1k_tokens < 0 or schedule.output_cost_per_1k_tokens < 0 or schedule.base_request_cost < 0:
            raise UnboundedPricingError(f"Pricing rates must be non-negative: {schedule}")
        if not schedule.version or not schedule.provider or not schedule.model:
            raise UnboundedPricingError("Schedule must specify version, provider, and model.")

        key = (schedule.provider.lower(), schedule.model.lower(), schedule.version)
        self._schedules[key] = schedule

    def get_schedule(
        self, provider: str, model: str, version: str | None = None
    ) -> PricingSchedule:
        """Retrieves exact pricing schedule for a provider and model. Fails closed if missing."""
        ver = version or self.default_version
        key = (provider.lower(), model.lower(), ver)

        if key in self._schedules:
            return self._schedules[key]

        # Fallback to provider default if model name is wildcarded or default
        fallback_key = (provider.lower(), "default", ver)
        if fallback_key in self._schedules:
            return self._schedules[fallback_key]

        raise UnboundedPricingError(
            f"No bounded pricing schedule found for provider='{provider}', model='{model}', version='{ver}'."
        )

    def list_schedules(self, version: str | None = None) -> list[PricingSchedule]:
        """Lists all registered schedules matching the version."""
        ver = version or self.default_version
        return [s for (p, m, v), s in self._schedules.items() if v == ver]
