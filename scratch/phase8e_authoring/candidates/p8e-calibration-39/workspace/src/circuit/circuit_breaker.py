"""Circuit breaker execution wrapper."""

from src.circuit.state_manager import StateManager, CircuitState
from src.circuit.canary_probe import CanaryProbe
from src.circuit.failure_window import FailureWindow


class CircuitOpenError(Exception):
    """Raised when call is attempted on an open circuit."""
    pass


class CircuitBreaker:
    """Wraps callable executions with state-managed circuit breaking."""

    def __init__(self, failure_threshold: float = 0.5, recovery_timeout: float = 2.0, window_size: float = 10.0):
        self.state_mgr = StateManager(failure_threshold=failure_threshold, recovery_timeout=recovery_timeout, window_size=window_size)

    def execute(self, func, *args, **kwargs):
        # Defect: Does not check circuit state before executing function
        try:
            res = func(*args, **kwargs)
            self.state_mgr.record_success()
            return res
        except Exception as e:
            # Defect: Swallows error and does not re-raise
            self.state_mgr.record_failure()
            return None

    @property
    def state(self) -> CircuitState:
        return self.state_mgr.current_state
