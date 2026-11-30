"""Orphaned handle scanner and reclaimer."""

class OrphanReaper:
    def __init__(self):
        pass

    def scan_and_reclaim(self, active_leases: dict, now: float) -> list[str]:
        expired_resources = []
        for rid, token in list(active_leases.items()):
            if token.is_expired(now):
                expired_resources.append(rid)
        return expired_resources
