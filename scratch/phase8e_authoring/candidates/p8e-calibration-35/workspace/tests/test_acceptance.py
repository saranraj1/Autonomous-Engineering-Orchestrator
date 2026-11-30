"""Acceptance tests for Consistent Hash Ring and Partition Router."""

import pytest
from src.partition_coordinator import PartitionCoordinator

def test_ring_routing_with_wrap_around():
    coord = PartitionCoordinator(vnodes_per_node=20)
    coord.register_node("node-1")
    coord.register_node("node-2")
    coord.register_node("node-3")

    # Route keys and ensure each gets distinct physical nodes
    keys = [f"user_session_{i}" for i in range(50)]
    for k in keys:
        replicas = coord.route(k, replica_count=3)
        assert len(replicas) == 3
        # Must be strictly distinct physical nodes
        assert len(set(replicas)) == 3
        assert set(replicas) == {"node-1", "node-2", "node-3"}

def test_partition_migration_planning_on_node_departure():
    coord = PartitionCoordinator(vnodes_per_node=20)
    coord.register_node("node-A")
    coord.register_node("node-B")
    coord.register_node("node-C")
    coord.register_node("node-D")

    sample_keys = [f"object_key_{i}" for i in range(100)]
    migration = coord.plan_migration("node-A", sample_keys, replica_count=3)

    # Departing node A's keys must be redistributed to remaining nodes (B, C, D)
    assert "node-A" not in migration
    for target_node, keys in migration.items():
        assert target_node in {"node-B", "node-C", "node-D"}
        assert len(keys) > 0
