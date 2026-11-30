"""Middleware execution pipeline."""
class MiddlewarePipeline:
    def __init__(self, registry):
        self.registry = registry

    def process_request(self, ctx):
        # Bug: catches exception but fails to call ctx.rollback(), leaking context state
        for phase in ["AUTH", "RATE_LIMIT", "EXEC"]:
            hooks = self.registry.get_hooks(phase)
            for hook in hooks:
                hook(ctx)
        return ctx
