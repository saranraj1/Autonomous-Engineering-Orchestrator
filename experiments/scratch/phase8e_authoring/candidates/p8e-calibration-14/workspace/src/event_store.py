"""Append-only event store."""
class EventStore:
    def __init__(self):
        self.events = {}  # aggregate_id -> list[EventEnvelope]

    def append(self, event):
        # Defect: does not verify sequence monotonicity or detect conflicts
        self.events.setdefault(event.aggregate_id, []).append(event)

    def load_events(self, aggregate_id: str, after_sequence: int = 0) -> list:
        all_ev = self.events.get(aggregate_id, [])
        return [e for e in all_ev if e.sequence > after_sequence]
