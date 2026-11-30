"""Acceptance test suite for MVCC Storage Engine and Snapshot Isolation."""

import pytest
from src.mvcc_store import MVCCStore

def test_snapshot_isolation_repeatable_read():
    store = MVCCStore()
    t_init = store.begin()
    store.write(t_init, "balance", "100")
    store.commit(t_init)

    # Transaction 1 starts: sees 100
    t1 = store.begin()
    assert store.read(t1, "balance") == "100"

    # Transaction 2 starts concurrently, modifies balance to 250 and commits
    t2 = store.begin()
    store.write(t2, "balance", "250")
    store.commit(t2)

    # Transaction 1 MUST still see 100 (repeatable read snapshot isolation)
    assert store.read(t1, "balance") == "100"
    store.commit(t1)

    # Transaction 3 starts after T2 committed: sees 250
    t3 = store.begin()
    assert store.read(t3, "balance") == "250"
    store.commit(t3)

def test_transaction_rollback_unwinds_writes():
    store = MVCCStore()
    t1 = store.begin()
    store.write(t1, "user_email", "alice@example.com")
    store.commit(t1)

    t2 = store.begin()
    store.write(t2, "user_email", "corrupted@example.com")
    store.rollback(t2)

    t3 = store.begin()
    assert store.read(t3, "user_email") == "alice@example.com"
    store.commit(t3)

def test_vacuum_prunes_obsolete_versions():
    store = MVCCStore()
    t1 = store.begin()
    store.write(t1, "stock", "10")
    store.commit(t1)

    t2 = store.begin()
    store.write(t2, "stock", "20")
    store.commit(t2)

    t3 = store.begin()
    store.write(t3, "stock", "30")
    store.commit(t3)

    # No active transactions: older versions (10, 20) are collected
    pruned = store.vacuum()
    assert pruned >= 1

    t4 = store.begin()
    assert store.read(t4, "stock") == "30"
    store.commit(t4)
