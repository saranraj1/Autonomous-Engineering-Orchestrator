"""Projection engine leveraging snapshots and replaying remaining events."""
class ProjectionEngine:
    def __init__(self, event_store, snapshot_manager):
        self.event_store = event_store
        self.snapshot_manager = snapshot_manager

    def reconstitute(self, aggregate):
        snap = self.snapshot_manager.get_snapshot(aggregate.id)
        start_seq = 0
        if snap:
            seq, state = snap
            aggregate.restore_from_snapshot(seq, state)
            start_seq = seq

        events = self.event_store.load_events(aggregate.id, after_sequence=start_seq)
        for e in events:
            aggregate.apply(e)
