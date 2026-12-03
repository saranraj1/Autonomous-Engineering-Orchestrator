"""Connection lifecycle states including draining and fault tracking."""
from enum import Enum

class ConnectionState(str, Enum):
    IDLE = "IDLE"
    IN_USE = "IN_USE"
    DRAINING = "DRAINING"
    CLOSED = "CLOSED"
    FAULTY = "FAULTY"
