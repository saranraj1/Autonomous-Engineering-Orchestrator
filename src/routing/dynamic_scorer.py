"""Multi-factor objective scoring engine balancing model quality, cost, latency, and health."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional

from src.economics.pricing import PricingRegistry
from src.routing.complexity import ComplexityAssessment, ComplexityTier
from src.routing.models import RiskLevel, TaskCategory
from src.routing.telemetry import ModelTelemetryTracker, CircuitState


class ModelCapabilityTier(str, Enum):
    """Model architectural capability classifications."""

    FRONTIER = "FRONTIER"        # Flagship reasoning models (Gemini Pro, Claude Sonnet, GPT-4o)
    STANDARD = "STANDARD"        # High-performance coding models (Llama-3.3-70B, Qwen-2.5-Coder-32B)
    LIGHTWEIGHT = "LIGHTWEIGHT"  # Fast, economical models (Gemini Flash, Qwen-2.5-Coder-7B)


# Canonical mapping of known models to capability tiers
KNOWN_MODEL_TIERS: Dict[str, ModelCapabilityTier] = {
    "primary-sdk": ModelCapabilityTier.FRONTIER,
    "primary-cli": ModelCapabilityTier.FRONTIER,
    "gemini-3.1-pro": ModelCapabilityTier.FRONTIER,
    "gemini-3.1-pro-preview": ModelCapabilityTier.FRONTIER,
    "gemini-2.5-pro": ModelCapabilityTier.FRONTIER,
    "gemini-1.5-pro": ModelCapabilityTier.FRONTIER,
    "claude-3-5-sonnet": ModelCapabilityTier.FRONTIER,
    "claude-3-7-sonnet": ModelCapabilityTier.FRONTIER,
    "gpt-4o": ModelCapabilityTier.FRONTIER,
    "deepseek-v4": ModelCapabilityTier.STANDARD,
    "deepseek-ai/deepseek-v4-flash-0731": ModelCapabilityTier.STANDARD,
    "minimaxai/minimax-m2.7": ModelCapabilityTier.STANDARD,
    "zai-org/glm-5.3-flash": ModelCapabilityTier.LIGHTWEIGHT,
    "dahl-code-70b": ModelCapabilityTier.STANDARD,
    "meta-llama/llama-3.3-70b-instruct": ModelCapabilityTier.STANDARD,
    "qwen2.5-coder:32b": ModelCapabilityTier.STANDARD,
    "qwen2.5-coder-32b": ModelCapabilityTier.STANDARD,
    "deepseek-ai/deepseek-coder-v2-lite-instruct": ModelCapabilityTier.STANDARD,
    "gemini-3-flash-preview": ModelCapabilityTier.LIGHTWEIGHT,
    "gemini-3.8-flash": ModelCapabilityTier.LIGHTWEIGHT,
    "gemini-1.5-flash": ModelCapabilityTier.LIGHTWEIGHT,
    "gemini-2.5-flash": ModelCapabilityTier.LIGHTWEIGHT,
    "qwen2.5-coder:7b": ModelCapabilityTier.LIGHTWEIGHT,
    "llama-3.2-3b": ModelCapabilityTier.LIGHTWEIGHT,
}


@dataclass(frozen=True)
class CandidateScore:
    """Detailed multi-factor scorecard for a candidate model."""

    provider: str
    model: str
    capability_tier: ModelCapabilityTier
    quality_score: float       # In [0.0, 1.0]
    cost_score: float          # In [0.0, 1.0], normalized price (lower price = lower cost = better)
    latency_score: float       # In [0.0, 1.0], normalized latency (lower latency = better)
    health_penalty: float      # 0.0 if healthy, -1000.0 if circuit is OPEN
    total_score: float         # Composite weighted score
    is_eligible: bool          # Hard safety filter (e.g. HIGH_RISK cannot use LIGHTWEIGHT)
    disqualification_reason: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "provider": self.provider,
            "model": self.model,
            "capability_tier": self.capability_tier.value,
            "quality_score": round(self.quality_score, 4),
            "cost_score": round(self.cost_score, 4),
            "latency_score": round(self.latency_score, 4),
            "health_penalty": self.health_penalty,
            "total_score": round(self.total_score, 4),
            "is_eligible": self.is_eligible,
            "disqualification_reason": self.disqualification_reason,
        }


class DynamicModelScorer:
    """Evaluates candidate models against multi-objective function S(m, t) = w_q*Q - w_c*C - w_l*L + H."""

    def __init__(
        self,
        pricing_registry: Optional[PricingRegistry] = None,
        weight_quality: float = 0.50,
        weight_cost: float = 0.30,
        weight_latency: float = 0.20,
    ):
        self.pricing_registry = pricing_registry or PricingRegistry()
        self.w_q = weight_quality
        self.w_c = weight_cost
        self.w_l = weight_latency

    def resolve_capability_tier(self, model: str) -> ModelCapabilityTier:
        """Determines model capability tier based on known registry or name heuristics."""
        clean_model = model.strip().lower()
        if clean_model in KNOWN_MODEL_TIERS:
            return KNOWN_MODEL_TIERS[clean_model]
        
        # Heuristic inference
        if any(kw in clean_model for kw in ("flash", "mini", "7b", "3b", "1b", "lite", "small")):
            return ModelCapabilityTier.LIGHTWEIGHT
        if any(kw in clean_model for kw in ("70b", "32b", "medium")):
            return ModelCapabilityTier.STANDARD
        return ModelCapabilityTier.FRONTIER

    def score_candidate(
        self,
        provider: str,
        model: str,
        complexity: ComplexityAssessment,
        risk_level: RiskLevel,
        telemetry: ModelTelemetryTracker,
        estimated_tokens: int = 4000,
    ) -> CandidateScore:
        """Computes comprehensive score for a candidate model given task complexity and risk."""
        tier = self.resolve_capability_tier(model)

        # 1. Hard Safety Invariant: HIGH_RISK or CRITICAL complexity MUST NOT use LIGHTWEIGHT models
        if (risk_level == RiskLevel.HIGH_RISK or complexity.tier == ComplexityTier.CRITICAL) and tier == ModelCapabilityTier.LIGHTWEIGHT:
            return CandidateScore(
                provider=provider,
                model=model,
                capability_tier=tier,
                quality_score=0.10,
                cost_score=0.01,
                latency_score=0.10,
                health_penalty=-1000.0,
                total_score=-999.0,
                is_eligible=False,
                disqualification_reason="HIGH_RISK or CRITICAL task prohibited from using LIGHTWEIGHT model",
            )

        # 2. Quality Score: Match capability tier to complexity tier and risk level
        if risk_level == RiskLevel.HIGH_RISK or complexity.tier in (ComplexityTier.CRITICAL, ComplexityTier.COMPLEX):
            quality = 1.0 if tier == ModelCapabilityTier.FRONTIER else (0.75 if tier == ModelCapabilityTier.STANDARD else 0.30)
        elif complexity.tier == ComplexityTier.STANDARD:
            quality = 0.95 if tier in (ModelCapabilityTier.FRONTIER, ModelCapabilityTier.STANDARD) else 0.70
        else:  # TRIVIAL complexity
            # For trivial tasks, any tier suffices; standard/lightweight get full quality credit
            quality = 0.90 if tier == ModelCapabilityTier.LIGHTWEIGHT else 1.0

        # 3. Cost Score: Estimated cost normalized to [0.0, 1.0]
        try:
            schedule = self.pricing_registry.get_schedule(provider, model)
            cost_usd = schedule.calculate_cost(
                input_tokens=int(estimated_tokens * 0.75),
                output_tokens=int(estimated_tokens * 0.25),
            )
        except Exception:
            if tier == ModelCapabilityTier.FRONTIER:
                cost_usd = (estimated_tokens / 1000.0) * 0.008
            elif tier == ModelCapabilityTier.STANDARD:
                cost_usd = (estimated_tokens / 1000.0) * 0.002
            else:
                cost_usd = (estimated_tokens / 1000.0) * 0.0002
        # Normalize: $0.05 is 1.0 (expensive), $0.0001 is near 0.0 (cheap)
        norm_cost = min(1.0, max(0.0, cost_usd / 0.05))

        # 4. Latency Score: Normalized EWMA latency
        health = telemetry.get_health(provider, model)
        m_metrics = telemetry._metrics.get(f"{provider.lower()}:{model.lower()}")
        raw_latency = m_metrics.ewma_latency_ms if m_metrics else 1000.0
        # Normalize: 10,000ms is 1.0 (slow), 100ms is 0.01 (fast)
        norm_latency = min(1.0, max(0.01, raw_latency / 5000.0))

        # 5. Circuit Breaker / Health penalty
        health_penalty = 0.0 if health.is_available else -1000.0

        # Composite score
        total_score = (self.w_q * quality) - (self.w_c * norm_cost) - (self.w_l * norm_latency) + health_penalty

        return CandidateScore(
            provider=provider,
            model=model,
            capability_tier=tier,
            quality_score=quality,
            cost_score=norm_cost,
            latency_score=norm_latency,
            health_penalty=health_penalty,
            total_score=total_score,
            is_eligible=health.is_available,
            disqualification_reason="" if health.is_available else health.reason,
        )
