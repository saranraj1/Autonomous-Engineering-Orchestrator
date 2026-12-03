"""Transition rules with guard condition evaluation."""

class TransitionRule:
    def __init__(self, from_state: str, event: str, to_state: str, guard_fn=None):
        self.from_state = from_state
        self.event = event
        self.to_state = to_state
        self.guard_fn = guard_fn

    def can_transition(self, current_state: str, event: str, ctx) -> bool:
        if current_state != self.from_state or event != self.event:
            return False
        if self.guard_fn:
            return bool(self.guard_fn(ctx))
        return True
