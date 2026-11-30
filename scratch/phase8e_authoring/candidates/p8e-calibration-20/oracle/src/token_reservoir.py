"""Token reservoir tracking burst capacity."""

class TokenReservoir:
    def __init__(self, capacity: int, refill_rate_per_sec: float):
        self.capacity = capacity
        self.refill_rate = refill_rate_per_sec
        self.tokens = float(capacity)
        self.last_update = 0.0

    def update_and_get_tokens(self, now: float) -> float:
        if self.last_update > 0.0:
            elapsed = now - self.last_update
            if elapsed > 0:
                self.tokens = min(float(self.capacity), self.tokens + elapsed * self.refill_rate)
        self.last_update = now
        return self.tokens

    def consume_token(self, now: float) -> bool:
        self.update_and_get_tokens(now)
        if self.tokens >= 1.0:
            self.tokens -= 1.0
            return True
        return False
