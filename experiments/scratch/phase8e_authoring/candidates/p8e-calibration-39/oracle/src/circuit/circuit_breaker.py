"""Circuit breaker execution wrapper."""

from src.circuit.state_manager import StateManager, CircuitState
from src.circuit.canary_probe import CanaryProbe
from src.circuit.failure_window import FailureWindow


class CircuitOpenError(Exception):
    """Raised when call is attempted on an open circuit."""
    pass


class CircuitBreaker:
    """Wraps callable executions with state-managed circuit breaking."""

    def __init__(self, failure_threshold: float = 0.5, recovery_timeout: float = 2.0, window_size: float = 10.0, min_calls: int = 4):
        self.state_mgr = StateManager(
            failure_threshold=failure_threshold,
            recovery_timeout=recovery_timeout,
            window_size=window_size,
            min_calls=min_calls
        )

    def execute(self, func, *args, **kwargs):
        if not self.state_mgr.before_call():
            raise CircuitOpenError("Circuit is OPEN: request rejected")

        try:
            res = func(*args, **kwargs)
            self.state_mgr.record_success()
            return res
        except Exception:
            self.state_mgr.record_failure()
            raise

    @property
    def state(self) -> CircuitState:
        return self.state_mgr.current_state
