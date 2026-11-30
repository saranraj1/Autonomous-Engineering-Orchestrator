"""Reservoir storage buffer maintaining fixed capacity."""


class ReservoirBuffer:
    """Internal bounded buffer storing sampled elements."""

    def __init__(self, capacity: int):
        if capacity <= 0:
            raise ValueError("Capacity must be positive")
        self.capacity = capacity
        self._items: list[str] = []

    def is_full(self) -> bool:
        return len(self._items) >= self.capacity

    def append(self, item: str) -> None:
        if len(self._items) >= self.capacity:
            raise OverflowError("Reservoir capacity exceeded")
        self._items.append(item)

    def replace_at(self, index: int, item: str) -> None:
        if not (0 <= index < len(self._items)):
            raise IndexError(f"Index {index} out of bounds for buffer of size {len(self._items)}")
        self._items[index] = item

    def get_items(self) -> list[str]:
        return list(self._items)

    def size(self) -> int:
        return len(self._items)
