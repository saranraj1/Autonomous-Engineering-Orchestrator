"""Lock grant representation."""
class LockGrant:
    def __init__(self, tx_id: str, res_id: str):
        self.tx_id = tx_id
        self.res_id = res_id
        # Defect: lacks mode (SHARED vs EXCLUSIVE)
