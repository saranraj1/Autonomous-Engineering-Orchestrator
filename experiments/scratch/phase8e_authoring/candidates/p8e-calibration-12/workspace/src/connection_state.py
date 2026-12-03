"""Connection lifecycle states."""
from enum import Enum

class ConnectionState(str, Enum):
    IDLE = "IDLE"
    IN_USE = "IN_USE"
    CLOSED = "CLOSED"
    # Defect: missing DRAINING and FAULTY
