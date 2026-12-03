"""Projection engine reconstituting aggregates."""
class ProjectionEngine:
    def __init__(self, event_store, snapshot_manager):
        self.event_store = event_store
        self.snapshot_manager = snapshot_manager

    def reconstitute(self, aggregate):
        # Defect: ignores snapshots, replays all events from sequence 0
        events = self.event_store.load_events(aggregate.id, after_sequence=0)
        for e in events:
            aggregate.apply(e)
