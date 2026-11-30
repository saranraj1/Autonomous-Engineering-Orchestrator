"""Invariant tests for multi-resource lock arbiter."""
from src.lock_grant import LockGrant
from src.arbiter import LockArbiter

def test_exclusive_lock_mutual_exclusion():
    arb = LockArbiter()
    assert arb.acquire("tx1", "table_orders", LockGrant.EXCLUSIVE) is True
    assert arb.acquire("tx2", "table_orders", LockGrant.SHARED) is False
    assert arb.acquire("tx3", "table_orders", LockGrant.EXCLUSIVE) is False

def test_clean_release_allows_subsequent_exclusive_acquisition():
    arb = LockArbiter()
    arb.acquire("tx1", "res_a", LockGrant.SHARED)
    arb.acquire("tx2", "res_a", LockGrant.SHARED)
    
    arb.release("tx1", "res_a")
    arb.release("tx2", "res_a")
    
    assert arb.acquire("tx3", "res_a", LockGrant.EXCLUSIVE) is True
