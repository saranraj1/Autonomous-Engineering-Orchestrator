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
        self.next_index: dict[str, int] = {}
        self.match_index: dict[str, int] = {}
        self.transport.register_node(node_id, self)

    def step_down(self, new_term: int):
        self.current_term = new_term
        self.role = RaftRole.FOLLOWER
        self.voted_for = None

    def handle_request_vote(self, term: int, candidate_id: str, last_log_index: int, last_log_term: int) -> dict:
        if term > self.current_term:
            self.step_down(term)

        if term < self.current_term:
            return {"term": self.current_term, "vote_granted": False}

        can_vote = (self.voted_for is None or self.voted_for == candidate_id)
        my_last_term = self.log_mgr.last_log_term()
        my_last_index = self.log_mgr.last_log_index()

        log_ok = (last_log_term > my_last_term) or (
            last_log_term == my_last_term and last_log_index >= my_last_index
        )

        if can_vote and log_ok:
            self.voted_for = candidate_id
            self.timer.reset(0.0)
            return {"term": self.current_term, "vote_granted": True}

        return {"term": self.current_term, "vote_granted": False}

    def handle_append_entries(self, term: int, leader_id: str, prev_log_index: int, prev_log_term: int, entries: list[dict], leader_commit: int) -> dict:
        if term > self.current_term:
            self.step_down(term)

        if term < self.current_term:
            return {"term": self.current_term, "success": False, "match_index": self.log_mgr.last_log_index()}

        self.role = RaftRole.FOLLOWER
        self.timer.reset(0.0)

        # Log matching check
        if prev_log_index > 0:
            prev_entry = self.log_mgr.get_entry(prev_log_index)
            if prev_entry is None or prev_entry.term != prev_log_term:
                return {"term": self.current_term, "success": False, "match_index": self.log_mgr.last_log_index()}

        # Truncate and append entries
        insert_idx = prev_log_index + 1
        for e_dict in entries:
            existing = self.log_mgr.get_entry(insert_idx)
            if existing is not None:
                if existing.term != e_dict["term"]:
                    self.log_mgr.truncate_from(insert_idx)
                    self.log_mgr.append(e_dict["term"], e_dict["command"])
            else:
                self.log_mgr.append(e_dict["term"], e_dict["command"])
            insert_idx += 1

        # Advance commit index
        if leader_commit > self.log_mgr.commit_index:
            new_commit = min(leader_commit, self.log_mgr.last_log_index())
            newly_committed = self.log_mgr.commit_to(new_commit)
            for entry in newly_committed:
                self.state_machine.apply(entry.command)

        return {"term": self.current_term, "success": True, "match_index": self.log_mgr.last_log_index()}

    def start_election(self, now: float) -> bool:
        self.role = RaftRole.CANDIDATE
        self.current_term += 1
        self.voted_for = self.node_id
        self.timer.reset(now)

        votes = 1
        majority = (len(self.peers) + 1) // 2 + 1

        last_idx = self.log_mgr.last_log_index()
        last_term = self.log_mgr.last_log_term()

        for peer in self.peers:
            resp = self.transport.send_request_vote(
                peer,
                term=self.current_term,
                candidate_id=self.node_id,
                last_log_index=last_idx,
                last_log_term=last_term,
            )
            if resp.get("term", 0) > self.current_term:
                self.step_down(resp["term"])
                return False
            if resp.get("vote_granted", False):
                votes += 1

        if votes >= majority:
            self.role = RaftRole.LEADER
            for peer in self.peers:
                self.next_index[peer] = last_idx + 1
                self.match_index[peer] = 0
            return True

        return False

    def replicate_entry(self, command: dict) -> bool:
        if self.role != RaftRole.LEADER:
            raise NotLeaderError(f"Node {self.node_id} is not leader (current role={self.role})")

        entry = self.log_mgr.append(self.current_term, command)
        matches = 1
        majority = (len(self.peers) + 1) // 2 + 1

        for peer in self.peers:
            prev_idx = self.log_mgr.last_log_index() - 1
            prev_term = self.log_mgr.get_entry(prev_idx).term if prev_idx > 0 else 0
            resp = self.transport.send_append_entries(
                peer,
                term=self.current_term,
                leader_id=self.node_id,
                prev_log_index=prev_idx,
                prev_log_term=prev_term,
                entries=[{"term": entry.term, "command": entry.command}],
                leader_commit=self.log_mgr.commit_index,
            )
            if resp.get("term", 0) > self.current_term:
                self.step_down(resp["term"])
                return False
            if resp.get("success", False):
                self.match_index[peer] = resp.get("match_index", entry.index)
                matches += 1

        if matches >= majority:
            newly_committed = self.log_mgr.commit_to(entry.index)
            for e in newly_committed:
                self.state_machine.apply(e.command)
            return True

        return False
