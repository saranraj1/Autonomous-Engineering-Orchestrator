"""Snapshot manager."""
class SnapshotManager:
    def __init__(self):
        self.snapshots = {}  # aggregate_id -> (sequence, state)

    def save_snapshot(self, aggregate_id: str, sequence: int, state: dict):
        self.snapshots[aggregate_id] = (sequence, state)

    def get_snapshot(self, aggregate_id: str) -> tuple | None:
        # Defect: returns None always
        return None
