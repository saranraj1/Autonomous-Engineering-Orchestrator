"""Online migration coordinator orchestrating lifecycle phases."""

from src.table_schema import TableSchema
from src.shadow_writer import ShadowWriter
from src.backfill_cursor import BackfillCursor

class MigrationSafetyError(Exception):
    pass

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
        if self.phase != "SHADOW_WRITE":
            raise MigrationSafetyError("Must start shadow writing before running backfill")
        self.cursor.run_backfill_batch(source_col, shadow_col)
        self.phase = "BACKFILL"

    def verify_parity(self, source_col: str, shadow_col: str) -> bool:
        for row_id, row in self.writer.storage.items():
            if shadow_col not in row:
                return False
            expected = self.cursor.writer.schema.has_shadow(shadow_col)
            if not expected:
                return False
        return True

    def cutover(self, source_col: str, shadow_col: str):
        if self.phase != "BACKFILL":
            raise MigrationSafetyError("Cannot cutover before completing backfill phase")
        if not self.verify_parity(source_col, shadow_col):
            raise MigrationSafetyError("Cutover rejected: parity verification failed (unmigrated rows detected)")
        self.phase = "CUTOVER"

    def read_effective_column(self, row_id: int, requested_col: str) -> str | None:
        row = self.writer.get_row(row_id)
        if not row:
            return None
        # In CUTOVER phase, if reading the migrated column, read shadow column
        if self.phase == "CUTOVER":
            for shadow_col, meta in self.schema.shadow_columns.items():
                if meta["source"] == requested_col and shadow_col in row:
                    return row[shadow_col]
        return row.get(requested_col)
