"""Transaction coordinator managing atomic write transactions across shards."""

from src.version_vector import VersionVector
from src.partition_shard import PartitionShard
from src.conflict_detector import ConflictDetector

class WriteConflictError(Exception):
    pass

class TransactionCoordinator:
    def __init__(self, shards: dict[str, PartitionShard]):
        self.shards = shards
        self.detector = ConflictDetector()

    def execute_transaction(self, tx_id: str, writes: list[tuple[str, str, str, VersionVector]]) -> bool:
        # Phase 1: Validate conflicts across all targets
        for shard_id, key, val, vec in writes:
            shard = self.shards[shard_id]
            curr_vec = shard.get_vector(key)
            if self.detector.detect_conflict(curr_vec, vec):
                raise WriteConflictError(f"Causality conflict on shard {shard_id}, key '{key}'")

        # Phase 2: Stage writes
        for shard_id, key, val, vec in writes:
            self.shards[shard_id].stage_write(tx_id, key, val, vec)

        # Phase 3: Commit all shards
        for shard_id, _, _, _ in writes:
            self.shards[shard_id].commit_stage(tx_id)

        return True

    def rollback_transaction(self, tx_id: str, shards_involved: list[str]):
        for sid in shards_involved:
            if sid in self.shards:
                self.shards[sid].rollback_stage(tx_id)
