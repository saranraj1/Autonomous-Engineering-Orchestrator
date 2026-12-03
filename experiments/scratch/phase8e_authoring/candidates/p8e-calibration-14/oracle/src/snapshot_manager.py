"""Snapshot manager persisting aggregate state checkpoints."""
class SnapshotManager:
    def __init__(self):
        self.snapshots = {}  # aggregate_id -> (sequence, state_dict)

    def save_snapshot(self, aggregate_id: str, sequence: int, state: dict):
        self.snapshots[aggregate_id] = (sequence, dict(state))

    def get_snapshot(self, aggregate_id: str) -> tuple | None:
        return self.snapshots.get(aggregate_id)
