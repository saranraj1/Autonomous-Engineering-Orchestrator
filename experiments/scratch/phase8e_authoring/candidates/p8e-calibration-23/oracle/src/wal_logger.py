"""Write-Ahead Log (WAL) appender and replayer."""

import zlib

class WALLogger:
    def __init__(self):
        self.records = []

    def append(self, key: str, value: str):
        payload = f"{key}:{value}".encode("utf-8")
        crc = zlib.crc32(payload) & 0xFFFFFFFF
        self.records.append({"key": key, "val": value, "crc": crc})

    def replay(self) -> list[tuple[str, str]]:
        recovered = []
        for r in self.records:
            payload = f"{r['key']}:{r['val']}".encode("utf-8")
            if (zlib.crc32(payload) & 0xFFFFFFFF) == r["crc"]:
                recovered.append((r["key"], r["val"]))
        return recovered

    def clear(self):
        self.records.clear()
