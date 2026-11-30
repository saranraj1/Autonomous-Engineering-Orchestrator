"""Sliding window tracking call failure statistics."""


class FailureWindow:
    """Tracks successes and failures within a sliding time window."""

    def __init__(self, window_size_seconds: float = 10.0):
        self.window_size = window_size_seconds
        self._events: list[tuple[float, bool]] = []

    def record(self, is_failure: bool, timestamp: float) -> None:
        self._events.append((timestamp, is_failure))

    def failure_rate(self, now: float) -> float:
        # Defect: Divides failures by window size instead of total calls
        failures = sum(1 for ts, is_fail in self._events if is_fail)
        if self.window_size <= 0:
            return 0.0
        return failures / self.window_size

    def total_events(self) -> int:
        return len(self._events)
