"""Immutable SSTable on-disk segment representation."""

from src.sparse_index import SparseIndex

class SSTableSegment:
    def __init__(self, segment_id: int):
        self.segment_id = segment_id
        self.data = []
        self.index = SparseIndex()

    def write_segment(self, sorted_items: list[tuple[str, str]]):
        self.data = list(sorted_items)
        self.index.build_index(sorted_items)

    def get(self, key: str) -> str | None:
        offset = self.index.get_offset(key)
        if offset is not None and 0 <= offset < len(self.data):
            k, v = self.data[offset]
            if k == key:
                return v
        return None
