"""Heartbeat worker auto-renewing active leases."""
from src.lease import LeaseState

class HeartbeatWorker:
    def __init__(self, lock_manager):
        self.lock_manager = lock_manager
        self.active_leases = []

    def register(self, lease):
        self.active_leases.append(lease)

    def heartbeat_tick(self, extend_seconds: float):
        for lease in list(self.active_leases):
            if lease.state == LeaseState.ACQUIRED:
                ok = self.lock_manager.renew(lease, extend_seconds)
                if not ok:
                    lease.state = LeaseState.EXPIRED
                    self.active_leases.remove(lease)
