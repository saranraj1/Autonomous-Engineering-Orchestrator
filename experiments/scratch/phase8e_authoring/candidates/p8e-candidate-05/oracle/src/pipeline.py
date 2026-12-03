"""Middleware execution pipeline with rollback guard."""
class MiddlewarePipeline:
    def __init__(self, registry):
        self.registry = registry

    def process_request(self, ctx):
        try:
            for phase in ["AUTH", "RATE_LIMIT", "EXEC"]:
                hooks = self.registry.get_hooks(phase)
                for hook in hooks:
                    hook(ctx)
            return ctx
        except Exception:
            ctx.rollback()
            raise
