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
        tx = TransactionContext(self._tx_counter, self._tx_counter)
        self._active_txs[tx.tx_id] = tx
        return tx

    def read(self, tx: TransactionContext, key: str) -> str | None:
        rec = self.undo_log.get_latest(key)
        return rec.value if rec else None

    def write(self, tx: TransactionContext, key: str, value: str) -> None:
        tx.write_set[key] = value

    def commit(self, tx: TransactionContext) -> None:
        for k, v in tx.write_set.items():
            rec = VersionRecord(k, v, tx.tx_id, tx.read_ts)
            self.undo_log.prepend_version(rec)
        tx.status = TransactionStatus.COMMITTED
        self._active_txs.pop(tx.tx_id, None)

    def rollback(self, tx: TransactionContext) -> None:
        tx.status = TransactionStatus.ABORTED
        self._active_txs.pop(tx.tx_id, None)

    def vacuum(self) -> int:
        # Defect: dummy vacuum does nothing
        return 0
