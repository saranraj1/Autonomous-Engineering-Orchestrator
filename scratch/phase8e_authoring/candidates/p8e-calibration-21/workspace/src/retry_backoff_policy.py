"""Exponential retry backoff calculation."""

class RetryBackoffPolicy:
    def __init__(self, base_delay_sec: float = 1.0, max_delay_sec: float = 30.0):
        self.base_delay = base_delay_sec
        self.max_delay = max_delay_sec

    def calculate_delay(self, attempts: int) -> float:
        # Defect: returns fixed 0.0 delay
        return 0.0
