"""Invariant tests for rate limit throttling and window expiration."""

from src.rate_limiter_facade import RateLimiterFacade

def test_sustained_overload_is_throttled_with_accurate_retry_after():
    limiter = RateLimiterFacade(max_requests=2, window_sec=5.0, burst_capacity=1)
    limiter.allow_request(now=1.0)
    limiter.allow_request(now=2.0)
    limiter.allow_request(now=2.1) # consumes burst
    
    dec = limiter.allow_request(now=2.2)
    assert dec.allowed is False
    # Oldest was 1.0, window is 5.0 -> retry after ~ 3.8s
    assert 3.5 <= dec.retry_after <= 4.0

def test_window_expiration_restores_capacity():
    limiter = RateLimiterFacade(max_requests=1, window_sec=3.0, burst_capacity=0)
    assert limiter.allow_request(now=1.0).allowed is True
    assert limiter.allow_request(now=2.0).allowed is False
    
    # At now=4.1 (> 1.0 + 3.0), capacity restored
    assert limiter.allow_request(now=4.1).allowed is True
