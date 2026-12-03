"""Sliding window tracking call failure statistics."""


class FailureWindow:
    """Tracks successes and failures within a sliding time window."""

    def __init__(self, window_size_seconds: float = 10.0):
        self.window_size = window_size_seconds
        self._events: list[tuple[float, bool]] = []

    def record(self, is_failure: bool, timestamp: float) -> None:
        self._events.append((timestamp, is_failure))

    def _prune(self, now: float) -> None:
        cutoff = now - self.window_size
        self._events = [(ts, is_fail) for ts, is_fail in self._events if ts >= cutoff]

    def failure_rate(self, now: float) -> float:
        self._prune(now)
        if not self._events:
            return 0.0
        failures = sum(1 for _, is_fail in self._events if is_fail)
        return failures / len(self._events)

    def total_events(self, now: float) -> int:
        self._prune(now)
        return len(self._events)

    def clear(self) -> None:
        self._events.clear()
