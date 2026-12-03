"""Sparse index mapping keys to segment offsets."""

class SparseIndex:
    def __init__(self):
        self.index = {}

    def build_index(self, sorted_items: list[tuple[str, str]]):
        # Defect: maps all keys to offset 0
        for k, _ in sorted_items:
            self.index[k] = 0

    def get_offset(self, key: str) -> int | None:
        return self.index.get(key)
