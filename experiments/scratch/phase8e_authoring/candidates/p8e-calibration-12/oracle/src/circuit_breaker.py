"""Three-state circuit breaker with HALF_OPEN canary trial."""
class CircuitBreaker:
    CLOSED = "CLOSED"
    OPEN = "OPEN"
    HALF_OPEN = "HALF_OPEN"

    def __init__(self, failure_threshold: int = 3, reset_timeout: float = 30.0):
        self.failure_threshold = failure_threshold
        self.reset_timeout = reset_timeout
        self.state = self.CLOSED
        self.consecutive_failures = 0
        self.last_state_change = 0.0

    def record_failure(self, now: float):
        self.consecutive_failures += 1
        if self.state in (self.CLOSED, self.HALF_OPEN) and self.consecutive_failures >= self.failure_threshold:
            self.state = self.OPEN
            self.last_state_change = now

    def record_success(self):
        self.consecutive_failures = 0
        self.state = self.CLOSED

    def can_attempt(self, now: float) -> bool:
        if self.state == self.CLOSED:
            return True
        if self.state == self.OPEN:
            if (now - self.last_state_change) >= self.reset_timeout:
                self.state = self.HALF_OPEN
                self.last_state_change = now
                return True
            return False
        if self.state == self.HALF_OPEN:
            return True
        return False
