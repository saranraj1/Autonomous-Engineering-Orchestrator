"""Cache coordinator enforcing capacity."""
from src.cache_entry import CacheEntry
from src.lru_index import LRUIndex

class CacheCoordinator:
    def __init__(self, max_cost_bytes: int = 1000):
        self.max_cost_bytes = max_cost_bytes
        self.store = {}
        self.index = LRUIndex()

    def set(self, key: str, value: str, cost_bytes: int = 1, ttl_seconds: float = 60.0):
        # Defect: does not track cumulative cost, does not pass cost to entry
        entry = CacheEntry(key, value)
        self.store[key] = entry
        self.index.record_access(key)

    def get(self, key: str, now: float = 0.0) -> str | None:
        # Defect: does not check TTL expiration
        if key in self.store:
            self.index.record_access(key)
            return self.store[key].value
        return None
