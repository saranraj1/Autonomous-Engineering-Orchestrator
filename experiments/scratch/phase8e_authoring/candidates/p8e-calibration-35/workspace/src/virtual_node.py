"""Virtual node representation with deterministic token generation."""

import hashlib

class InvalidNodeError(Exception):
    pass

class VirtualNode:
    def __init__(self, node_id: str, replica_idx: int):
        self.node_id = node_id
        self.replica_idx = replica_idx

    @property
    def token(self) -> int:
        # Defect: non-deterministic built-in hash() causes partition drift
        return hash(f"{self.node_id}:{self.replica_idx}") & 0xFFFFFFFF
