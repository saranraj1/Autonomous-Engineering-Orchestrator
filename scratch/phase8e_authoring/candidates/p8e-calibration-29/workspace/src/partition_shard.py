"""Partition storage shard managing staged and committed entries."""

from src.version_vector import VersionVector

class PartitionShard:
    def __init__(self, shard_id: str):
        self.shard_id = shard_id
        self.committed = {}
        self.staged = {}

    def stage_write(self, tx_id: str, key: str, value: str, vector: VersionVector):
        # Defect: applies write directly to committed store instead of staging
        self.committed[key] = (value, vector)

    def commit_stage(self, tx_id: str):
        pass

    def rollback_stage(self, tx_id: str):
        pass

    def get(self, key: str):
        entry = self.committed.get(key)
        return entry[0] if entry else None
