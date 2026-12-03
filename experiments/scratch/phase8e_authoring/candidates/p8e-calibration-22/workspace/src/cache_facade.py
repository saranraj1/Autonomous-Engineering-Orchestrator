"""Write-through cache facade."""

from src.cache_entry import CacheEntry
from src.stampede_guard import StampedeGuard
from src.storage_backend import StorageBackend

class CacheFacade:
    def __init__(self, storage: StorageBackend, default_ttl_sec: float = 5.0):
        self.storage = storage
        self.default_ttl = default_ttl_sec
        self.cache = {}
        self.guard = StampedeGuard()

    def get(self, key: str, now: float) -> str | None:
        entry = self.cache.get(key)
        if entry and not entry.is_expired(now):
            return entry.value
        # Defect: calls storage directly without single-flight protection
        val = self.storage.read(key)
        if val is not None:
            self.cache[key] = CacheEntry(key, val, now, self.default_ttl)
        return val

    def set(self, key: str, value: str, now: float):
        # Defect: updates local cache but fails to write through to storage backend
        self.cache[key] = CacheEntry(key, value, now, self.default_ttl)
