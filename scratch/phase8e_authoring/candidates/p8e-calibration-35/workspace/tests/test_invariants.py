"""Invariant boundary tests for Hash Ring and Router."""

import pytest
from src.virtual_node import VirtualNode, InvalidNodeError
from src.hash_ring import HashRing, EmptyRingError, DuplicateNodeError
from src.replica_router import ReplicaRouter, InsufficientNodesError

def test_empty_ring_raises_error():
    ring = HashRing()
    with pytest.raises(EmptyRingError):
        ring.get_token_index(12345)

def test_duplicate_node_registration_rejected():
    ring = HashRing()
    ring.add_node("node-alpha")
    with pytest.raises(DuplicateNodeError):
        ring.add_node("node-alpha")

def test_insufficient_nodes_for_requested_replicas():
    ring = HashRing(vnodes_per_node=10)
    ring.add_node("node-alpha")
    ring.add_node("node-beta")
    router = ReplicaRouter(ring)

    # Requesting 3 replicas with only 2 physical nodes must fail
    with pytest.raises(InsufficientNodesError):
        router.route_key(100, replica_count=3)

def test_invalid_virtual_node_rejected():
    with pytest.raises(InvalidNodeError):
        VirtualNode("", 0)
    with pytest.raises(InvalidNodeError):
        VirtualNode("valid-node", -1)
