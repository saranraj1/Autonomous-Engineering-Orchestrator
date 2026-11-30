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

        def load_from_backend():
            val = self.storage.read(key)
            if val is not None:
                self.cache[key] = CacheEntry(key, val, now, self.default_ttl)
            return val

        return self.guard.execute_single_flight(key, load_from_backend)

    def set(self, key: str, value: str, now: float):
        # Synchronous write-through to backing storage, then cache update
        self.storage.write(key, value)
        self.cache[key] = CacheEntry(key, value, now, self.default_ttl)

    def invalidate(self, key: str):
        if key in self.cache:
            del self.cache[key]
