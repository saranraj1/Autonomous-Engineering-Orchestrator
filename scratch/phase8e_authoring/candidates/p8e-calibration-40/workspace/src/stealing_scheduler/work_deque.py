"""Work deque with bottom push/pop and top steal."""

import threading
from collections import deque


class WorkDeque:
    """Double-ended work queue: owner uses bottom (LIFO), thieves steal top (FIFO)."""

    def __init__(self):
        self._items = deque()
        self._lock = threading.Lock()

    def push_bottom(self, task) -> None:
        with self._lock:
            self._items.append(task)

    def pop_bottom(self):
        with self._lock:
            # Defect: Pops top (FIFO) instead of bottom (LIFO)
            if self._items:
                return self._items.popleft()
            return None

    def steal_top(self):
        # Defect: Pops from bottom instead of top
        with self._lock:
            if self._items:
                return self._items.pop()
            return None

    def size(self) -> int:
        with self._lock:
            return len(self._items)
