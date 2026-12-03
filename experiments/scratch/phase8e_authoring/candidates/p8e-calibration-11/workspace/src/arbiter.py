"""Lock arbiter coordinating resource access."""
from src.lock_grant import LockGrant
from src.wait_for_detector import WaitForDetector

class LockArbiter:
    def __init__(self):
        self.grants = {}  # res_id -> LockGrant
        self.detector = WaitForDetector()

    def acquire(self, tx_id: str, res_id: str, mode: str = "EXCLUSIVE") -> bool:
        # Defect: ignores mode, does not detect deadlocks
        if res_id in self.grants:
            return False
        self.grants[res_id] = LockGrant(tx_id, res_id)
        return True

    def release(self, tx_id: str, res_id: str):
        if res_id in self.grants and self.grants[res_id].tx_id == tx_id:
            del self.grants[res_id]
