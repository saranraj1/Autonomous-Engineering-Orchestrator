"""Task worker executing actions."""
class TaskWorker:
    def __init__(self, name: str, action_fn, undo_fn):
        self.name = name
        self.action_fn = action_fn
        self.undo_fn = undo_fn

    def run(self, context: dict):
        return self.action_fn(context)
