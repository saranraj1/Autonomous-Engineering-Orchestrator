"""Central transactional MVCC store facade with snapshot isolation and vacuum."""

from src.transaction_context import TransactionContext, TransactionStatus
from src.version_record import VersionRecord
from src.undo_log import UndoLog
from src.isolation_engine import IsolationEngine, WriteConflictError

class MVCCStore:
    def __init__(self):
        self.undo_log = UndoLog()
        self._tx_counter = 0
        self._active_txs: dict[int, TransactionContext] = {}

    def begin(self) -> TransactionContext:
        self._tx_counter += 1
        active_ids = set(self._active_txs.keys())
        tx = TransactionContext(self._tx_counter, self._tx_counter, active_snapshots=active_ids)
        self._active_txs[tx.tx_id] = tx
        return tx

    def read(self, tx: TransactionContext, key: str) -> str | None:
        # Check transaction's own buffered writes first
        if key in tx.write_set:
            return tx.write_set[key]

        # Traverse undo log chain for snapshot visibility
        curr = self.undo_log.get_latest(key)
        while curr is not None:
            if IsolationEngine.is_visible(curr, tx):
                return curr.value
            curr = curr.prev
        return None

    def write(self, tx: TransactionContext, key: str, value: str | None) -> None:
        latest = self.undo_log.get_latest(key)
        IsolationEngine.check_write_conflict(latest, tx)
        tx.write_set[key] = value

    def commit(self, tx: TransactionContext) -> None:
        self._tx_counter += 1
        commit_ts = self._tx_counter
        # Re-check write-write conflict at commit boundary
        for k in tx.write_set.keys():
            latest = self.undo_log.get_latest(k)
            IsolationEngine.check_write_conflict(latest, tx)

        for k, v in tx.write_set.items():
            old_rec = self.undo_log.get_latest(k)
            if v is None:
                # Soft delete
                if old_rec:
                    old_rec.deleted_tx = tx.tx_id
                    old_rec.deleted_ts = commit_ts
            else:
                new_rec = VersionRecord(k, v, tx.tx_id, commit_ts)
                self.undo_log.prepend_version(new_rec)

        tx.status = TransactionStatus.COMMITTED
        self._active_txs.pop(tx.tx_id, None)

    def rollback(self, tx: TransactionContext) -> None:
        tx.write_set.clear()
        self.undo_log.rollback_tx(tx.tx_id)
        tx.status = TransactionStatus.ABORTED
        self._active_txs.pop(tx.tx_id, None)

    def vacuum(self) -> int:
        if not self._active_txs:
            min_active_ts = self._tx_counter + 1
        else:
            min_active_ts = min(tx.read_ts for tx in self._active_txs.values())
        return self.undo_log.prune_versions(min_active_ts)
