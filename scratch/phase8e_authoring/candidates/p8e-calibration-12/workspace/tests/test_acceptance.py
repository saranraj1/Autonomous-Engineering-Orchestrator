"""Acceptance tests for async connection pool with circuit breaker and drain."""
import pytest
from src.connection_state import ConnectionState
from src.connection_pool import ConnectionPool, CircuitOpenError, PoolClosedError

def test_circuit_breaker_trips_to_open_and_resets_to_half_open():
    pool = ConnectionPool(max_size=3, reset_timeout=10.0)
    c1 = pool.acquire(now=0.0)
    
    # 3 health check failures trip the breaker
    pool.monitor.check_health(c1, is_alive=False, now=1.0)
    pool.monitor.check_health(c1, is_alive=False, now=2.0)
    pool.monitor.check_health(c1, is_alive=False, now=3.0)
    
    assert pool.breaker.state == "OPEN"
    # Immediately subsequent acquire must fail
    with pytest.raises(CircuitOpenError):
        pool.acquire(now=4.0)
        
    # After reset timeout (10s), canary trial in HALF_OPEN is allowed
    c2 = pool.acquire(now=14.0)
    assert pool.breaker.state == "HALF_OPEN"
    
    # Successful health check closes breaker
    pool.monitor.check_health(c2, is_alive=True, now=15.0)
    assert pool.breaker.state == "CLOSED"

def test_graceful_drain_waits_for_in_use_connections():
    pool = ConnectionPool(max_size=2)
    c1 = pool.acquire(now=0.0)
    c2 = pool.acquire(now=0.0)
    
    pool.drain()
    assert pool.is_draining is True
    assert pool.active_leases_count() == 2
    
    # New acquire denied while draining
    with pytest.raises(PoolClosedError):
        pool.acquire(now=1.0)
        
    # Release c1 transitions it to CLOSED
    pool.release(c1)
    assert c1["state"] == ConnectionState.CLOSED
    assert pool.active_leases_count() == 1
    
    pool.release(c2)
    assert c2["state"] == ConnectionState.CLOSED
    assert pool.active_leases_count() == 0
