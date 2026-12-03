"""Event envelope data structure."""
from dataclasses import dataclass

@dataclass
class EventEnvelope:
    aggregate_id: str
    sequence: int
    event_type: str
    data: dict
