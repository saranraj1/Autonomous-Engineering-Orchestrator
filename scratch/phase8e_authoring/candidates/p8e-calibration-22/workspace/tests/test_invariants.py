"""Invariant tests for TTL expiration and store synchronization parity."""

from src.storage_backend import StorageBackend
from src.cache_facade import CacheFacade

def test_ttl_expiration_forces_backend_refetch():
    storage = StorageBackend()
    storage.write("k1", "v1")
    cache = CacheFacade(storage, default_ttl_sec=5.0)

    assert cache.get("k1", now=1.0) == "v1"
    assert storage.read_count == 1

    # Update backend directly to simulate underlying record change
    storage.write("k1", "v1_updated")

    # At now=7.0 (> 1.0 + 5.0), cache expired -> must refetch updated value
    assert cache.get("k1", now=7.0) == "v1_updated"
    assert storage.read_count == 2

def test_cache_invalidation_clears_stale_entry():
    storage = StorageBackend()
    storage.write("k2", "initial")
    cache = CacheFacade(storage, default_ttl_sec=10.0)

    assert cache.get("k2", now=1.0) == "initial"
    cache.invalidate("k2")
    assert "k2" not in cache.cache
