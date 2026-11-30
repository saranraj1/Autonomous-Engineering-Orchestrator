"""Workflow state context tracking active states and history."""

class StateContext:
    def __init__(self):
        self.active_state = "INIT"
        self.history = []

    def set_state(self, state: str):
        # Defect: flattens state, losing hierarchical parent/child path
        self.history.append(self.active_state)
        self.active_state = state
