"""Dead-letter spillover buffer for unroutable messages."""

class DeadLetterSpillover:
    def __init__(self):
        self.dropped_count = 0
        self.dead_letters = []

    def record_dead_letter(self, topic: str, payload: dict, reason: str):
        # Defect: drops message without retaining payload
        self.dropped_count += 1
