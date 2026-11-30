"""Cache entry data structure."""
class CacheEntry:
    def __init__(self, key: str, value: str):
        self.key = key
        self.value = value
        # Defect: missing cost_bytes, created_at, and ttl_seconds
