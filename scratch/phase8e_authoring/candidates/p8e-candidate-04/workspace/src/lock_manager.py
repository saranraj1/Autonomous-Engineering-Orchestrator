"""Leased lock manager."""
from src.lease import Lease, LeaseState

class LockManager:
    def __init__(self, clock):
        self.clock = clock
        self.locks = {}  # key -> Lease
        self._token_counter = 0

    def acquire(self, key: str, ttl: float) -> Lease | None:
        now = self.clock.time()
        if key in self.locks:
            curr = self.locks[key]
            # Bug: does not check if current lease is expired before rejecting
            if curr.state == LeaseState.ACQUIRED:
                return None

        self._token_counter += 1
        lease = Lease(key=key, expires_at=now + ttl, fencing_token=self._token_counter)
        self.locks[key] = lease
        return lease

    def renew(self, lease: Lease, extend_seconds: float) -> bool:
        now = self.clock.time()
        if lease.key not in self.locks:
            return False
        curr = self.locks[lease.key]
        if curr != lease:
            return False
        # Bug: does not check if lease already expired at current time
        curr.expires_at = now + extend_seconds
        return True

    def release(self, lease: Lease) -> bool:
        if lease.key not in self.locks:
            return False
        curr = self.locks[lease.key]
        # Bug: allows an expired lease to release a lock that might have been re-acquired
        del self.locks[lease.key]
        lease.state = LeaseState.RELEASED
        return True
