"""Acceptance tests for multi-partition atomic write transaction commit."""

from src.version_vector import VersionVector
from src.partition_shard import PartitionShard
from src.transaction_coordinator import TransactionCoordinator

def test_atomic_multi_shard_transaction_commit():
    s1 = PartitionShard("s1")
    s2 = PartitionShard("s2")
    coord = TransactionCoordinator({"s1": s1, "s2": s2})

    v1 = VersionVector({"node_1": 1})
    v2 = VersionVector({"node_1": 1})

    # Uncommitted staged writes must be isolated and not visible via get()
    s1.stage_write("tx_staged", "pending_key", "secret", v1)
    assert s1.get("pending_key") is None

    writes = [
        ("s1", "account:1", "100", v1),
        ("s2", "account:2", "200", v2),
    ]

    assert coord.execute_transaction("tx_1", writes) is True
    assert s1.get("account:1") == "100"
    assert s2.get("account:2") == "200"

def test_sequential_vector_advancement():
    s = PartitionShard("s1")
    coord = TransactionCoordinator({"s1": s})

    v_init = VersionVector({"node_1": 1})
    coord.execute_transaction("tx_init", [("s1", "counter", "1", v_init)])

    # Monotonic update with incremented vector
    v_next = VersionVector({"node_1": 2})
    coord.execute_transaction("tx_update", [("s1", "counter", "2", v_next)])
    assert s.get("counter") == "2"
    assert s.get_vector("counter").clocks == {"node_1": 2}
