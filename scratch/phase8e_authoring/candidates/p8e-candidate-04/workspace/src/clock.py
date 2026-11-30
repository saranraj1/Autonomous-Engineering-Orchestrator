"""Deterministic simulated clock."""
class DeterministicClock:
    def __init__(self, start_time: float = 1000.0):
        self._current_time = start_time

    def time(self) -> float:
        return self._current_time

    def advance(self, seconds: float):
        self._current_time += seconds
