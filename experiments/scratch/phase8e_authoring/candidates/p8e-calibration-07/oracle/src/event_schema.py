"""Event data structure with attributes and priority."""
from dataclasses import dataclass, field

@dataclass
class Event:
    event_id: str
    topic: str
    payload: dict
    attributes: dict = field(default_factory=dict)
    priority: int = 0
