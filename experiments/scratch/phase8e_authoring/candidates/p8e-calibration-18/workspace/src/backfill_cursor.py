"""Batch backfill cursor migrating legacy rows."""

from src.shadow_writer import ShadowWriter
from src.record_codec import RecordCodec

class BackfillCursor:
    def __init__(self, writer: ShadowWriter):
        self.writer = writer
        self.migrated_count = 0

    def run_backfill_batch(self, source_col: str, shadow_col: str, batch_size: int = 10) -> int:
        count = 0
        for row_id, row in list(self.writer.storage.items()):
            # Defect: blindly overwrites shadow column even if already shadow-written by live write
            val = row.get(source_col)
            if val is not None:
                row[shadow_col] = RecordCodec.transform_value(val)
                count += 1
        self.migrated_count += count
        return count
