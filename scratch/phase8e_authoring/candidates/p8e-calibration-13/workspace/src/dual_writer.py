"""Dual-writing coordinator."""
class DualWriter:
    def __init__(self, store_v1, store_v2, adapter):
        self.store_v1 = store_v1
        self.store_v2 = store_v2
        self.adapter = adapter
        self.divergences = []

    def write_v1(self, u1):
        self.store_v1[u1.user_id] = u1
        # Defect: does not write shadow v2

    def write_v2(self, u2):
        self.store_v2[u2.id] = u2
        # Defect: does not write shadow v1
