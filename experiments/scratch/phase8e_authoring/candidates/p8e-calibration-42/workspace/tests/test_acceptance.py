"""Acceptance tests for distributed cache mesh."""

import pytest
from src.cache_mesh.cache_mesh import CacheMesh
from src.cache_mesh.version_tracker import VersionVector, CacheItem


def test_acceptance_cache_mesh_put_and_quorum_get():
    mesh = CacheMesh(node_ids=["node1", "node2", "node3"], read_quorum=2, write_quorum=2)
    mesh.put("alpha_key", "value_100")

    val = mesh.get("alpha_key")
    assert val == "value_100"


def test_acceptance_cache_mesh_read_repair_synchronization():
    mesh = CacheMesh(node_ids=["node1", "node2", "node3"], read_quorum=2, write_quorum=2)
    mesh.put("repair_key", "initial_val")

    # Manually downgrade node3 to simulate stale partition
    stale_version = VersionVector({"node1": 0})
    mesh.nodes["node3"].storage["repair_key"] = CacheItem(
        key="repair_key", value="stale_old_val", version=stale_version
    )

    # Perform quorum read which should trigger read-repair on node3
    val = mesh.get("repair_key", auto_repair=True)
    assert val == "initial_val"

    # Verify node3 now has the updated freshest value
    repaired_item = mesh.nodes["node3"].local_get("repair_key")
    assert repaired_item.value == "initial_val"


def test_acceptance_cache_mesh_delete_tombstone():
    mesh = CacheMesh(node_ids=["node1", "node2", "node3"], read_quorum=2, write_quorum=2)
    mesh.put("del_key", "to_be_deleted")
    assert mesh.get("del_key") == "to_be_deleted"

    mesh.delete("del_key")
    assert mesh.get("del_key") is None
