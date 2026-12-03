"""Circular ring buffer with pointer tracking."""

class RingBufferCore:
    def __init__(self, capacity: int):
        self.capacity = capacity
        self.items = []

    def push(self, item) -> bool:
        # Defect: appends indefinitely, ignoring capacity bound
        self.items.append(item)
        return True

    def pop(self):
        if not self.items:
            return None
        return self.items.pop(0)

    def size(self) -> int:
        return len(self.items)

    def is_full(self) -> bool:
        return False
