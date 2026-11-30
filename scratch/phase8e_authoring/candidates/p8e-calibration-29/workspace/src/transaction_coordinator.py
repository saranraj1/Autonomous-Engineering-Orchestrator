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

    def execute_transaction(self, tx_id: str, writes: list[tuple[str, str, str, VersionVector]]):
        # writes: list of (shard_id, key, value, incoming_vector)
        # Defect: does not validate conflicts or coordinate rollback on failure
        for shard_id, key, val, vec in writes:
            shard = self.shards[shard_id]
            shard.stage_write(tx_id, key, val, vec)
        return True
