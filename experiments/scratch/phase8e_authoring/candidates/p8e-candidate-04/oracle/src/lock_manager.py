"""Leased lock manager enforcing TTL and fencing."""
from src.lease import Lease, LeaseState

class LockManager:
    def __init__(self, clock):
        self.clock = clock
        self.locks = {}  # key -> Lease
        self._token_counter = 0

    def _purge_if_expired(self, key: str):
        if key in self.locks:
            curr = self.locks[key]
            if self.clock.time() >= curr.expires_at:
                curr.state = LeaseState.EXPIRED
                del self.locks[key]

    def acquire(self, key: str, ttl: float) -> Lease | None:
        self._purge_if_expired(key)
        if key in self.locks:
            return None

        self._token_counter += 1
        now = self.clock.time()
        lease = Lease(key=key, expires_at=now + ttl, fencing_token=self._token_counter)
        self.locks[key] = lease
        return lease

    def renew(self, lease: Lease, extend_seconds: float) -> bool:
        self._purge_if_expired(lease.key)
        if lease.key not in self.locks:
            lease.state = LeaseState.EXPIRED
            return False
        curr = self.locks[lease.key]
        if curr != lease or curr.state != LeaseState.ACQUIRED:
            lease.state = LeaseState.EXPIRED
            return False
        now = self.clock.time()
        curr.expires_at = now + extend_seconds
        lease.expires_at = curr.expires_at
        return True

    def release(self, lease: Lease) -> bool:
        self._purge_if_expired(lease.key)
        if lease.key not in self.locks:
            return False
        curr = self.locks[lease.key]
        if curr != lease:
            return False
        del self.locks[lease.key]
        lease.state = LeaseState.RELEASED
        return True
