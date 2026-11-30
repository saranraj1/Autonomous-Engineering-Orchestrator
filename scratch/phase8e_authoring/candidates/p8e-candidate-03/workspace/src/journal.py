"""Execution journal tracking saga progress."""
class SagaJournal:
    def __init__(self):
        self.entries = []
        self.status = "INITIAL"

    def record_step(self, step_id: str, action: str):
        self.entries.append({"step_id": step_id, "action": action})

    def mark_completed(self):
        self.status = "COMPLETED"

    # Bug: missing mark_compensated method, leaves journal in ACTIVE state on rollback
