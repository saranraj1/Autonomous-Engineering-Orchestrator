"""Write-Ahead Log (WAL) appender and replayer."""

import json

class WALLogger:
    def __init__(self):
        self.records = []

    def append(self, key: str, value: str):
        # Defect: does not serialize records cleanly or track sequence
        self.records.append({"k": key, "v": value})

    def replay(self) -> list[tuple[str, str]]:
        return [(r["k"], r["v"]) for r in self.records]

    def clear(self):
        # Defect: fails to clear log on flush
        pass
