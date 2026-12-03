"""Version record header storing revision timestamps and undo chain pointer."""

class VersionRecord:
    def __init__(self, key: str, value: str | None, created_tx: int, created_ts: int):
        self.key = key
        self.value = value
        self.created_tx = created_tx
        self.created_ts = created_ts
        self.deleted_tx: int | None = None
        self.deleted_ts: int | None = None
        # Defect: lacks undo chain linking pointer
        self.prev: "VersionRecord | None" = None
