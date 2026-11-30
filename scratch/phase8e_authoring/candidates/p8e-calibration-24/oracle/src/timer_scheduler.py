"""Timer scheduler tracking state timeout deadlines."""

class TimerScheduler:
    def __init__(self):
        self.timers = {}

    def set_timer(self, timer_id: str, timeout_sec: float, now: float):
        self.timers[timer_id] = now + timeout_sec

    def is_expired(self, timer_id: str, now: float) -> bool:
        deadline = self.timers.get(timer_id)
        if deadline is not None:
            return now >= deadline
        return False

    def clear_timer(self, timer_id: str):
        if timer_id in self.timers:
            del self.timers[timer_id]
