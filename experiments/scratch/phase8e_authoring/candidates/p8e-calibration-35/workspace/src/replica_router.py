"""Partition replica router placing distinct physical replicas clockwise."""

from src.hash_ring import HashRing

class InsufficientNodesError(Exception):
    pass

class ReplicaRouter:
    def __init__(self, ring: HashRing):
        self.ring = ring

    def route_key(self, key_hash: int, replica_count: int = 3) -> list[str]:
        # Defect: selects consecutive virtual nodes without deduplicating physical nodes
        vn = self.ring.get_vnode_for_hash(key_hash)
        return [vn.node_id] * replica_count
