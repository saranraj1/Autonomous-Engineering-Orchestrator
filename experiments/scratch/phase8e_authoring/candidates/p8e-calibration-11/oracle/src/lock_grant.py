"""Lock grant with SHARED and EXCLUSIVE compatibility."""
class LockGrant:
    SHARED = "SHARED"
    EXCLUSIVE = "EXCLUSIVE"

    def __init__(self, tx_id: str, res_id: str, mode: str):
        self.tx_id = tx_id
        self.res_id = res_id
        self.mode = mode

    @staticmethod
    def are_compatible(existing_grants: list, requested_mode: str) -> bool:
        if not existing_grants:
            return True
        if requested_mode == LockGrant.EXCLUSIVE:
            return False
        # If requested is SHARED, all existing must be SHARED
        return all(g.mode == LockGrant.SHARED for g in existing_grants)
