"""Wait-for graph deadlock detector."""
class WaitForDetector:
    def __init__(self):
        self.wait_edges = {}  # tx_waiting -> set(tx_holding)

    def add_wait(self, tx_waiting: str, tx_holding: str):
        self.wait_edges.setdefault(tx_waiting, set()).add(tx_holding)

    def remove_wait(self, tx_waiting: str, tx_holding: str):
        if tx_waiting in self.wait_edges:
            self.wait_edges[tx_waiting].discard(tx_holding)

    def find_cycle(self) -> list:
        # Defect: stubbed, never detects cycles
        return []
