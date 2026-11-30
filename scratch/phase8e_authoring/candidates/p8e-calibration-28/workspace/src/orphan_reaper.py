"""Orphaned handle scanner and reclaimer."""

class OrphanReaper:
    def __init__(self):
        pass

    def scan_and_reclaim(self, active_leases: dict, now: float) -> list[str]:
        # Defect: returns empty list, never reclaiming expired leases
        return []
