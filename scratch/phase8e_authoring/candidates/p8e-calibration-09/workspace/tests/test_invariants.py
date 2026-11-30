"""Invariant tests for distributed cache eviction coordinator."""
from src.cache_coordinator import CacheCoordinator

def test_current_cost_never_exceeds_max_cost():
    cache = CacheCoordinator(max_cost_bytes=50)
    for i in range(20):
        cache.set(f"key_{i}", f"val_{i}", cost_bytes=15, now=float(i))
        assert cache.current_cost_bytes <= cache.max_cost_bytes

def test_item_larger_than_capacity_is_rejected_without_evicting_all():
    cache = CacheCoordinator(max_cost_bytes=50)
    cache.set("valid", "v", cost_bytes=30, now=1.0)
    
    # Attempting to store item with cost 60 (> 50)
    cache.set("huge", "h", cost_bytes=60, now=2.0)
    
    assert cache.get("huge", now=3.0) is None
    assert cache.get("valid", now=3.0) == "v"
    assert cache.current_cost_bytes == 30
