"""Snapshot isolation visibility rules and write-write conflict detection."""

from src.version_record import VersionRecord
from src.transaction_context import TransactionContext

class MVCCError(Exception):
    pass

class WriteConflictError(MVCCError):
    pass

class IsolationEngine:
    @staticmethod
    def is_visible(record: VersionRecord, tx: TransactionContext) -> bool:
        # Defect: dirty reads uncommitted writes from other transactions
        return True

    @staticmethod
    def check_write_conflict(latest: VersionRecord | None, tx: TransactionContext) -> None:
        # Defect: ignores write-write conflicts, allows silent overwrites
        pass
