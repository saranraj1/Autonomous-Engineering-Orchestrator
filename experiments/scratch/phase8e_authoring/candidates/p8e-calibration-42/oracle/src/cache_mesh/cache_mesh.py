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
        responses = []
        for nid, node in self.nodes.items():
            if node.is_online:
                item = node.local_get(key)
                responses.append((nid, item))

        freshest, stale_nodes = self.quorum_evaluator.evaluate_read_quorum(responses)

        if auto_repair and freshest is not None and stale_nodes:
            self.repair_worker.enqueue_repair(key, freshest, stale_nodes)
            self.repair_worker.flush_repairs()

        if freshest is None or freshest.deleted:
            return None
        return freshest.value

    def put(self, key: str, value):
        # Gather latest version from online nodes
        current_version = VersionVector()
        for nid, node in self.nodes.items():
            if node.is_online:
                it = node.local_get(key)
                if it is not None:
                    current_version = current_version.merge(it.version)

        # Coordinate write by incrementing version
        leader_id = self.node_ids[0]
        new_version = current_version.increment(leader_id)

        acks = []
        for nid, node in self.nodes.items():
            if node.is_online:
                node.local_put(key, value, new_version)
                acks.append(nid)

        self.quorum_evaluator.evaluate_write_quorum(acks)
        return new_version

    def delete(self, key: str):
        current_version = VersionVector()
        for nid, node in self.nodes.items():
            if node.is_online:
                it = node.local_get(key)
                if it is not None:
                    current_version = current_version.merge(it.version)

        leader_id = self.node_ids[0]
        new_version = current_version.increment(leader_id)

        acks = []
        for nid, node in self.nodes.items():
            if node.is_online:
                node.local_delete(key, new_version)
                acks.append(nid)

        self.quorum_evaluator.evaluate_write_quorum(acks)
        return True
