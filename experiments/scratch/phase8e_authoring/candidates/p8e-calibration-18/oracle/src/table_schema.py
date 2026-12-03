"""Table schema definitions with shadow column metadata."""

class TableSchema:
    def __init__(self, table_name: str):
        self.table_name = table_name
        self.columns = {"id": "INT", "email": "TEXT"}
        self.shadow_columns = {}

    def add_shadow_column(self, original_col: str, shadow_col: str, col_type: str):
        self.shadow_columns[shadow_col] = {"source": original_col, "type": col_type}

    def has_shadow(self, col: str) -> bool:
        return col in self.shadow_columns

    def get_source_column(self, shadow_col: str) -> str | None:
        entry = self.shadow_columns.get(shadow_col)
        return entry["source"] if entry else None
