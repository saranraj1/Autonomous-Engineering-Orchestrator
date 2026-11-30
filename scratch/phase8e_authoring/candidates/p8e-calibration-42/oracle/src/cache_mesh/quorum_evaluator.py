"""Quorum evaluation for read/write operations."""

from src.cache_mesh.version_tracker import CacheItem


class QuorumUnavailableError(Exception):
    pass


class QuorumEvaluator:
    def __init__(self, read_quorum: int = 2, write_quorum: int = 2, total_nodes: int = 3):
        if read_quorum <= 0 or write_quorum <= 0:
            raise ValueError("Quorum values must be strictly positive")
        self.read_quorum = read_quorum
        self.write_quorum = write_quorum
        self.total_nodes = total_nodes

    def evaluate_read_quorum(self, responses: list[tuple[str, CacheItem | None]]) -> tuple[CacheItem | None, list[str]]:
        if len(responses) < self.read_quorum:
            raise QuorumUnavailableError(f"Read quorum requires {self.read_quorum} responses, got {len(responses)}")

        non_empty = [item for _, item in responses if item is not None]
        if not non_empty:
            return None, []

        # Find freshest item using version dominance
        freshest = non_empty[0]
        for item in non_empty[1:]:
            if item.version.dominates(freshest.version):
                freshest = item

        # Identify stale nodes
        stale_nodes = []
        for nid, item in responses:
            if item is None:
                stale_nodes.append(nid)
            elif freshest.version.dominates(item.version):
                stale_nodes.append(nid)

        return freshest, stale_nodes

    def evaluate_write_quorum(self, acknowledgments: list[str]) -> bool:
        if len(acknowledgments) < self.write_quorum:
            raise QuorumUnavailableError(f"Write quorum requires {self.write_quorum} acks, got {len(acknowledgments)}")
        return True
