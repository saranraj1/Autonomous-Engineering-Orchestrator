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
        self._token_to_vnode: dict[int, VirtualNode] = {}
        self._tokens: list[int] = []
        self._physical_nodes: set[str] = set()

    @property
    def physical_nodes(self) -> set[str]:
        return set(self._physical_nodes)

    def add_node(self, node_id: str) -> None:
        if node_id in self._physical_nodes:
            raise DuplicateNodeError(f"Node '{node_id}' already registered")
        self._physical_nodes.add(node_id)
        for i in range(self.vnodes_per_node):
            vn = VirtualNode(node_id, i)
            self._token_to_vnode[vn.token] = vn
            self._tokens.append(vn.token)
        self._tokens.sort()

    def remove_node(self, node_id: str) -> None:
        if node_id not in self._physical_nodes:
            return
        self._physical_nodes.remove(node_id)
        to_del = [tok for tok, vn in self._token_to_vnode.items() if vn.node_id == node_id]
        for tok in to_del:
            del self._token_to_vnode[tok]
            self._tokens.remove(tok)

    def get_token_index(self, key_hash: int) -> int:
        if not self._tokens:
            raise EmptyRingError("Hash ring is empty")
        idx = bisect.bisect_right(self._tokens, key_hash)
        if idx >= len(self._tokens):
            return 0  # Wrap-around clockwise to beginning of ring
        return idx

    def get_vnode_at_index(self, idx: int) -> VirtualNode:
        wrapped_idx = idx % len(self._tokens)
        tok = self._tokens[wrapped_idx]
        return self._token_to_vnode[tok]

    def total_tokens(self) -> int:
        return len(self._tokens)
