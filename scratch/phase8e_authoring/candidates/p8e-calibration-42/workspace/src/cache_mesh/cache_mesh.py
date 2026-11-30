"""Distributed cache mesh coordinator."""

from src.cache_mesh.mesh_node import MeshNode
from src.cache_mesh.quorum_evaluator import QuorumEvaluator, QuorumUnavailableError
from src.cache_mesh.version_tracker import VersionVector, CacheItem
from src.cache_mesh.repair_worker import RepairWorker


class CacheMesh:
    def __init__(self, node_ids: list[str], read_quorum: int = 2, write_quorum: int = 2):
        self.node_ids = node_ids
        self.nodes = {nid: MeshNode(nid) for nid in node_ids}
        self.quorum_evaluator = QuorumEvaluator(read_quorum=read_quorum, write_quorum=write_quorum, total_nodes=len(node_ids))
        self.repair_worker = RepairWorker(self.nodes)

    def get(self, key: str, auto_repair: bool = True):
        # Defect: Reads from single node without quorum evaluation or read-repair
        first_node = list(self.nodes.values())[0]
        item = first_node.local_get(key)
        return item.value if item and not item.deleted else None

    def put(self, key: str, value):
        # Defect: Puts to single node without quorum check or version vector advancement
        first_node = list(self.nodes.values())[0]
        first_node.local_put(key, value, VersionVector())
        return True
