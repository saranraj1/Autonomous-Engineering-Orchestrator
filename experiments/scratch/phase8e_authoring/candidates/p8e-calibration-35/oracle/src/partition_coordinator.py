"""Cluster partition coordinator calculating key migration on topology change."""

import hashlib
from src.hash_ring import HashRing
from src.replica_router import ReplicaRouter

class PartitionCoordinator:
    def __init__(self, vnodes_per_node: int = 50):
        self.vnodes_per_node = vnodes_per_node
        self.ring = HashRing(vnodes_per_node)
        self.router = ReplicaRouter(self.ring)

    def hash_key(self, key: str) -> int:
        h = hashlib.sha256(key.encode("utf-8")).digest()
        return int.from_bytes(h[:4], "big")

    def register_node(self, node_id: str) -> None:
        self.ring.add_node(node_id)

    def unregister_node(self, node_id: str) -> None:
        self.ring.remove_node(node_id)

    def route(self, key: str, replica_count: int = 3) -> list[str]:
        h = self.hash_key(key)
        return self.router.route_key(h, replica_count)

    def plan_migration(self, departing_node: str, sample_keys: list[str], replica_count: int = 3) -> dict[str, list[str]]:
        # Map each key to its pre-departure replica set
        before_routes = {k: self.route(k, replica_count) for k in sample_keys}
        # Simulate departure
        self.unregister_node(departing_node)
        # Map each key to its post-departure replica set
        after_routes = {k: self.route(k, replica_count) for k in sample_keys}
        # Re-add departing node to restore state
        self.register_node(departing_node)

        # Migration mapping: new_target_node -> list of keys that it now hosts
        migrations: dict[str, list[str]] = {}
        for k in sample_keys:
            if departing_node in before_routes[k]:
                new_nodes = set(after_routes[k]) - set(before_routes[k])
                for target in new_nodes:
                    migrations.setdefault(target, []).append(k)
        return migrations
