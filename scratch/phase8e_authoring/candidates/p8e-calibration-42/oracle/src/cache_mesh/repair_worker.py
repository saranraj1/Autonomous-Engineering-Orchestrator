"""Background read-repair synchronization worker."""

from src.cache_mesh.version_tracker import CacheItem


class RepairWorker:
    def __init__(self, nodes: dict):
        self.nodes = nodes
        self.pending_repairs: list[tuple[str, CacheItem, list[str]]] = []

    def enqueue_repair(self, key: str, freshest: CacheItem, stale_nodes: list[str]):
        self.pending_repairs.append((key, freshest, stale_nodes))

    def flush_repairs(self) -> int:
        total_applied = 0
        for key, freshest, stale_nodes in self.pending_repairs:
            for nid in stale_nodes:
                node = self.nodes.get(nid)
                if node is not None and node.is_online:
                    if freshest.deleted:
                        node.local_delete(key, freshest.version)
                    else:
                        node.local_put(key, freshest.value, freshest.version)
                    total_applied += 1
        self.pending_repairs.clear()
        return total_applied
