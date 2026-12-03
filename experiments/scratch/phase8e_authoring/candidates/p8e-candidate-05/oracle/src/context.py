"""Request execution context carrying LIFO undo stack."""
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
        # Correct: executes undo actions in LIFO order
        while self.undo_stack:
            action = self.undo_stack.pop()
            action()
