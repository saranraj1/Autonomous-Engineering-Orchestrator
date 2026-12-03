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
        idx = len(self.entries) + 1
        entry = LogEntry(term=term, index=idx, command=command)
        self.entries.append(entry)
        return entry

    def get_entry(self, index: int) -> LogEntry | None:
        if 1 <= index <= len(self.entries):
            return self.entries[index - 1]
        return None

    def last_log_index(self) -> int:
        return len(self.entries)

    def last_log_term(self) -> int:
        return self.entries[-1].term if self.entries else 0

    def truncate_from(self, index: int):
        if 1 <= index <= len(self.entries):
            self.entries = self.entries[:index - 1]

    def commit_to(self, index: int) -> list[LogEntry]:
        if index < self.commit_index:
            raise ValueError(f"Cannot regress commit index from {self.commit_index} to {index}")
        target = min(index, len(self.entries))
        start = self.commit_index
        self.commit_index = target
        return self.entries[start:target]
