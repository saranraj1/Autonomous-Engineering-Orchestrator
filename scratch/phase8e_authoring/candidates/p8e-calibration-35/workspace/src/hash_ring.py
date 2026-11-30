"""Sorted consistent hash ring with binary search token lookup."""

import bisect
from src.virtual_node import VirtualNode

class RingError(Exception):
    pass

class EmptyRingError(RingError):
    pass

class DuplicateNodeError(RingError):
    pass

class HashRing:
    def __init__(self, vnodes_per_node: int = 50):
        self.vnodes_per_node = vnodes_per_node
        self._vnodes: list[VirtualNode] = []
        self._tokens: list[int] = []
        self._physical_nodes: set[str] = set()

    def add_node(self, node_id: str) -> None:
        if node_id in self._physical_nodes:
            raise DuplicateNodeError(f"Node {node_id} already registered")
        self._physical_nodes.add(node_id)
        for i in range(self.vnodes_per_node):
            vn = VirtualNode(node_id, i)
            self._vnodes.append(vn)
            self._tokens.append(vn.token)
        self._tokens.sort()

    def get_vnode_for_hash(self, key_hash: int) -> VirtualNode:
        # Defect: missing wrap-around on ring overflow
        if not self._tokens:
            raise EmptyRingError("Hash ring is empty")
        idx = bisect.bisect_right(self._tokens, key_hash)
        return self._vnodes[idx]  # Raises IndexError when idx == len
