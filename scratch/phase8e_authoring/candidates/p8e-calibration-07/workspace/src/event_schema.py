"""Event data structure."""
from dataclasses import dataclass, field

@dataclass
class Event:
    event_id: str
    topic: str
    payload: dict
    # Defect: missing attributes dictionary and priority integer
