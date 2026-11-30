"""Virtual node representation with deterministic token generation."""

import hashlib

class InvalidNodeError(Exception):
    pass

class VirtualNode:
    def __init__(self, node_id: str, replica_idx: int):
        if not node_id.strip():
            raise InvalidNodeError("Node ID cannot be empty")
        if replica_idx < 0:
            raise InvalidNodeError("Replica index cannot be negative")
        self.node_id = node_id
        self.replica_idx = replica_idx
        # Deterministic 32-bit token
        digest = hashlib.sha256(f"{self.node_id}:{self.replica_idx}".encode("utf-8")).digest()
        self._token = int.from_bytes(digest[:4], "big")

    @property
    def token(self) -> int:
        return self._token
