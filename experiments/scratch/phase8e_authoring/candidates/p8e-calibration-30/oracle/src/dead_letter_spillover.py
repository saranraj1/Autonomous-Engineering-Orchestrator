"""Dead-letter spillover buffer for unroutable messages."""

class DeadLetterSpillover:
    def __init__(self):
        self.dead_letters = []

    def record_dead_letter(self, topic: str, payload: dict, reason: str):
        self.dead_letters.append({
            "topic": topic,
            "payload": payload,
            "reason": reason,
        })

    def total_count(self) -> int:
        return len(self.dead_letters)
