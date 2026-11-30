"""Timestamp log for sliding window calculation."""

class SlidingLog:
    def __init__(self, window_seconds: float):
        self.window_seconds = window_seconds
        self.timestamps = []

    def record_hit(self, now: float):
        self.timestamps.append(now)

    def prune_and_count(self, now: float) -> int:
        cutoff = now - self.window_seconds
        self.timestamps = [t for t in self.timestamps if t >= cutoff]
        return len(self.timestamps)

    def oldest_hit(self) -> float | None:
        return self.timestamps[0] if self.timestamps else None
