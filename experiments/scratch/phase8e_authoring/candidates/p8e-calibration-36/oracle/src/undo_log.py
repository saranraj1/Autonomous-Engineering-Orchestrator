"""Append-only undo log chaining version revisions for snapshot traversal."""

from src.version_record import VersionRecord

class UndoLog:
    def __init__(self):
        self._chains: dict[str, VersionRecord] = {}

    def get_latest(self, key: str) -> VersionRecord | None:
        return self._chains.get(key)

    def prepend_version(self, record: VersionRecord) -> None:
        old_latest = self._chains.get(record.key)
        record.prev = old_latest
        self._chains[record.key] = record

    def rollback_tx(self, tx_id: int) -> None:
        for k in list(self._chains.keys()):
            curr = self._chains[k]
            prev_node = None
            while curr is not None:
                if curr.created_tx == tx_id:
                    # Unwind this version
                    if prev_node is None:
                        self._chains[k] = curr.prev
                    else:
                        prev_node.prev = curr.prev
                    curr = curr.prev
                elif curr.deleted_tx == tx_id:
                    # Clear deletion mark
                    curr.deleted_tx = None
                    curr.deleted_ts = None
                    prev_node = curr
                    curr = curr.prev
                else:
                    prev_node = curr
                    curr = curr.prev
            if self._chains[k] is None:
                del self._chains[k]

    def prune_versions(self, min_active_ts: int) -> int:
        pruned_count = 0
        for k in list(self._chains.keys()):
            curr = self._chains[k]
            # Find the newest version committed strictly before min_active_ts
            # Everything older than this version is invisible to all active snapshots
            prev_seen = None
            found_visible_anchor = False
            while curr is not None:
                if curr.created_ts < min_active_ts:
                    if not found_visible_anchor:
                        found_visible_anchor = True
                        prev_seen = curr
                        curr = curr.prev
                    else:
                        # Dead version! Truncate the chain here
                        pruned_count += 1
                        prev_seen.prev = None
                        curr = None
                else:
                    prev_seen = curr
                    curr = curr.prev
        return pruned_count
