"""Stream record data model."""
from dataclasses import dataclass, field

@dataclass
class StreamRecord:
    record_id: str
    version: int
    data: dict
    metadata: dict = field(default_factory=dict)
    errors: list = field(default_factory=list)
