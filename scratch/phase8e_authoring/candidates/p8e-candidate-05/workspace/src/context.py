"""Request execution context carrying undo stack."""
class RequestContext:
    def __init__(self):
        self.state = {}
        self.undo_stack = []

    def set(self, key: str, val):
        self.state[key] = val

    def get(self, key: str, default=None):
        return self.state.get(key, default)

    def push_undo(self, action):
        self.undo_stack.append(action)

    def rollback(self):
        # Bug: executes undo actions in FIFO order instead of LIFO order
        for action in self.undo_stack:
            action()
        self.undo_stack.clear()
