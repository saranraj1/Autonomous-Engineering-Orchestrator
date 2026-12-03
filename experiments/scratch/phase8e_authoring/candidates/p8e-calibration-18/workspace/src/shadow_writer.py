"""Synchronous write interceptor maintaining shadow columns."""

from src.table_schema import TableSchema
from src.record_codec import RecordCodec

class ShadowWriter:
    def __init__(self, schema: TableSchema):
        self.schema = schema
        self.storage = {}

    def insert(self, row_id: int, data: dict):
        self.storage[row_id] = dict(data)

    def update(self, row_id: int, updates: dict):
        # Defect: updates original column but neglects to shadow-write
        if row_id in self.storage:
            self.storage[row_id].update(updates)

    def get_row(self, row_id: int) -> dict | None:
        return self.storage.get(row_id)
