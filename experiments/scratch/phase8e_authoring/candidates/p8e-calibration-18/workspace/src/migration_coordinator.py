"""Online migration coordinator orchestrating lifecycle phases."""

from src.table_schema import TableSchema
from src.shadow_writer import ShadowWriter
from src.backfill_cursor import BackfillCursor

class MigrationCoordinator:
    def __init__(self, schema: TableSchema):
        self.schema = schema
        self.writer = ShadowWriter(schema)
        self.cursor = BackfillCursor(self.writer)
        self.phase = "INIT"

    def start_shadow_writing(self, source_col: str, shadow_col: str):
        self.schema.add_shadow_column(source_col, shadow_col, "TEXT")
        self.phase = "SHADOW_WRITE"

    def execute_backfill(self, source_col: str, shadow_col: str):
        self.cursor.run_backfill_batch(source_col, shadow_col)
        self.phase = "BACKFILL"

    def cutover(self, source_col: str, shadow_col: str):
        # Defect: permits cutover without checking parity or unmigrated rows
        self.phase = "CUTOVER"
