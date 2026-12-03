"""Sparse index mapping keys to segment offsets."""

class SparseIndex:
    def __init__(self):
        self.index = {}

    def build_index(self, sorted_items: list[tuple[str, str]]):
        # Store index offsets for every entry in sorted order
        for idx, (k, _) in enumerate(sorted_items):
            self.index[k] = idx

    def get_offset(self, key: str) -> int | None:
        return self.index.get(key)
