"""Dual-writing coordinator with shadow synchronization and divergence audit."""
class DualWriter:
    def __init__(self, store_v1: dict, store_v2: dict, adapter):
        self.store_v1 = store_v1
        self.store_v2 = store_v2
        self.adapter = adapter
        self.divergences = []

    def write_v1(self, u1):
        self.store_v1[u1.user_id] = u1
        # Shadow write to V2
        try:
            u2 = self.adapter.v1_to_v2(u1)
            self.store_v2[u2.id] = u2
        except Exception as e:
            self.divergences.append({"id": u1.user_id, "direction": "v1->v2", "error": str(e)})

    def write_v2(self, u2):
        self.store_v2[u2.id] = u2
        # Shadow write to V1
        try:
            u1 = self.adapter.v2_to_v1(u2)
            self.store_v1[u1.user_id] = u1
        except Exception as e:
            self.divergences.append({"id": u2.id, "direction": "v2->v1", "error": str(e)})
