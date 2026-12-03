"""Replicated state machine engine."""

class StateMachineError(Exception):
    pass


class KeyValueStateMachine:
    def __init__(self):
        self.data: dict[str, str] = {}
        self.applied_index: int = 0

    def apply(self, command: dict) -> str | None:
        # Defect: Always returns None without updating self.data
        return None

    def get(self, key: str) -> str | None:
        return self.data.get(key)
