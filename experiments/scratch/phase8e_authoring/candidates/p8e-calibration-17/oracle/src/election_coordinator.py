"""Election coordinator managing elections, quorum, and leader lease."""

from src.fencing_token import FencingTokenGenerator
from src.node_state import NodeState
from src.heartbeat_channel import HeartbeatChannel

class ElectionCoordinator:
    def __init__(self, node_id: str, total_nodes: int = 3):
        self.state = NodeState(node_id)
        self.fencing_gen = FencingTokenGenerator()
        self.channel = HeartbeatChannel()
        self.total_nodes = total_nodes
        self.active_fencing_token = None
        self.lease_duration = 5.0

    def start_election(self, votes_granted: int, now: float) -> bool:
        self.state.current_term += 1
        majority = (self.total_nodes // 2) + 1
        if votes_granted >= majority:
            self.state.role = "LEADER"
            self.active_fencing_token = self.fencing_gen.generate_token()
            self.state.update_lease(self.lease_duration, now)
            self.channel.broadcast_heartbeat(
                self.state.node_id, self.state.current_term, self.active_fencing_token, self.lease_duration
            )
            return True
        self.state.demote_to_follower()
        self.active_fencing_token = None
        return False

    def renew_lease(self, now: float) -> bool:
        if self.state.role != "LEADER":
            return False
        if not self.state.is_lease_valid(now):
            self.state.demote_to_follower()
            self.active_fencing_token = None
            return False
        self.state.update_lease(self.lease_duration, now)
        self.channel.broadcast_heartbeat(
            self.state.node_id, self.state.current_term, self.active_fencing_token, self.lease_duration
        )
        return True

    def execute_leader_step(self, now: float) -> dict:
        if self.state.role != "LEADER":
            raise PermissionError("Cannot execute leader step: node is not LEADER")
        if not self.state.is_lease_valid(now):
            self.state.demote_to_follower()
            self.active_fencing_token = None
            raise TimeoutError("Cannot execute leader step: leader lease expired")
        return {"status": "SUCCESS", "token": self.active_fencing_token}
