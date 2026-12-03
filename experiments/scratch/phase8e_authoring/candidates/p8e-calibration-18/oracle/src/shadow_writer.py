"""Synchronous write interceptor maintaining shadow columns."""

from src.table_schema import TableSchema
from src.record_codec import RecordCodec

class ShadowWriter:
    def __init__(self, schema: TableSchema):
        self.schema = schema
        self.storage = {}

    def insert(self, row_id: int, data: dict):
        row = dict(data)
        # Mirror writes to all active shadow columns
        for shadow_col, meta in self.schema.shadow_columns.items():
            src_col = meta["source"]
            if src_col in row:
                row[shadow_col] = RecordCodec.transform_value(row[src_col])
        self.storage[row_id] = row

    def update(self, row_id: int, updates: dict):
        if row_id in self.storage:
            row = self.storage[row_id]
            row.update(updates)
            # Re-mirror any updated source columns to their shadow columns
            for shadow_col, meta in self.schema.shadow_columns.items():
                src_col = meta["source"]
                if src_col in updates:
                    row[shadow_col] = RecordCodec.transform_value(updates[src_col])

    def get_row(self, row_id: int) -> dict | None:
        return self.storage.get(row_id)
