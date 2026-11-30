"""Connection pool manager."""
from src.connection_state import ConnectionState
from src.circuit_breaker import CircuitBreaker
from src.health_monitor import HealthMonitor

class ConnectionPool:
    def __init__(self, max_size: int = 5):
        self.max_size = max_size
        self.breaker = CircuitBreaker()
        self.monitor = HealthMonitor(self.breaker)
        self.connections = []

    def acquire(self, now: float = 0.0):
        # Defect: does not verify circuit breaker, ignores drain state
        conn = {"id": len(self.connections) + 1, "state": ConnectionState.IN_USE}
        self.connections.append(conn)
        return conn

    def release(self, conn):
        conn["state"] = ConnectionState.IDLE

    def close(self):
        for c in self.connections:
            c["state"] = ConnectionState.CLOSED
