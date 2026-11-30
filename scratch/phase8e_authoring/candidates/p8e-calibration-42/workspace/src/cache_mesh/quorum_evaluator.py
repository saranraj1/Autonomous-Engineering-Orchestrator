"""Quorum evaluation for read/write operations."""

from src.cache_mesh.version_tracker import CacheItem


class QuorumUnavailableError(Exception):
    pass


class QuorumEvaluator:
    def __init__(self, read_quorum: int = 2, write_quorum: int = 2, total_nodes: int = 3):
        self.read_quorum = read_quorum
        self.write_quorum = write_quorum
        self.total_nodes = total_nodes

    def evaluate_read_quorum(self, responses: list[tuple[str, CacheItem | None]]) -> tuple[CacheItem | None, list[str]]:
        # Defect: Does not check read quorum threshold and returns empty stale nodes
        if not responses:
            return None, []
        return responses[0][1], []

    def evaluate_write_quorum(self, acknowledgments: list[str]) -> bool:
        # Defect: Always returns True without validating write_quorum
        return True
