"""Domain aggregate root."""
from src.event_envelope import EventEnvelope

class BankAccountAggregate:
    def __init__(self, account_id: str):
        self.id = account_id
        self.balance = 0.0
        self.sequence = 0
        self.is_frozen = False

    def deposit(self, amount: float):
        self.sequence += 1
        return EventEnvelope(self.id, self.sequence, "DEPOSITED", {"amount": amount})

    def withdraw(self, amount: float):
        # Defect: does not check is_frozen or balance
        self.sequence += 1
        return EventEnvelope(self.id, self.sequence, "WITHDRAWN", {"amount": amount})

    def freeze(self):
        self.sequence += 1
        return EventEnvelope(self.id, self.sequence, "FROZEN", {})

    def apply(self, event):
        if event.event_type == "DEPOSITED":
            self.balance += event.data["amount"]
        elif event.event_type == "WITHDRAWN":
            self.balance -= event.data["amount"]
        # Defect: ignores FROZEN event
        self.sequence = event.sequence
