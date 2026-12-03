"""Execution journal tracking saga progress with compensation support."""
class SagaJournal:
    def __init__(self):
        self.entries = []
        self.status = "INITIAL"

    def record_step(self, step_id: str, action: str):
        self.entries.append({"step_id": step_id, "action": action})

    def mark_completed(self):
        self.status = "COMPLETED"

    def mark_compensated(self):
        self.status = "COMPENSATED"
