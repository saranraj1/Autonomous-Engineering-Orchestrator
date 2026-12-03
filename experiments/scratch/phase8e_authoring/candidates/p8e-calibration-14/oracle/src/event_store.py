"""Append-only event store enforcing optimistic concurrency."""
class ConcurrencyConflictError(RuntimeError):
    pass

class EventStore:
    def __init__(self):
        self.events = {}  # aggregate_id -> list[EventEnvelope]

    def append(self, event):
        stream = self.events.setdefault(event.aggregate_id, [])
        expected_seq = stream[-1].sequence + 1 if stream else 1
        if event.sequence != expected_seq:
            raise ConcurrencyConflictError(
                f"Concurrency conflict for '{event.aggregate_id}': expected seq {expected_seq}, got {event.sequence}."
            )
        stream.append(event)

    def load_events(self, aggregate_id: str, after_sequence: int = 0) -> list:
        stream = self.events.get(aggregate_id, [])
        return [e for e in stream if e.sequence > after_sequence]
