"""Persistent backing storage store."""

class StorageBackend:
    def __init__(self):
        self._store = {}
        self.read_count = 0
        self.write_count = 0

    def read(self, key: str) -> str | None:
        self.read_count += 1
        return self._store.get(key)

    def write(self, key: str, value: str):
        self.write_count += 1
        self._store[key] = value

    def get_raw(self, key: str) -> str | None:
        return self._store.get(key)
