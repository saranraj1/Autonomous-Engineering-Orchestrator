"""Health check pinger."""
class HealthMonitor:
    def __init__(self, circuit_breaker):
        self.circuit_breaker = circuit_breaker

    def check_health(self, conn, is_alive: bool, now: float = 0.0):
        if not is_alive:
            self.circuit_breaker.record_failure(now)
        else:
            self.circuit_breaker.record_success()
