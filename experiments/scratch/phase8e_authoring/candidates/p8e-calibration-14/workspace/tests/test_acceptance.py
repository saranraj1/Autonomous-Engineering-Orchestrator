"""Acceptance tests for event sourcing with snapshot checkpointing."""
import pytest
from src.event_store import EventStore, ConcurrencyConflictError
from src.snapshot_manager import SnapshotManager
from src.projection_engine import ProjectionEngine
from src.aggregate_root import BankAccountAggregate, AccountFrozenError, InsufficientFundsError

def test_snapshot_checkpointing_and_reconstitution():
    store = EventStore()
    snaps = SnapshotManager()
    proj = ProjectionEngine(store, snaps)
    
    # 1. Execute transactions on aggregate
    acct = BankAccountAggregate("acc_100")
    for i in range(10):
        ev = acct.deposit(10.0)
        acct.apply(ev)
        store.append(ev)
        
    # Checkpoint snapshot at seq 10
    snaps.save_snapshot(acct.id, acct.sequence, acct.to_snapshot())
    
    # Execute 2 more transactions after snapshot
    ev11 = acct.withdraw(25.0)
    acct.apply(ev11)
    store.append(ev11)
    
    ev12 = acct.freeze()
    acct.apply(ev12)
    store.append(ev12)
    
    # 2. Reconstitute new instance from projection engine
    reconstituted = BankAccountAggregate("acc_100")
    proj.reconstitute(reconstituted)
    
    assert reconstituted.sequence == 12
    assert reconstituted.balance == 75.0
    assert reconstituted.is_frozen is True
    
    # Frozen account rejects mutations
    with pytest.raises(AccountFrozenError):
        reconstituted.withdraw(5.0)

def test_optimistic_concurrency_conflict_detection():
    store = EventStore()
    acct = BankAccountAggregate("acc_200")
    ev1 = acct.deposit(50.0)
    store.append(ev1)
    
    # Conflicting event with duplicate sequence 1
    ev_bad = acct.deposit(10.0)
    ev_bad.sequence = 1
    with pytest.raises(ConcurrencyConflictError):
        store.append(ev_bad)
