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
        token = OwnershipToken(f"tok_{resource_id}", owner_id, now + ttl_sec)
        self.active_leases[resource_id] = token
        return token

    def release(self, resource_id: str, token: OwnershipToken):
        # Defect: releases resource without validating token ownership or validity
        if resource_id in self.active_leases:
            del self.active_leases[resource_id]
            self.available.append(resource_id)

    def trigger_reap(self, now: float) -> int:
        return 0
