"""Invariant boundary tests for MVCC and Conflict Detection."""

import pytest
from src.mvcc_store import MVCCStore
from src.isolation_engine import WriteConflictError

def test_write_write_conflict_raises_error():
    store = MVCCStore()
    t_setup = store.begin()
    store.write(t_setup, "account", "500")
    store.commit(t_setup)

    # T1 and T2 both start at snapshot with account=500
    t1 = store.begin()
    t2 = store.begin()

    # T1 writes and commits
    store.write(t1, "account", "600")
    store.commit(t1)

    # T2 attempts to write to the same key after T1 committed: must raise WriteConflictError
    with pytest.raises(WriteConflictError):
        store.write(t2, "account", "700")

def test_uncommitted_dirty_writes_never_visible_to_concurrent_read():
    store = MVCCStore()
    t1 = store.begin()
    store.write(t1, "secret_draft", "unreleased novel")

    t2 = store.begin()
    # T2 must not see T1's uncommitted write
    assert store.read(t2, "secret_draft") is None

    store.rollback(t1)
    store.commit(t2)
