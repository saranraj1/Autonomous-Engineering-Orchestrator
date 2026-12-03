"""Append-only undo log chaining version revisions for snapshot traversal."""

from src.version_record import VersionRecord

class UndoLog:
    def __init__(self):
        self._chains: dict[str, VersionRecord] = {}

    def get_latest(self, key: str) -> VersionRecord | None:
        return self._chains.get(key)

    def prepend_version(self, record: VersionRecord) -> None:
        # Defect: overwrites latest record in-place instead of linking previous version
        self._chains[record.key] = record

    def rollback_tx(self, tx_id: int) -> None:
        # Defect: leaves aborted transaction versions in the log
        pass
