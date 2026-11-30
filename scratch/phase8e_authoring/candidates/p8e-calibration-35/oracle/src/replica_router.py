"""Partition replica router placing distinct physical replicas clockwise."""

from src.hash_ring import HashRing

class InsufficientNodesError(Exception):
    pass

class ReplicaRouter:
    def __init__(self, ring: HashRing):
        self.ring = ring

    def route_key(self, key_hash: int, replica_count: int = 3) -> list[str]:
        if len(self.ring.physical_nodes) < replica_count:
            raise InsufficientNodesError(
                f"Requested {replica_count} replicas but only {len(self.ring.physical_nodes)} physical nodes registered"
            )

        start_idx = self.ring.get_token_index(key_hash)
        selected_nodes: list[str] = []
        curr_idx = start_idx
        steps = 0
        total_tokens = self.ring.total_tokens()

        while len(selected_nodes) < replica_count and steps < total_tokens:
            vn = self.ring.get_vnode_at_index(curr_idx)
            if vn.node_id not in selected_nodes:
                selected_nodes.append(vn.node_id)
            curr_idx += 1
            steps += 1

        if len(selected_nodes) < replica_count:
            raise InsufficientNodesError("Unable to satisfy distinct replica placement")
        return selected_nodes
