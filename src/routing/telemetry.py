"""Real-time model invocation telemetry, rolling EWMA latency, and adaptive circuit breakers."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import threading
import time
from typing import Any, Dict, Optional

from src.routing.models import ProviderHealth, TaskCategory


class CircuitState(str, Enum):
    """Adaptive circuit breaker state machine for model endpoints."""

    CLOSED = "CLOSED"          # Normal operation: Healthy and serving traffic
    OPEN = "OPEN"              # Tripped: Rejecting traffic / redirecting to fallback due to errors/rate-limits
    HALF_OPEN = "HALF_OPEN"    # Probing: Testing trial requests after cooldown window expires


@dataclass
class ModelEndpointMetrics:
    """Live runtime telemetry and health metrics for a specific model endpoint."""

    provider: str
    model: str
    call_count: int = 0
    success_count: int = 0
    error_count: int = 0
    rate_limit_count: int = 0
    consecutive_rate_limits: int = 0
    ewma_latency_ms: float = 0.0
    last_latency_ms: float = 0.0
    last_called_timestamp: float = 0.0
    last_error_timestamp: float = 0.0
    last_error_message: str = ""
    circuit_state: CircuitState = CircuitState.CLOSED
    circuit_opened_at: Optional[float] = None
    cooldown_seconds: float = 60.0
    rate_limit_trip_threshold: int = 3
    error_rate_trip_threshold: float = 0.50

    @property
    def key(self) -> str:
        return f"{self.provider.lower()}:{self.model.lower()}"

    @property
    def success_rate(self) -> float:
        if self.call_count == 0:
            return 1.0
        return self.success_count / self.call_count

    def update_circuit_state(self, now: Optional[float] = None) -> CircuitState:
        """Evaluates circuit transitions between CLOSED, OPEN, and HALF_OPEN."""
        current_time = now if now is not None else time.monotonic()
        if self.circuit_state == CircuitState.OPEN:
            if self.circuit_opened_at and (current_time - self.circuit_opened_at >= self.cooldown_seconds):
                self.circuit_state = CircuitState.HALF_OPEN
        return self.circuit_state


class ModelTelemetryTracker:
    """Thread-safe telemetry registry tracking endpoint health, EWMA latencies, and circuit breakers."""

    def __init__(self, ewma_alpha: float = 0.20):
        self.ewma_alpha = ewma_alpha
        self._metrics: Dict[str, ModelEndpointMetrics] = {}
        self._lock = threading.RLock()

    def _get_or_create(self, provider: str, model: str) -> ModelEndpointMetrics:
        key = f"{provider.lower()}:{model.lower()}"
        if key not in self._metrics:
            self._metrics[key] = ModelEndpointMetrics(provider=provider, model=model)
        return self._metrics[key]

    def record_success(self, provider: str, model: str, latency_ms: float) -> None:
        """Records a successful invocation, updating rolling latency and resetting circuit breaker."""
        with self._lock:
            m = self._get_or_create(provider, model)
            m.call_count += 1
            m.success_count += 1
            m.consecutive_rate_limits = 0
            m.last_latency_ms = latency_ms
            m.last_called_timestamp = time.monotonic()

            # Update Exponentially Weighted Moving Average (EWMA) latency
            if m.ewma_latency_ms == 0.0:
                m.ewma_latency_ms = latency_ms
            else:
                m.ewma_latency_ms = (self.ewma_alpha * latency_ms) + ((1.0 - self.ewma_alpha) * m.ewma_latency_ms)

            # Recovery from HALF_OPEN to CLOSED
            if m.circuit_state == CircuitState.HALF_OPEN:
                m.circuit_state = CircuitState.CLOSED
                m.circuit_opened_at = None

    def record_failure(
        self,
        provider: str,
        model: str,
        is_rate_limit: bool = False,
        error_message: str = "",
        latency_ms: float = 0.0,
    ) -> None:
        """Records an execution failure or rate-limit trip, triggering circuit breaker when thresholds exceeded."""
        with self._lock:
            m = self._get_or_create(provider, model)
            now = time.monotonic()
            m.call_count += 1
            m.error_count += 1
            m.last_error_timestamp = now
            m.last_error_message = error_message
            if latency_ms > 0:
                m.last_latency_ms = latency_ms

            if is_rate_limit:
                m.rate_limit_count += 1
                m.consecutive_rate_limits += 1
                if m.consecutive_rate_limits >= m.rate_limit_trip_threshold:
                    m.circuit_state = CircuitState.OPEN
                    m.circuit_opened_at = now
            else:
                if m.call_count >= 5 and (m.error_count / m.call_count) >= m.error_rate_trip_threshold:
                    m.circuit_state = CircuitState.OPEN
                    m.circuit_opened_at = now

    def is_available(self, provider: str, model: str) -> bool:
        """Returns True if the circuit is CLOSED or HALF_OPEN (ready to probe)."""
        with self._lock:
            m = self._get_or_create(provider, model)
            current_state = m.update_circuit_state()
            return current_state != CircuitState.OPEN

    def get_health(self, provider: str, model: str) -> ProviderHealth:
        """Constructs a ProviderHealth descriptor based on live telemetry."""
        with self._lock:
            m = self._get_or_create(provider, model)
            state = m.update_circuit_state()
            is_avail = (state != CircuitState.OPEN)
            reason = "Healthy" if is_avail else f"Circuit breaker OPEN ({m.consecutive_rate_limits} rate limits, last error: {m.last_error_message})"
            return ProviderHealth(
                provider=provider,
                model=model,
                is_available=is_avail,
                reason=reason,
            )

    def get_metrics_snapshot(self) -> Dict[str, Dict[str, Any]]:
        """Returns a serializable dictionary snapshot of all tracked endpoints."""
        with self._lock:
            snapshot = {}
            for k, m in self._metrics.items():
                state = m.update_circuit_state()
                snapshot[k] = {
                    "provider": m.provider,
                    "model": m.model,
                    "calls": m.call_count,
                    "success_rate": round(m.success_rate, 4),
                    "ewma_latency_ms": round(m.ewma_latency_ms, 2),
                    "circuit_state": state.value,
                    "consecutive_rate_limits": m.consecutive_rate_limits,
                }
            return snapshot
