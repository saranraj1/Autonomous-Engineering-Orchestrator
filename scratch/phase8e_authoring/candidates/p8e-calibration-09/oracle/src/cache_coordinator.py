"""Cache coordinator enforcing cumulative cost limits and TTL invalidation."""
from src.cache_entry import CacheEntry
from src.lru_index import LRUIndex

class CacheCoordinator:
    def __init__(self, max_cost_bytes: int = 1000):
        self.max_cost_bytes = max_cost_bytes
        self.current_cost_bytes = 0
        self.store = {}
        self.index = LRUIndex()

    def _evict_one(self):
        cand = self.index.get_eviction_candidate()
        if cand and cand in self.store:
            entry = self.store.pop(cand)
            self.index.remove(cand)
            self.current_cost_bytes -= entry.cost_bytes

    def set(self, key: str, value: str, cost_bytes: int, now: float, ttl_seconds: float = 60.0):
        if key in self.store:
            old = self.store.pop(key)
            self.index.remove(key)
            self.current_cost_bytes -= old.cost_bytes

        while self.current_cost_bytes + cost_bytes > self.max_cost_bytes and self.store:
            self._evict_one()

        if cost_bytes <= self.max_cost_bytes:
            entry = CacheEntry(key, value, cost_bytes, now, ttl_seconds)
            self.store[key] = entry
            self.index.record_access(key)
            self.current_cost_bytes += cost_bytes

    def get(self, key: str, now: float) -> str | None:
        if key not in self.store:
            return None
        entry = self.store[key]
        if entry.is_expired(now):
            self.store.pop(key)
            self.index.remove(key)
            self.current_cost_bytes -= entry.cost_bytes
            return None

        self.index.record_access(key)
        return entry.value
