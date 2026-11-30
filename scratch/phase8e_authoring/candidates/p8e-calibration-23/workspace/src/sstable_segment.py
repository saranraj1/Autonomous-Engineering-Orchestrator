"""Immutable SSTable on-disk segment representation."""

from src.sparse_index import SparseIndex

class SSTableSegment:
    def __init__(self, segment_id: int):
        self.segment_id = segment_id
        self.data = []
        self.index = SparseIndex()

    def write_segment(self, sorted_items: list[tuple[str, str]]):
        # Defect: does not store sorted items properly
        self.data = list(sorted_items)
        self.index.build_index(sorted_items)

    def get(self, key: str) -> str | None:
        for k, v in self.data:
            if k == key:
                return v
        return None
