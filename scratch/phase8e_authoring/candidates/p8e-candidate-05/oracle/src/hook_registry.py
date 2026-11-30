"""Plugin hook registry with descending priority ordering."""
class HookRegistry:
    def __init__(self):
        self.hooks = {}  # phase -> list of (priority, hook_fn)

    def register(self, phase: str, hook_fn, priority: int = 50):
        if phase not in self.hooks:
            self.hooks[phase] = []
        self.hooks[phase].append((priority, hook_fn))
        # Sort descending by priority (higher numerical priority runs first)
        self.hooks[phase].sort(key=lambda item: item[0], reverse=True)

    def get_hooks(self, phase: str):
        return [fn for _, fn in self.hooks.get(phase, [])]
