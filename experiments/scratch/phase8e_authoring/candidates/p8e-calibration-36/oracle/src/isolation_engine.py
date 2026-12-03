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
        # Case 1: Created by current transaction itself
        if record.created_tx == tx.tx_id:
            # Visible unless deleted by current transaction
            return record.deleted_tx != tx.tx_id

        # Case 2: Created by a transaction that was active when this transaction began -> Invisible
        if record.created_tx in tx.active_snapshots:
            return False

        # Case 3: Created after this transaction's read timestamp -> Invisible
        if record.created_ts > tx.read_ts:
            return False

        # Case 4: Record was deleted
        if record.deleted_ts is not None:
            # If deleted by current transaction, invisible
            if record.deleted_tx == tx.tx_id:
                return False
            # If deleter was active at snapshot or committed after read_ts, delete is invisible (record remains visible)
            if record.deleted_tx in tx.active_snapshots or record.deleted_ts > tx.read_ts:
                return True
            # Otherwise, deletion is visible -> record is dead
            return False

        return True

    @staticmethod
    def check_write_conflict(latest: VersionRecord | None, tx: TransactionContext) -> None:
        if latest is None:
            return
        # First-committer-wins rule:
        # If latest committed version was committed after this transaction's read_ts, or created by concurrent tx
        if latest.created_tx != tx.tx_id:
            if latest.created_ts > tx.read_ts or latest.created_tx in tx.active_snapshots:
                raise WriteConflictError(
                    f"Write-write conflict on key '{latest.key}': updated by concurrent transaction {latest.created_tx}"
                )
            if latest.deleted_ts is not None and (latest.deleted_ts > tx.read_ts or latest.deleted_tx in tx.active_snapshots):
                raise WriteConflictError(
                    f"Write-write conflict on key '{latest.key}': deleted by concurrent transaction {latest.deleted_tx}"
                )
