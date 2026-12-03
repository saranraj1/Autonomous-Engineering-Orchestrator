"""Acceptance tests for multi-resource lock arbiter."""
import pytest
from src.lock_grant import LockGrant
from src.arbiter import LockArbiter, DeadlockException

def test_concurrent_shared_reads_allowed():
    arb = LockArbiter()
    assert arb.acquire("tx1", "doc1", LockGrant.SHARED) is True
    assert arb.acquire("tx2", "doc1", LockGrant.SHARED) is True
    # Exclusive request must be rejected
    assert arb.acquire("tx3", "doc1", LockGrant.EXCLUSIVE) is False

def test_circular_deadlock_detection_and_victim_abort():
    arb = LockArbiter()
    # tx1 holds r1, tx2 holds r2
    assert arb.acquire("tx1", "r1", LockGrant.EXCLUSIVE) is True
    assert arb.acquire("tx2", "r2", LockGrant.EXCLUSIVE) is True
    
    # tx1 waits for r2 (tx2)
    assert arb.acquire("tx1", "r2", LockGrant.EXCLUSIVE) is False
    
    # tx2 requests r1 (tx1) -> creates cycle tx1 -> tx2 -> tx1
    with pytest.raises(DeadlockException) as exc_info:
        arb.acquire("tx2", "r1", LockGrant.EXCLUSIVE)
    
    assert exc_info.value.victim_tx == "tx2"
    # Verify tx2 resources were freed upon abort
    assert "r2" not in arb.grants
