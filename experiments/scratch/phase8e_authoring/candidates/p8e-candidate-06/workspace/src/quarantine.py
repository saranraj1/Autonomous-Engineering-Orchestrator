"""Dead-letter quarantine manager."""
class QuarantineManager:
    def __init__(self):
        self.quarantined = []

    def quarantine(self, raw_input, stage: str, error: str):
        self.quarantined.append({
            "raw": raw_input,
            "stage": stage,
            "error": error,
        })
