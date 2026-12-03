"""Election and heartbeat timer."""

import random


class ElectionTimer:
    def __init__(self, min_timeout: float = 0.15, max_timeout: float = 0.30, heartbeat_interval: float = 0.05):
        if min_timeout <= 0 or max_timeout <= min_timeout:
            raise ValueError("Invalid timeout bounds: min must be positive and max must exceed min")
        self.min_timeout = min_timeout
        self.max_timeout = max_timeout
        self.heartbeat_interval = heartbeat_interval
        self.last_reset = 0.0
        self.current_timeout = self._pick_timeout()

    def _pick_timeout(self) -> float:
        return random.uniform(self.min_timeout, self.max_timeout)

    def reset(self, now: float = 0.0):
        self.last_reset = now
        self.current_timeout = self._pick_timeout()

    def has_elapsed(self, now: float) -> bool:
        return (now - self.last_reset) >= self.current_timeout
