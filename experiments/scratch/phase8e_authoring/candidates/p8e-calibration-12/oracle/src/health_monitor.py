"""Health check monitor notifying breaker and isolating faulty connections."""
from src.connection_state import ConnectionState

class HealthMonitor:
    def __init__(self, circuit_breaker):
        self.circuit_breaker = circuit_breaker

    def check_health(self, conn: dict, is_alive: bool, now: float):
        if not is_alive:
            conn["state"] = ConnectionState.FAULTY
            self.circuit_breaker.record_failure(now)
        else:
            if conn.get("state") == ConnectionState.FAULTY:
                conn["state"] = ConnectionState.IDLE
            self.circuit_breaker.record_success()
