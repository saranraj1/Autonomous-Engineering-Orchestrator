"""Cache entry model with TTL timestamp expiration."""

class CacheEntry:
    def __init__(self, key: str, value: str, created_epoch: float, ttl_seconds: float):
        self.key = key
        self.value = value
        self.created_epoch = created_epoch
        self.ttl_seconds = ttl_seconds

    def is_expired(self, now: float) -> bool:
        return now >= (self.created_epoch + self.ttl_seconds)
