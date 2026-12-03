"""Rate limiting plugin."""
class RateLimiterPlugin:
    def __init__(self, quota: int):
        self.quota = quota
        self.consumed = 0

    def execute(self, ctx):
        if self.consumed >= self.quota:
            raise RuntimeError("Rate limit exceeded")
        self.consumed += 1
        ctx.set("rate_limit_consumed", self.consumed)
        ctx.push_undo(lambda: self._decrement(ctx))

    def _decrement(self, ctx):
        self.consumed -= 1
        ctx.set("rate_limit_consumed", self.consumed)
