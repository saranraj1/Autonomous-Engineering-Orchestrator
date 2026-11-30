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
        # Defect: does not trigger flush when memtable exceeds threshold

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
