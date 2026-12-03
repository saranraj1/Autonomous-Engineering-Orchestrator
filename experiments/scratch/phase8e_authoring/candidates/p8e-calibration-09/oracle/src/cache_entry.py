"""Cache entry with byte cost and TTL expiration."""
class CacheEntry:
    def __init__(self, key: str, value: str, cost_bytes: int, created_at: float, ttl_seconds: float):
        self.key = key
        self.value = value
        self.cost_bytes = cost_bytes
        self.created_at = created_at
        self.ttl_seconds = ttl_seconds

    def is_expired(self, now: float) -> bool:
        return (now - self.created_at) >= self.ttl_seconds
