"""Invariant tests for concurrency conflict detection and uncommitted rollback isolation."""

import pytest
from src.version_vector import VersionVector
from src.partition_shard import PartitionShard
from src.transaction_coordinator import TransactionCoordinator, WriteConflictError

def test_concurrent_divergent_writes_raise_write_conflict_error():
    s1 = PartitionShard("s1")
    coord = TransactionCoordinator({"s1": s1})

    v_base = VersionVector({"node_A": 1, "node_B": 1})
    coord.execute_transaction("tx_base", [("s1", "doc:1", "base_val", v_base)])

    # Concurrent write 1 from node A
    v_branch_a = VersionVector({"node_A": 2, "node_B": 1})
    coord.execute_transaction("tx_a", [("s1", "doc:1", "val_A", v_branch_a)])

    # Conflicting concurrent write from node B (does not dominate branch A)
    v_branch_b = VersionVector({"node_A": 1, "node_B": 2})
    with pytest.raises(WriteConflictError, match="Causality conflict"):
        coord.execute_transaction("tx_b", [("s1", "doc:1", "val_B", v_branch_b)])

    # State remains branch A value
    assert s1.get("doc:1") == "val_A"

def test_uncommitted_staged_writes_do_not_leak_on_rollback():
    s = PartitionShard("s1")
    v = VersionVector({"node_1": 1})
    s.stage_write("tx_aborted", "temp_key", "secret", v)
    s.rollback_stage("tx_aborted")
    
    assert s.get("temp_key") is None
    assert len(s.staged) == 0
