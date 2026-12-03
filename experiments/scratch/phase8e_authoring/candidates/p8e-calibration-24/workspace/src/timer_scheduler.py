"""Timer scheduler tracking state timeout deadlines."""

class TimerScheduler:
    def __init__(self):
        self.timers = {}

    def set_timer(self, timer_id: str, timeout_sec: float, now: float):
        self.timers[timer_id] = now + timeout_sec

    def is_expired(self, timer_id: str, now: float) -> bool:
        # Defect: never expires timers
        return False
