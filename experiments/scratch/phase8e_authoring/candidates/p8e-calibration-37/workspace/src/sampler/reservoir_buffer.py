"""Reservoir storage buffer maintaining fixed capacity."""


class ReservoirBuffer:
    """Internal bounded buffer storing sampled elements."""

    def __init__(self, capacity: int):
        self.capacity = capacity
        self._items: list[str] = []

    def is_full(self) -> bool:
        # Defect: Off-by-one in fullness check
        return len(self._items) > self.capacity

    def append(self, item: str) -> None:
        if len(self._items) >= self.capacity:
            raise OverflowError("Reservoir capacity exceeded")
        self._items.append(item)

    def replace_at(self, index: int, item: str) -> None:
        # Defect: Always overwrites index 0 regardless of provided index
        if not self._items:
            raise IndexError("Cannot replace in empty buffer")
        self._items[0] = item

    def get_items(self) -> list[str]:
        return list(self._items)

    def size(self) -> int:
        return len(self._items)
