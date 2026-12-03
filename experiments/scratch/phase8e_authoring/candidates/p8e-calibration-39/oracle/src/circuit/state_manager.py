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

    def __init__(self, failure_threshold: float = 0.5, recovery_timeout: float = 2.0, window_size: float = 10.0, min_calls: int = 4):
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.min_calls = min_calls
        self.current_state = CircuitState.CLOSED
        self.window = FailureWindow(window_size_seconds=window_size)
        self.canary = CanaryProbe(max_probes=3, success_threshold=2)
        self.last_transition_time = time.time()

    def before_call(self, now: float | None = None) -> bool:
        ts = now if now is not None else time.time()
        if self.current_state == CircuitState.OPEN:
            if ts - self.last_transition_time >= self.recovery_timeout:
                self.current_state = CircuitState.HALF_OPEN
                self.last_transition_time = ts
                self.canary.reset()
                return self.canary.can_probe()
            return False

        if self.current_state == CircuitState.HALF_OPEN:
            return self.canary.can_probe()

        return True

    def record_success(self, now: float | None = None) -> None:
        ts = now if now is not None else time.time()
        if self.current_state == CircuitState.HALF_OPEN:
            recovered = self.canary.record_success()
            if recovered:
                self.current_state = CircuitState.CLOSED
                self.last_transition_time = ts
                self.window.clear()
        else:
            self.window.record(is_failure=False, timestamp=ts)

    def record_failure(self, now: float | None = None) -> None:
        ts = now if now is not None else time.time()
        if self.current_state == CircuitState.HALF_OPEN:
            # Immediate trip back to OPEN on probe failure
            self.current_state = CircuitState.OPEN
            self.last_transition_time = ts
            self.canary.record_failure()
        else:
            self.window.record(is_failure=True, timestamp=ts)
            if self.window.total_events(ts) >= self.min_calls:
                rate = self.window.failure_rate(ts)
                if rate >= self.failure_threshold:
                    self.current_state = CircuitState.OPEN
                    self.last_transition_time = ts
