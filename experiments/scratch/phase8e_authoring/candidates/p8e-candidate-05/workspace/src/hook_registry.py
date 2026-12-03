"""Plugin hook registry with priority ordering."""
class HookRegistry:
    def __init__(self):
        self.hooks = {}  # phase -> list of (priority, hook_fn)

    def register(self, phase: str, hook_fn, priority: int = 50):
        if phase not in self.hooks:
            self.hooks[phase] = []
        # Bug: appends without sorting by priority descending (higher priority first)
        self.hooks[phase].append((priority, hook_fn))

    def get_hooks(self, phase: str):
        # Bug: returns unsorted list
        return [fn for _, fn in self.hooks.get(phase, [])]
