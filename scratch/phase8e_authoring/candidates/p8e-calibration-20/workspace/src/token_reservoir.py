"""Token reservoir tracking burst capacity."""

class TokenReservoir:
    def __init__(self, capacity: int, refill_rate_per_sec: float):
        self.capacity = capacity
        self.refill_rate = refill_rate_per_sec
        self.tokens = capacity
        self.last_update = 0.0

    def update_and_get_tokens(self, now: float) -> int:
        # Defect: never replenishes tokens based on elapsed time
        return self.tokens

    def consume_token(self) -> bool:
        if self.tokens > 0:
            self.tokens -= 1
            return True
        return False
