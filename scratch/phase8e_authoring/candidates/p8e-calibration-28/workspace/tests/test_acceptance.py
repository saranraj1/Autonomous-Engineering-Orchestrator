"""Acceptance tests for resource lease acquisition, release, and reuse."""

from src.leased_resource_pool import LeasedResourcePool

def test_acquire_and_authorized_release():
    pool = LeasedResourcePool(["db_conn_1", "db_conn_2"])
    token = pool.acquire("db_conn_1", owner_id="worker_A", ttl_sec=10.0, now=1.0)
    assert token is not None
    assert pool.is_available("db_conn_1") is False

    # Authorized release restores resource
    pool.release("db_conn_1", token)
    assert pool.is_available("db_conn_1") is True

def test_orphan_reaper_reclaims_expired_leases():
    pool = LeasedResourcePool(["worker_slot_1"])
    pool.acquire("worker_slot_1", owner_id="worker_B", ttl_sec=5.0, now=10.0)
    assert pool.is_available("worker_slot_1") is False

    # At now=12.0 (< 15.0), not expired
    assert pool.trigger_reap(now=12.0) == 0
    assert pool.is_available("worker_slot_1") is False

    # At now=16.0 (>= 15.0), reaped!
    assert pool.trigger_reap(now=16.0) == 1
    assert pool.is_available("worker_slot_1") is True
