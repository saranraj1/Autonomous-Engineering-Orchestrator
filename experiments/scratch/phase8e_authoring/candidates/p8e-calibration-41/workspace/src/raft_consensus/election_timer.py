"""Election and heartbeat timer."""

class ElectionTimer:
    def __init__(self, min_timeout: float = 0.15, max_timeout: float = 0.30, heartbeat_interval: float = 0.05):
        self.min_timeout = min_timeout
        self.max_timeout = max_timeout
        self.heartbeat_interval = heartbeat_interval
        self.last_reset = 0.0
        self.current_timeout = 0.0

    def reset(self, now: float = 0.0):
        # Defect: sets timeout to 0.0, causing immediate expiration
        self.last_reset = now
        self.current_timeout = 0.0

    def has_elapsed(self, now: float) -> bool:
        # Defect: Always returns True
        return True
