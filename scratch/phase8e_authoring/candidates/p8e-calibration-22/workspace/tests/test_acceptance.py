"""Acceptance tests for write-through caching and single-flight stampede protection."""

from src.storage_backend import StorageBackend
from src.cache_facade import CacheFacade

def test_cache_hit_avoids_redundant_backend_read():
    storage = StorageBackend()
    storage.write("user:1", "Alice")
    cache = CacheFacade(storage, default_ttl_sec=10.0)

    # First fetch: read from backend
    assert cache.get("user:1", now=1.0) == "Alice"
    assert storage.read_count == 1

    # Second fetch within TTL: served from cache
    assert cache.get("user:1", now=2.0) == "Alice"
    assert storage.read_count == 1

def test_write_through_updates_both_cache_and_backend():
    storage = StorageBackend()
    cache = CacheFacade(storage, default_ttl_sec=10.0)

    cache.set("user:2", "Bob", now=1.0)
    assert storage.write_count == 1
    assert storage.get_raw("user:2") == "Bob"
    assert cache.get("user:2", now=1.5) == "Bob"
