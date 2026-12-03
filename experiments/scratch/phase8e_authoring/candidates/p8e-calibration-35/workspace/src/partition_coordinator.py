"""Cluster partition coordinator calculating key migration on topology change."""

import hashlib
from src.hash_ring import HashRing
from src.replica_router import ReplicaRouter

class PartitionCoordinator:
    def __init__(self, vnodes_per_node: int = 50):
        self.ring = HashRing(vnodes_per_node)
        self.router = ReplicaRouter(self.ring)

    def hash_key(self, key: str) -> int:
        h = hashlib.sha256(key.encode("utf-8")).digest()
        return int.from_bytes(h[:4], "big")

    def register_node(self, node_id: str) -> None:
        self.ring.add_node(node_id)

    def route(self, key: str, replica_count: int = 3) -> list[str]:
        h = self.hash_key(key)
        return self.router.route_key(h, replica_count)

    def plan_migration(self, departing_node: str, sample_keys: list[str], replica_count: int = 3) -> dict[str, list[str]]:
        # Defect: returns empty migration mapping
        return {}
