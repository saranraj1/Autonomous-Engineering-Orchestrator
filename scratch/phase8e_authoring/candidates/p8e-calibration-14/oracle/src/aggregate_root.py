"""Domain aggregate root enforcing business invariants."""
from src.event_envelope import EventEnvelope

class InsufficientFundsError(RuntimeError):
    pass

class AccountFrozenError(RuntimeError):
    pass

class BankAccountAggregate:
    def __init__(self, account_id: str):
        self.id = account_id
        self.balance = 0.0
        self.sequence = 0
        self.is_frozen = False

    def deposit(self, amount: float) -> EventEnvelope:
        if self.is_frozen:
            raise AccountFrozenError("Cannot deposit to frozen account.")
        if amount <= 0:
            raise ValueError("Deposit must be positive.")
        self.sequence += 1
        return EventEnvelope(self.id, self.sequence, "DEPOSITED", {"amount": amount})

    def withdraw(self, amount: float) -> EventEnvelope:
        if self.is_frozen:
            raise AccountFrozenError("Cannot withdraw from frozen account.")
        if amount > self.balance:
            raise InsufficientFundsError("Insufficient funds.")
        self.sequence += 1
        return EventEnvelope(self.id, self.sequence, "WITHDRAWN", {"amount": amount})

    def freeze(self) -> EventEnvelope:
        self.sequence += 1
        return EventEnvelope(self.id, self.sequence, "FROZEN", {})

    def apply(self, event: EventEnvelope):
        if event.event_type == "DEPOSITED":
            self.balance += event.data["amount"]
        elif event.event_type == "WITHDRAWN":
            self.balance -= event.data["amount"]
        elif event.event_type == "FROZEN":
            self.is_frozen = True
        self.sequence = event.sequence

    def to_snapshot(self) -> dict:
        return {"balance": self.balance, "is_frozen": self.is_frozen}

    def restore_from_snapshot(self, sequence: int, state: dict):
        self.sequence = sequence
        self.balance = state["balance"]
        self.is_frozen = state["is_frozen"]
