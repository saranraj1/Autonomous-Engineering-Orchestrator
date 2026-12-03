"""Exponential retry backoff calculation."""

class RetryBackoffPolicy:
    def __init__(self, base_delay_sec: float = 1.0, max_delay_sec: float = 30.0):
        self.base_delay = base_delay_sec
        self.max_delay = max_delay_sec

    def calculate_delay(self, attempts: int) -> float:
        delay = self.base_delay * (2 ** max(0, attempts - 1))
        return min(self.max_delay, delay)
