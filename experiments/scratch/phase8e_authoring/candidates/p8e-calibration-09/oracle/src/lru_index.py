"""LRU index maintaining recency and eviction tracking."""
from collections import OrderedDict

class LRUIndex:
    def __init__(self):
        self._map = OrderedDict()

    def record_access(self, key: str):
        if key in self._map:
            self._map.move_to_end(key)
        else:
            self._map[key] = True

    def get_eviction_candidate(self) -> str | None:
        if self._map:
            return next(iter(self._map))
        return None

    def remove(self, key: str):
        self._map.pop(key, None)
