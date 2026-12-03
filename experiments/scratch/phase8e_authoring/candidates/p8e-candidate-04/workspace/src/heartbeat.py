"""Heartbeat worker auto-renewing active leases."""
from src.lease import LeaseState

class HeartbeatWorker:
    def __init__(self, lock_manager):
        self.lock_manager = lock_manager
        self.active_leases = []

    def register(self, lease):
        self.active_leases.append(lease)

    def heartbeat_tick(self, extend_seconds: float):
        # Bug: fails to update lease.expires_at on the lease object directly
        for lease in list(self.active_leases):
            if lease.state == LeaseState.ACQUIRED:
                self.lock_manager.renew(lease, extend_seconds)
