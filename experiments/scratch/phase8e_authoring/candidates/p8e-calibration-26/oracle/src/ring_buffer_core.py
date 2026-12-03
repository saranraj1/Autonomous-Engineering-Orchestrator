"""Circular ring buffer with pointer tracking."""

class RingBufferCore:
    def __init__(self, capacity: int):
        self.capacity = capacity
        self.slots = [None] * capacity
        self.head = 0
        self.tail = 0
        self.count = 0

    def push(self, item) -> bool:
        if self.count >= self.capacity:
            return False
        self.slots[self.tail] = item
        self.tail = (self.tail + 1) % self.capacity
        self.count += 1
        return True

    def pop(self):
        if self.count == 0:
            return None
        val = self.slots[self.head]
        self.slots[self.head] = None
        self.head = (self.head + 1) % self.capacity
        self.count -= 1
        return val

    def size(self) -> int:
        return self.count

    def is_full(self) -> bool:
        return self.count >= self.capacity
