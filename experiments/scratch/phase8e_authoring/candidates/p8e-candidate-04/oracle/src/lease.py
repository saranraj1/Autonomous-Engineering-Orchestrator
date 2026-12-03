"""Lease state representation."""
from enum import Enum

class LeaseState(str, Enum):
    ACQUIRED = "ACQUIRED"
    EXPIRED = "EXPIRED"
    RELEASED = "RELEASED"

class Lease:
    def __init__(self, key: str, expires_at: float, fencing_token: int):
        self.key = key
        self.expires_at = expires_at
        self.fencing_token = fencing_token
        self.state = LeaseState.ACQUIRED
