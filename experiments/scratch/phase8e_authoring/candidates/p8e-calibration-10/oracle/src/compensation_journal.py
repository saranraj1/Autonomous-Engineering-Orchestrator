"""Compensation journal tracking inverse actions for rollback."""
class CompensationJournal:
    def __init__(self):
        self.entries = []  # list of (step_name, undo_fn, undo_args)

    def record_success(self, step_name: str, undo_fn, undo_args):
        self.entries.append((step_name, undo_fn, dict(undo_args) if isinstance(undo_args, dict) else undo_args))

    def get_compensations_reverse(self) -> list:
        return list(reversed(self.entries))
