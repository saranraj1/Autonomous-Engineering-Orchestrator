"""In-memory sorted key-value buffer."""

class MemTable:
    def __init__(self, max_entries: int = 3):
        self.max_entries = max_entries
        self._data = {}

    def put(self, key: str, value: str):
        self._data[key] = value

    def get(self, key: str) -> str | None:
        return self._data.get(key)

    def should_flush(self) -> bool:
        # Defect: always returns False, never triggering flush to SSTable
        return False

    def get_sorted_items(self) -> list[tuple[str, str]]:
        return sorted(self._data.items())

    def clear(self):
        self._data.clear()
