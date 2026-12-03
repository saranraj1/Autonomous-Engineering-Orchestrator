"""Circuit breaker state management and transitions."""

import time
from enum import Enum
from src.circuit.failure_window import FailureWindow
from src.circuit.canary_probe import CanaryProbe


class CircuitState(str, Enum):
    CLOSED = "CLOSED"
    OPEN = "OPEN"
    HALF_OPEN = "HALF_OPEN"


class StateManager:
    """Manages CLOSED, OPEN, and HALF_OPEN state machine transitions."""

    def __init__(self, failure_threshold: float = 0.5, recovery_timeout: float = 2.0, window_size: float = 10.0):
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.current_state = CircuitState.CLOSED
        self.window = FailureWindow(window_size_seconds=window_size)
        self.canary = CanaryProbe(max_probes=3)
        self.last_transition_time = time.time()

    def before_call(self, now: float | None = None) -> bool:
        ts = now if now is not None else time.time()
        # Defect: Never transitions from OPEN to HALF_OPEN
        if self.current_state == CircuitState.OPEN:
            return False
        return True

    def record_success(self, now: float | None = None) -> None:
        ts = now if now is not None else time.time()
        self.window.record(is_failure=False, timestamp=ts)
        # Defect: Does not notify canary in HALF_OPEN

    def record_failure(self, now: float | None = None) -> None:
        ts = now if now is not None else time.time()
        self.window.record(is_failure=True, timestamp=ts)
        # Defect: Only checks window size rather than failure rate
        if self.window.total_events() >= 5:
            self.current_state = CircuitState.OPEN
