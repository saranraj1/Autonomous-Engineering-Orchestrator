"""Rate limiter facade evaluating request decisions."""

from src.sliding_log import SlidingLog
from src.token_reservoir import TokenReservoir

class RateLimitDecision:
    def __init__(self, allowed: bool, retry_after: float = 0.0):
        self.allowed = allowed
        self.retry_after = retry_after

class RateLimiterFacade:
    def __init__(self, max_requests: int, window_sec: float, burst_capacity: int):
        self.max_requests = max_requests
        self.window_sec = window_sec
        self.log = SlidingLog(window_sec)
        self.reservoir = TokenReservoir(burst_capacity, refill_rate_per_sec=1.0)

    def allow_request(self, now: float) -> RateLimitDecision:
        # Defect: allows request if reservoir has tokens OR window is under max
        hits = self.log.count_hits(now)
        if hits < self.max_requests:
            self.log.record_hit(now)
            return RateLimitDecision(allowed=True)
        if self.reservoir.consume_token():
            self.log.record_hit(now)
            return RateLimitDecision(allowed=True)
        return RateLimitDecision(allowed=False, retry_after=1.0)
