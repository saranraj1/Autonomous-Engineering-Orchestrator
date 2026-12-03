"""Lock arbiter coordinating shared/exclusive locks and resolving deadlocks."""
from src.lock_grant import LockGrant
from src.wait_for_detector import WaitForDetector

class DeadlockException(Exception):
    def __init__(self, victim_tx: str, cycle: list):
        super().__init__(f"Deadlock detected involving cycle {cycle}. Aborted victim '{victim_tx}'.")
        self.victim_tx = victim_tx
        self.cycle = cycle

class LockArbiter:
    def __init__(self):
        self.grants = {}  # res_id -> list[LockGrant]
        self.held_by_tx = {}  # tx_id -> set(res_id)
        self.detector = WaitForDetector()

    def acquire(self, tx_id: str, res_id: str, mode: str = LockGrant.EXCLUSIVE) -> bool:
        existing = self.grants.get(res_id, [])
        if LockGrant.are_compatible(existing, mode):
            grant = LockGrant(tx_id, res_id, mode)
            self.grants.setdefault(res_id, []).append(grant)
            self.held_by_tx.setdefault(tx_id, set()).add(res_id)
            return True

        # Conflict: register wait-for edges
        for g in existing:
            self.detector.add_wait(tx_id, g.tx_id)

        cycle = self.detector.find_cycle()
        if cycle:
            # Abort the requesting tx as victim
            self.abort_tx(tx_id)
            raise DeadlockException(victim_tx=tx_id, cycle=cycle)

        return False

    def release(self, tx_id: str, res_id: str):
        if res_id in self.grants:
            self.grants[res_id] = [g for g in self.grants[res_id] if g.tx_id != tx_id]
            if not self.grants[res_id]:
                del self.grants[res_id]
        if tx_id in self.held_by_tx:
            self.held_by_tx[tx_id].discard(res_id)

    def abort_tx(self, tx_id: str):
        held = list(self.held_by_tx.get(tx_id, set()))
        for res_id in held:
            self.release(tx_id, res_id)
        self.held_by_tx.pop(tx_id, None)
        self.detector.remove_tx(tx_id)
