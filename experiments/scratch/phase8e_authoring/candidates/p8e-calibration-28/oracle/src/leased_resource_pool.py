"""Leased resource pool coordinator."""

from src.ownership_token import OwnershipToken
from src.orphan_reaper import OrphanReaper

class UnauthorizedReleaseError(Exception):
    pass

class LeasedResourcePool:
    def __init__(self, resource_ids: list[str]):
        self.available = list(resource_ids)
        self.active_leases = {}
        self.reaper = OrphanReaper()

    def acquire(self, resource_id: str, owner_id: str, ttl_sec: float, now: float) -> OwnershipToken | None:
        if resource_id not in self.available:
            return None
        self.available.remove(resource_id)
        token = OwnershipToken(f"tok_{resource_id}_{owner_id}", owner_id, now + ttl_sec)
        self.active_leases[resource_id] = token
        return token

    def release(self, resource_id: str, token: OwnershipToken):
        current_token = self.active_leases.get(resource_id)
        if current_token is None or not current_token.matches(token):
            raise UnauthorizedReleaseError(f"Caller does not hold valid lease for resource '{resource_id}'")
        del self.active_leases[resource_id]
        self.available.append(resource_id)

    def trigger_reap(self, now: float) -> int:
        expired = self.reaper.scan_and_reclaim(self.active_leases, now)
        for rid in expired:
            del self.active_leases[rid]
            self.available.append(rid)
        return len(expired)

    def is_available(self, resource_id: str) -> bool:
        return resource_id in self.available
