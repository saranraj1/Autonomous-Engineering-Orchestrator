"""LRU recency index."""
class LRUIndex:
    def __init__(self):
        self.keys = []

    def record_access(self, key: str):
        if key in self.keys:
            self.keys.remove(key)
        self.keys.append(key)

    def get_eviction_candidate(self) -> str | None:
        if self.keys:
            return self.keys[0]
        return None

    def remove(self, key: str):
        if key in self.keys:
            self.keys.remove(key)
