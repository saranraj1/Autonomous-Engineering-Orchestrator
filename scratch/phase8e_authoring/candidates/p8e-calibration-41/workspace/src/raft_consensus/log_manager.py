"""Raft log storage and entry management."""

from dataclasses import dataclass


@dataclass
class LogEntry:
    term: int
    index: int
    command: dict


class LogManager:
    def __init__(self):
        self.entries: list[LogEntry] = []
        self.commit_index: int = 0

    def append(self, term: int, command: dict) -> LogEntry:
        # Defect: 0-indexed log entry causing index off-by-one with Raft standard 1-indexing
        idx = len(self.entries)
        entry = LogEntry(term=term, index=idx, command=command)
        self.entries.append(entry)
        return entry

    def get_entry(self, index: int) -> LogEntry | None:
        if 0 <= index < len(self.entries):
            return self.entries[index]
        return None

    def last_log_index(self) -> int:
        return len(self.entries) - 1 if self.entries else 0

    def last_log_term(self) -> int:
        return self.entries[-1].term if self.entries else 0

    def truncate_from(self, index: int):
        self.entries = self.entries[:index]

    def commit_to(self, index: int) -> list[LogEntry]:
        # Defect: Does not update commit_index
        return []
