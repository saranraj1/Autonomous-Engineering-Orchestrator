"""LSM storage engine coordinating WAL, memtable, and SSTable flush."""

from src.wal_logger import WALLogger
from src.memtable import MemTable
from src.sstable_segment import SSTableSegment

class LSMEngine:
    def __init__(self, max_memtable_size: int = 3):
        self.wal = WALLogger()
        self.memtable = MemTable(max_memtable_size)
        self.segments = []
        self.next_segment_id = 1

    def put(self, key: str, value: str):
        self.wal.append(key, value)
        self.memtable.put(key, value)
        if self.memtable.should_flush():
            self._flush_memtable()

    def _flush_memtable(self):
        sorted_items = self.memtable.get_sorted_items()
        seg = SSTableSegment(self.next_segment_id)
        self.next_segment_id += 1
        seg.write_segment(sorted_items)
        self.segments.append(seg)
        self.memtable.clear()
        self.wal.clear()

    def get(self, key: str) -> str | None:
        val = self.memtable.get(key)
        if val is not None:
            return val
        for seg in reversed(self.segments):
            res = seg.get(key)
            if res is not None:
                return res
        return None

    def recover_from_wal(self):
        for k, v in self.wal.replay():
            self.memtable.put(k, v)
