"""Node role and lease tracking state machine."""

class NodeState:
    def __init__(self, node_id: str):
        self.node_id = node_id
        self.role = "FOLLOWER"
        self.current_term = 0
        self.lease_deadline = 0.0

    def update_lease(self, duration: float, now: float):
        self.lease_deadline = now + duration

    def is_lease_valid(self, now: float) -> bool:
        return now < self.lease_deadline

    def demote_to_follower(self):
        self.role = "FOLLOWER"
        self.lease_deadline = 0.0
