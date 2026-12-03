"""Connection pool with circuit breaker protection and graceful drain."""
from src.connection_state import ConnectionState
from src.circuit_breaker import CircuitBreaker
from src.health_monitor import HealthMonitor

class CircuitOpenError(RuntimeError):
    pass

class PoolClosedError(RuntimeError):
    pass

class ConnectionPool:
    def __init__(self, max_size: int = 5, reset_timeout: float = 30.0):
        self.max_size = max_size
        self.breaker = CircuitBreaker(failure_threshold=3, reset_timeout=reset_timeout)
        self.monitor = HealthMonitor(self.breaker)
        self.connections = []
        self.is_draining = False

    def acquire(self, now: float = 0.0) -> dict:
        if self.is_draining:
            raise PoolClosedError("Pool is currently draining and cannot accept new leases.")
        if not self.breaker.can_attempt(now):
            raise CircuitOpenError(f"Circuit breaker is {self.breaker.state}; requests denied.")

        # Re-use IDLE connection
        for c in self.connections:
            if c["state"] == ConnectionState.IDLE:
                c["state"] = ConnectionState.IN_USE
                return c

        if len(self.connections) < self.max_size:
            conn = {"id": len(self.connections) + 1, "state": ConnectionState.IN_USE}
            self.connections.append(conn)
            return conn

        raise RuntimeError("Pool capacity exhausted.")

    def release(self, conn: dict):
        if conn["state"] == ConnectionState.IN_USE:
            conn["state"] = ConnectionState.DRAINING if self.is_draining else ConnectionState.IDLE
        elif conn["state"] == ConnectionState.DRAINING:
            conn["state"] = ConnectionState.CLOSED

    def drain(self):
        self.is_draining = True
        for c in self.connections:
            if c["state"] == ConnectionState.IDLE:
                c["state"] = ConnectionState.CLOSED
            elif c["state"] == ConnectionState.IN_USE:
                c["state"] = ConnectionState.DRAINING

    def active_leases_count(self) -> int:
        return sum(1 for c in self.connections if c["state"] in (ConnectionState.IN_USE, ConnectionState.DRAINING))
