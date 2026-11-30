"""Workflow state context tracking active states and history."""

class StateContext:
    def __init__(self):
        self.active_path = ["ROOT"]
        self.history = []
        self.data = {}

    @property
    def current_state(self) -> str:
        return self.active_path[-1]

    def transition_to(self, new_state: str):
        self.history.append(self.current_state)
        self.active_path[-1] = new_state

    def push_substate(self, substate: str):
        self.history.append(self.current_state)
        self.active_path.append(substate)

    def pop_substate(self):
        if len(self.active_path) > 1:
            popped = self.active_path.pop()
            self.history.append(popped)
