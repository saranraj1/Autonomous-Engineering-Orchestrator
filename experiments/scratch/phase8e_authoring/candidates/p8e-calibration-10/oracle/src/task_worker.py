"""Task worker executing actions and exposing undo contracts."""
class TaskWorker:
    def __init__(self, name: str, action_fn, undo_fn):
        self.name = name
        self.action_fn = action_fn
        self.undo_fn = undo_fn

    def run(self, context: dict):
        return self.action_fn(context)

    def compensate(self, context: dict):
        if self.undo_fn:
            return self.undo_fn(context)
