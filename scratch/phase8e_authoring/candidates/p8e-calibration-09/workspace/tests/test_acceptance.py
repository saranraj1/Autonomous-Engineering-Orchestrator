"""Acceptance tests for distributed cache eviction coordinator."""
from src.cache_coordinator import CacheCoordinator

def test_cost_weighted_lru_eviction():
    # Cache limit 100 bytes
    cache = CacheCoordinator(max_cost_bytes=100)
    cache.set("k1", "v1", cost_bytes=40, now=10.0)
    cache.set("k2", "v2", cost_bytes=40, now=11.0)
    
    # Touch k1 to make k2 the least recently used
    assert cache.get("k1", now=12.0) == "v1"
    
    # Insert k3 requiring 40 bytes (total 120 > 100), must evict k2
    cache.set("k3", "v3", cost_bytes=40, now=13.0)
    
    assert cache.get("k1", now=14.0) == "v1"
    assert cache.get("k2", now=14.0) is None
    assert cache.get("k3", now=14.0) == "v3"
    assert cache.current_cost_bytes == 80

def test_ttl_invalidation_frees_capacity():
    cache = CacheCoordinator(max_cost_bytes=100)
    cache.set("temp", "data", cost_bytes=60, now=100.0, ttl_seconds=5.0)
    
    # Before TTL
    assert cache.get("temp", now=102.0) == "data"
    # Past TTL
    assert cache.get("temp", now=106.0) is None
    assert cache.current_cost_bytes == 0
