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

    def start_election(self, votes_granted: int, now: float) -> bool:
        self.state.current_term += 1
        majority = (self.total_nodes // 2) + 1
        if votes_granted >= majority:
            self.state.role = "LEADER"
            # Defect: fails to acquire monotonic fencing token and lease duration
            self.active_fencing_token = self.fencing_gen.generate_token()
            return True
        self.state.role = "FOLLOWER"
        return False

    def execute_leader_step(self, now: float) -> dict:
        # Defect: does not verify lease validity before allowing leader actions
        return {"status": "SUCCESS", "token": self.active_fencing_token}
