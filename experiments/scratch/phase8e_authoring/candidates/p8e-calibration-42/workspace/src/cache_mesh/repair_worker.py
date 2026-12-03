"""Background read-repair synchronization worker."""

from src.cache_mesh.version_tracker import CacheItem


class RepairWorker:
    def __init__(self, nodes: dict):
        self.nodes = nodes
        self.pending_repairs: list[tuple[str, CacheItem, list[str]]] = []

    def enqueue_repair(self, key: str, freshest: CacheItem, stale_nodes: list[str]):
        self.pending_repairs.append((key, freshest, stale_nodes))

    def flush_repairs(self) -> int:
        # Defect: Clears pending repairs without updating stale node storage
        repaired = len(self.pending_repairs)
        self.pending_repairs.clear()
        return 0
