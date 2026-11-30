"""Raft consensus node implementation."""

from enum import Enum
from src.raft_consensus.state_machine import KeyValueStateMachine
from src.raft_consensus.log_manager import LogManager, LogEntry
from src.raft_consensus.election_timer import ElectionTimer
from src.raft_consensus.rpc_transport import InMemoryRpcTransport


class RaftRole(str, Enum):
    FOLLOWER = "FOLLOWER"
    CANDIDATE = "CANDIDATE"
    LEADER = "LEADER"


class NotLeaderError(Exception):
    pass


class RaftNode:
    def __init__(self, node_id: str, peers: list[str], transport: InMemoryRpcTransport, min_timeout: float = 0.15, max_timeout: float = 0.30):
        self.node_id = node_id
        self.peers = peers
        self.transport = transport
        self.role = RaftRole.FOLLOWER
        self.current_term = 0
        self.voted_for: str | None = None
        self.state_machine = KeyValueStateMachine()
        self.log_mgr = LogManager()
        self.timer = ElectionTimer(min_timeout=min_timeout, max_timeout=max_timeout)
        self.transport.register_node(node_id, self)

    def handle_request_vote(self, term: int, candidate_id: str, last_log_index: int, last_log_term: int) -> dict:
        # Defect: Ignores term comparison and log completeness check
        self.voted_for = candidate_id
        return {"term": self.current_term, "vote_granted": True}

    def handle_append_entries(self, term: int, leader_id: str, prev_log_index: int, prev_log_term: int, entries: list[dict], leader_commit: int) -> dict:
        # Defect: Ignores prev_log_term mismatch check and does not advance commit index
        return {"term": self.current_term, "success": True, "match_index": prev_log_index + len(entries)}

    def start_election(self, now: float) -> bool:
        # Defect: Returns False immediately without voting or broadcasting
        return False

    def replicate_entry(self, command: dict) -> bool:
        # Defect: Appends locally without checking leader status or obtaining majority
        self.log_mgr.append(self.current_term, command)
        return True
