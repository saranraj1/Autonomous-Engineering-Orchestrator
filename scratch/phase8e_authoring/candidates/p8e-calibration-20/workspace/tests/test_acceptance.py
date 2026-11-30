"""Acceptance tests for sliding window rate limiter and burst capacity."""

from src.rate_limiter_facade import RateLimiterFacade

def test_requests_within_rate_limit_allowed():
    limiter = RateLimiterFacade(max_requests=3, window_sec=10.0, burst_capacity=2)
    assert limiter.allow_request(now=1.0).allowed is True
    assert limiter.allow_request(now=2.0).allowed is True
    assert limiter.allow_request(now=3.0).allowed is True

def test_burst_capacity_allows_transient_spike():
    limiter = RateLimiterFacade(max_requests=2, window_sec=10.0, burst_capacity=2)
    # First 2 allowed under regular limit
    assert limiter.allow_request(now=1.0).allowed is True
    assert limiter.allow_request(now=1.1).allowed is True
    
    # Next 2 allowed via burst reservoir
    assert limiter.allow_request(now=1.2).allowed is True
    assert limiter.allow_request(now=1.3).allowed is True
    
    # 5th request throttled with retry_after
    dec = limiter.allow_request(now=1.4)
    assert dec.allowed is False
    assert dec.retry_after > 0.0
