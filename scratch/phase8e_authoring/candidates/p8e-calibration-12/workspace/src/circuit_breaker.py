"""Circuit breaker."""
class CircuitBreaker:
    def __init__(self, failure_threshold: int = 3, reset_timeout: float = 30.0):
        self.failure_threshold = failure_threshold
        self.reset_timeout = reset_timeout
        self.state = "CLOSED"
        self.consecutive_failures = 0

    def record_failure(self, now: float = 0.0):
        self.consecutive_failures += 1
        if self.consecutive_failures >= self.failure_threshold:
            self.state = "OPEN"

    def record_success(self):
        self.consecutive_failures = 0
        self.state = "CLOSED"

    def can_attempt(self, now: float = 0.0) -> bool:
        # Defect: never enters HALF_OPEN after reset_timeout
        return self.state == "CLOSED"
