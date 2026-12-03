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
        active_hits = self.log.prune_and_count(now)
        if active_hits < self.max_requests:
            self.log.record_hit(now)
            return RateLimitDecision(allowed=True, retry_after=0.0)

        # Base rate exceeded -> check burst reservoir
        if self.reservoir.consume_token(now):
            self.log.record_hit(now)
            return RateLimitDecision(allowed=True, retry_after=0.0)

        # Throttled -> compute exact retry after
        oldest = self.log.oldest_hit()
        retry_after = max(0.1, (oldest + self.window_sec) - now) if oldest is not None else 1.0
        return RateLimitDecision(allowed=False, retry_after=round(retry_after, 2))
