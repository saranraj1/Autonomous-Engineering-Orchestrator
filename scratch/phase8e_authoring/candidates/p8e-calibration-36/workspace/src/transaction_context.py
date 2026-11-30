"""Transaction context tracking read timestamp, active snapshot table, and write sets."""

from enum import Enum

class TransactionStatus(Enum):
    ACTIVE = 1
    COMMITTED = 2
    ABORTED = 3

class TransactionContext:
    def __init__(self, tx_id: int, read_ts: int, active_snapshots: set[int] | None = None):
        # Defect: ignores active snapshots table and writes directly without buffering
        self.tx_id = tx_id
        self.read_ts = read_ts
        self.active_snapshots = set()
        self.status = TransactionStatus.ACTIVE
        self.write_set: dict[str, str | None] = {}
