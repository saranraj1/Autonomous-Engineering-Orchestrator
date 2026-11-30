"""Event envelope data structure with timestamp."""
from dataclasses import dataclass
import time

@dataclass
class EventEnvelope:
    aggregate_id: str
    sequence: int
    event_type: str
    data: dict
    timestamp: float = 0.0
