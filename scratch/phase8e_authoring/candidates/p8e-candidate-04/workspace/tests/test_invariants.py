import pytest
from src.clock import DeterministicClock
from src.lock_manager import LockManager
from src.lease import LeaseState

def test_mutual_exclusion_invariant():
    clock = DeterministicClock(1000.0)
    lm = LockManager(clock)
    l1 = lm.acquire("mutex-1", ttl=10.0)
    assert l1 is not None
    l2 = lm.acquire("mutex-1", ttl=10.0)
    assert l2 is None

def test_expired_lease_cannot_release_new_holder():
    clock = DeterministicClock(1000.0)
    lm = LockManager(clock)
    l1 = lm.acquire("lease-exp", ttl=5.0)
    # Advance past TTL
    clock.advance(6.0)
    # New client acquires
    l2 = lm.acquire("lease-exp", ttl=10.0)
    assert l2 is not None
    assert l2.fencing_token == 2
    # Client 1 tries to release after expiry
    res = lm.release(l1)
    assert res is False
    # Lock is still held by Client 2
    assert lm.acquire("lease-exp", ttl=5.0) is None
    assert l1.state == LeaseState.EXPIRED

def test_fencing_token_strictly_increasing():
    clock = DeterministicClock(1000.0)
    lm = LockManager(clock)
    tokens = []
    for _ in range(5):
        l = lm.acquire("seq-key", ttl=1.0)
        tokens.append(l.fencing_token)
        clock.advance(2.0)
    assert tokens == [1, 2, 3, 4, 5]
