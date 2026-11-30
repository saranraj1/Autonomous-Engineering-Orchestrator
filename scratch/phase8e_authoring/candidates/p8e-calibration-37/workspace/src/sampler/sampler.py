"""Stream ingestion facade for reservoir sampling."""

from src.sampler.reservoir_buffer import ReservoirBuffer
from src.sampler.probability_engine import ProbabilityEngine


class StreamSampler:
    """Consumes an unbounded stream and maintains a uniform random sample of size K."""

    def __init__(self, capacity: int, seed: int | None = 42):
        if capacity <= 0:
            raise ValueError("Capacity must be positive integer")
        self.capacity = capacity
        self.engine = ProbabilityEngine(seed=seed)
        self.buffer = ReservoirBuffer(capacity=capacity)
        self.total_seen = 0

    def feed(self, item: str) -> bool:
        """Feeds one item from stream. Returns True if accepted into reservoir."""
        self.total_seen += 1
        current_count = self.total_seen
        # Defect: Ignores buffer capacity check and feeds bad count to probability engine
        if self.buffer.is_full():
            # Defect: passes inverted capacity
            should_replace, slot = self.engine.should_replace(self.capacity, current_count - 1)
            if should_replace:
                self.buffer.replace_at(slot, item)
                return True
            return False
        else:
            self.buffer.append(item)
            return True

    def get_sample(self) -> list[str]:
        return self.buffer.get_items()

    def get_count(self) -> int:
        return self.total_seen
