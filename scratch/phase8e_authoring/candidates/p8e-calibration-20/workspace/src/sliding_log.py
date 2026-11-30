"""Timestamp log for sliding window calculation."""

class SlidingLog:
    def __init__(self, window_seconds: float):
        self.window_seconds = window_seconds
        self.timestamps = []

    def record_hit(self, now: float):
        self.timestamps.append(now)

    def count_hits(self, now: float) -> int:
        # Defect: does not prune older timestamps outside window
        return len(self.timestamps)
