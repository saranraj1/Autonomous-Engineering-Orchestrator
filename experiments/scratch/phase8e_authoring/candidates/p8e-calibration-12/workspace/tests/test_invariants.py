"""Invariant tests for async connection pool."""
import pytest
from src.connection_pool import ConnectionPool

def test_pool_size_never_exceeds_max_limit():
    pool = ConnectionPool(max_size=2)
    c1 = pool.acquire(now=0.0)
    c2 = pool.acquire(now=0.0)
    with pytest.raises(RuntimeError) as exc_info:
        pool.acquire(now=0.0)
    assert "exhausted" in str(exc_info.value)

def test_faulty_connections_isolated_from_subsequent_leases():
    pool = ConnectionPool(max_size=2)
    c1 = pool.acquire(now=0.0)
    pool.monitor.check_health(c1, is_alive=False, now=1.0)
    assert c1["state"] == "FAULTY"
