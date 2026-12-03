"""Partition storage shard managing staged and committed entries."""

from src.version_vector import VersionVector

class PartitionShard:
    def __init__(self, shard_id: str):
        self.shard_id = shard_id
        self.committed = {}
        self.staged = {}

    def stage_write(self, tx_id: str, key: str, value: str, vector: VersionVector):
        if tx_id not in self.staged:
            self.staged[tx_id] = []
        self.staged[tx_id].append((key, value, vector))

    def commit_stage(self, tx_id: str):
        if tx_id in self.staged:
            for key, value, vector in self.staged[tx_id]:
                self.committed[key] = (value, vector)
            del self.staged[tx_id]

    def rollback_stage(self, tx_id: str):
        if tx_id in self.staged:
            del self.staged[tx_id]

    def get(self, key: str):
        entry = self.committed.get(key)
        return entry[0] if entry else None

    def get_vector(self, key: str) -> VersionVector | None:
        entry = self.committed.get(key)
        return entry[1] if entry else None
