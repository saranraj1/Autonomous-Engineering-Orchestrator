"""Compensation journal."""
class CompensationJournal:
    def __init__(self):
        self.entries = []

    def record_success(self, step_name: str, undo_fn, undo_args):
        # Defect: stores step_name but ignores undo_fn and args
        self.entries.append(step_name)

    def get_compensations_reverse(self) -> list:
        # Defect: returns names instead of executable compensation tuples
        return list(reversed(self.entries))
