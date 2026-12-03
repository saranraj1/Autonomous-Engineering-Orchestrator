import pytest
from src.clock import DeterministicClock
from src.lock_manager import LockManager
from src.heartbeat import HeartbeatWorker

def test_lock_acquire_and_release():
    clock = DeterministicClock(1000.0)
    lm = LockManager(clock)
    lease = lm.acquire("res-1", ttl=10.0)
    assert lease is not None
    assert lease.fencing_token == 1
    assert lm.release(lease) is True
    # Can acquire again after release
    lease2 = lm.acquire("res-1", ttl=10.0)
    assert lease2 is not None
    assert lease2.fencing_token == 2

def test_heartbeat_auto_renewal():
    clock = DeterministicClock(1000.0)
    lm = LockManager(clock)
    hb = HeartbeatWorker(lm)
    lease = lm.acquire("res-hb", ttl=10.0)
    hb.register(lease)
    # Advance time by 8 seconds (within TTL)
    clock.advance(8.0)
    hb.heartbeat_tick(extend_seconds=10.0)
    assert lease.expires_at == 1018.0
    # Advance beyond original 1010.0
    clock.advance(5.0)
    # Still acquired because heartbeat extended to 1018.0
    assert lm.acquire("res-hb", ttl=10.0) is None
