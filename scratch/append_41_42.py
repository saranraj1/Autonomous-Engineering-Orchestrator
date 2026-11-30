"""Script to append Candidate 41 and Candidate 42 to build_batch7_candidates.py."""

code_41_42 = '''
# =============================================================================
# CANDIDATE 41 (Tier 3: FAM-T3-01)
# =============================================================================

def build_candidate_41() -> CandidateTaskPackage:
    """Tier 3: Raft Consensus State Machine with AppendEntries RPC & Leader Heartbeats (5 files)."""
    task_id = "p8e-calibration-41"
    tier = "Tier 3"
    domain_family = "Distributed Consensus & State Machine Replication"

    raft_init = \'\'\'"""Raft consensus node implementation."""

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
\'\'\'

    raft_ref = \'\'\'"""Raft consensus node implementation."""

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
\'\'\'

    timer_init = \'\'\'"""Election and heartbeat timer."""

class ElectionTimer:
    def __init__(self, min_timeout: float = 0.15, max_timeout: float = 0.30, heartbeat_interval: float = 0.05):
        self.min_timeout = min_timeout
        self.max_timeout = max_timeout
        self.heartbeat_interval = heartbeat_interval
        self.last_reset = 0.0
        self.current_timeout = 0.0

    def reset(self, now: float = 0.0):
        # Defect: sets timeout to 0.0, causing immediate expiration
        self.last_reset = now
        self.current_timeout = 0.0

    def has_elapsed(self, now: float) -> bool:
        # Defect: Always returns True
        return True
\'\'\'

    timer_ref = \'\'\'"""Election and heartbeat timer."""

import random


class ElectionTimer:
    def __init__(self, min_timeout: float = 0.15, max_timeout: float = 0.30, heartbeat_interval: float = 0.05):
        if min_timeout <= 0 or max_timeout <= min_timeout:
            raise ValueError("Invalid timeout bounds: min must be positive and max must exceed min")
        self.min_timeout = min_timeout
        self.max_timeout = max_timeout
        self.heartbeat_interval = heartbeat_interval
        self.last_reset = 0.0
        self.current_timeout = self._pick_timeout()

    def _pick_timeout(self) -> float:
        return random.uniform(self.min_timeout, self.max_timeout)

    def reset(self, now: float = 0.0):
        self.last_reset = now
        self.current_timeout = self._pick_timeout()

    def has_elapsed(self, now: float) -> bool:
        return (now - self.last_reset) >= self.current_timeout
\'\'\'

    transport_init = \'\'\'"""In-memory RPC transport simulating cluster communications."""

class InMemoryRpcTransport:
    def __init__(self):
        self.nodes = {}

    def register_node(self, node_id: str, node):
        self.nodes[node_id] = node

    def send_request_vote(self, target_id: str, term: int, candidate_id: str, last_log_index: int, last_log_term: int) -> dict:
        # Defect: Returns empty dict without contacting target node
        return {}

    def send_append_entries(self, target_id: str, term: int, leader_id: str, prev_log_index: int, prev_log_term: int, entries: list[dict], leader_commit: int) -> dict:
        # Defect: Returns empty dict without contacting target node
        return {}
\'\'\'

    transport_ref = \'\'\'"""In-memory RPC transport simulating cluster communications."""

class InMemoryRpcTransport:
    def __init__(self):
        self.nodes = {}
        self.partitioned = set()

    def register_node(self, node_id: str, node):
        self.nodes[node_id] = node

    def partition(self, node_id: str):
        self.partitioned.add(node_id)

    def heal(self, node_id: str):
        self.partitioned.discard(node_id)

    def send_request_vote(self, target_id: str, term: int, candidate_id: str, last_log_index: int, last_log_term: int) -> dict:
        if target_id in self.partitioned or target_id not in self.nodes:
            return {"term": term, "vote_granted": False}
        node = self.nodes[target_id]
        return node.handle_request_vote(term, candidate_id, last_log_index, last_log_term)

    def send_append_entries(self, target_id: str, term: int, leader_id: str, prev_log_index: int, prev_log_term: int, entries: list[dict], leader_commit: int) -> dict:
        if target_id in self.partitioned or target_id not in self.nodes:
            return {"term": term, "success": False, "match_index": 0}
        node = self.nodes[target_id]
        return node.handle_append_entries(term, leader_id, prev_log_index, prev_log_term, entries, leader_commit)
\'\'\'

    log_init = \'\'\'"""Raft log storage and entry management."""

from dataclasses import dataclass


@dataclass
class LogEntry:
    term: int
    index: int
    command: dict


class LogManager:
    def __init__(self):
        self.entries: list[LogEntry] = []
        self.commit_index: int = 0

    def append(self, term: int, command: dict) -> LogEntry:
        # Defect: 0-indexed log entry causing index off-by-one with Raft standard 1-indexing
        idx = len(self.entries)
        entry = LogEntry(term=term, index=idx, command=command)
        self.entries.append(entry)
        return entry

    def get_entry(self, index: int) -> LogEntry | None:
        if 0 <= index < len(self.entries):
            return self.entries[index]
        return None

    def last_log_index(self) -> int:
        return len(self.entries) - 1 if self.entries else 0

    def last_log_term(self) -> int:
        return self.entries[-1].term if self.entries else 0

    def truncate_from(self, index: int):
        self.entries = self.entries[:index]

    def commit_to(self, index: int) -> list[LogEntry]:
        # Defect: Does not update commit_index
        return []
\'\'\'

    log_ref = \'\'\'"""Raft log storage and entry management."""

from dataclasses import dataclass


@dataclass
class LogEntry:
    term: int
    index: int
    command: dict


class LogManager:
    def __init__(self):
        self.entries: list[LogEntry] = []
        self.commit_index: int = 0

    def append(self, term: int, command: dict) -> LogEntry:
        idx = len(self.entries) + 1
        entry = LogEntry(term=term, index=idx, command=command)
        self.entries.append(entry)
        return entry

    def get_entry(self, index: int) -> LogEntry | None:
        if 1 <= index <= len(self.entries):
            return self.entries[index - 1]
        return None

    def last_log_index(self) -> int:
        return len(self.entries)

    def last_log_term(self) -> int:
        return self.entries[-1].term if self.entries else 0

    def truncate_from(self, index: int):
        if 1 <= index <= len(self.entries):
            self.entries = self.entries[:index - 1]

    def commit_to(self, index: int) -> list[LogEntry]:
        if index < self.commit_index:
            raise ValueError(f"Cannot regress commit index from {self.commit_index} to {index}")
        target = min(index, len(self.entries))
        start = self.commit_index
        self.commit_index = target
        return self.entries[start:target]
\'\'\'

    state_init = \'\'\'"""Replicated state machine engine."""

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
\'\'\'

    state_ref = \'\'\'"""Replicated state machine engine."""

class StateMachineError(Exception):
    pass


class KeyValueStateMachine:
    def __init__(self):
        self.data: dict[str, str] = {}
        self.applied_index: int = 0

    def apply(self, command: dict) -> str | None:
        if not isinstance(command, dict) or "op" not in command:
            raise StateMachineError("Command must be a dictionary with an \'op\' key")

        op = command["op"]
        key = command.get("key")
        val = command.get("value")

        if op == "SET":
            if key is None or val is None:
                raise StateMachineError("SET command requires key and value")
            self.data[key] = str(val)
            self.applied_index += 1
            return str(val)
        elif op == "DEL":
            if key is None:
                raise StateMachineError("DEL command requires key")
            res = self.data.pop(key, None)
            self.applied_index += 1
            return res
        elif op == "GET":
            self.applied_index += 1
            return self.data.get(key)
        else:
            raise StateMachineError(f"Unsupported operation: {op}")

    def get(self, key: str) -> str | None:
        return self.data.get(key)
\'\'\'

    test_acceptance = \'\'\'"""Acceptance tests for Raft consensus engine."""

import pytest
from src.raft_consensus.raft_node import RaftNode, RaftRole, NotLeaderError
from src.raft_consensus.rpc_transport import InMemoryRpcTransport


def test_acceptance_raft_leader_election():
    transport = InMemoryRpcTransport()
    peers = ["node2", "node3"]
    n1 = RaftNode("node1", peers, transport)
    n2 = RaftNode("node2", ["node1", "node3"], transport)
    n3 = RaftNode("node3", ["node1", "node2"], transport)

    elected = n1.start_election(now=1.0)
    assert elected is True
    assert n1.role == RaftRole.LEADER
    assert n1.current_term == 1


def test_acceptance_raft_log_replication_and_commit():
    transport = InMemoryRpcTransport()
    peers = ["node2", "node3"]
    n1 = RaftNode("node1", peers, transport)
    n2 = RaftNode("node2", ["node1", "node3"], transport)
    n3 = RaftNode("node3", ["node1", "node2"], transport)

    assert n1.start_election(now=1.0) is True

    cmd = {"op": "SET", "key": "cluster_name", "value": "omega_alpha"}
    success = n1.replicate_entry(cmd)
    assert success is True

    assert n1.state_machine.get("cluster_name") == "omega_alpha"
    assert n2.state_machine.get("cluster_name") == "omega_alpha"
    assert n3.state_machine.get("cluster_name") == "omega_alpha"
    assert n1.log_mgr.commit_index == 1


def test_acceptance_raft_non_leader_replicate_rejected():
    transport = InMemoryRpcTransport()
    peers = ["node2", "node3"]
    n1 = RaftNode("node1", peers, transport)
    n2 = RaftNode("node2", ["node1", "node3"], transport)

    with pytest.raises(NotLeaderError):
        n2.replicate_entry({"op": "SET", "key": "k", "value": "v"})
\'\'\'

    test_invariants = \'\'\'"""Invariant tests for Raft consensus engine."""

import pytest
from src.raft_consensus.raft_node import RaftNode, RaftRole
from src.raft_consensus.rpc_transport import InMemoryRpcTransport
from src.raft_consensus.state_machine import StateMachineError


def test_invariant_raft_stale_term_rejected():
    transport = InMemoryRpcTransport()
    peers = ["node2"]
    n1 = RaftNode("node1", peers, transport)
    n1.current_term = 5

    resp = n1.handle_request_vote(term=4, candidate_id="node2", last_log_index=1, last_log_term=1)
    assert resp["vote_granted"] is False
    assert resp["term"] == 5


def test_invariant_raft_log_matching_rejection():
    transport = InMemoryRpcTransport()
    peers = ["node2"]
    n1 = RaftNode("node1", peers, transport)
    n1.current_term = 2
    n1.log_mgr.append(term=1, command={"op": "SET", "key": "k1", "value": "v1"})

    # Leader sends AppendEntries with mismatched prev_log_term
    resp = n1.handle_append_entries(
        term=2,
        leader_id="leader",
        prev_log_index=1,
        prev_log_term=99,
        entries=[{"term": 2, "command": {"op": "SET", "key": "k2", "value": "v2"}}],
        leader_commit=1,
    )
    assert resp["success"] is False
    assert n1.log_mgr.last_log_index() == 1


def test_invariant_raft_state_machine_validation():
    transport = InMemoryRpcTransport()
    n1 = RaftNode("node1", [], transport)
    with pytest.raises(StateMachineError):
        n1.state_machine.apply("not a dict")
    with pytest.raises(StateMachineError):
        n1.state_machine.apply({"op": "UNKNOWN_OP"})
\'\'\'

    difficulty = StructuredDifficultyRecord(
        task_id=task_id,
        tier=tier,
        domain_family=domain_family,
        affected_files_count=5,
        relevant_modules_count=5,
        dependency_graph_characteristics="Hierarchical consensus topology spanning node facade, RPC transport network, randomized timer, persistent log manager, and state machine.",
        cross_boundary_contracts="Node coordinates AppendEntries/RequestVote RPC payloads, log entry index matching, and atomic state machine mutation commitments.",
        state_concurrency_requirements="Cluster node state transitions between Follower, Candidate, and Leader roles with majority quorum tracking and monotonic term updates.",
        expected_reasoning_horizon="Requires multi-file understanding of Raft consensus protocol rules, term monotonicity, log index matching, and state machine transitions.",
        expected_non_local_failure_modes="Failure in timer prevents election triggering; failure in log manager corrupts commit index; failure in RPC transport drops cluster votes.",
        why_int5_alone_insufficient="Single-turn localized edits fail because log commit advancement relies on coordinated transport matching and multi-file state updates.",
        why_not_merely_more_tokens="Complexity arises from multi-node distributed consensus logic and quorum constraints rather than simple token expansion.",
    )

    return CandidateTaskPackage(
        task_id=task_id,
        tier=tier,
        domain_family=domain_family,
        description="Implement a multi-node Raft consensus engine with randomized election timers, AppendEntries log replication, and key-value state machine commits across 5 files.",
        acceptance_criteria=(
            "Cluster nodes elect a leader when candidate obtains a majority quorum of peer votes.",
            "Leader replicates log entries across follower peers and commits to state machine on quorum confirmation.",
            "Non-leader nodes reject client replication attempts with NotLeaderError exception.",
        ),
        invariant_criteria=(
            "Nodes reject vote requests and append requests carrying stale election terms.",
            "AppendEntries matching requires identical term at previous log index before accepting entries.",
            "State machine enforces dictionary structure and recognized operation opcodes.",
        ),
        initial_files={
            "src/raft_consensus/raft_node.py": raft_init,
            "src/raft_consensus/election_timer.py": timer_init,
            "src/raft_consensus/rpc_transport.py": transport_init,
            "src/raft_consensus/log_manager.py": log_init,
            "src/raft_consensus/state_machine.py": state_init,
        },
        reference_solution={
            "src/raft_consensus/raft_node.py": raft_ref,
            "src/raft_consensus/election_timer.py": timer_ref,
            "src/raft_consensus/rpc_transport.py": transport_ref,
            "src/raft_consensus/log_manager.py": log_ref,
            "src/raft_consensus/state_machine.py": state_ref,
        },
        test_acceptance_code=test_acceptance,
        test_invariants_code=test_invariants,
        difficulty_record=difficulty,
        expected_files=[
            "src/raft_consensus/raft_node.py",
            "src/raft_consensus/election_timer.py",
            "src/raft_consensus/rpc_transport.py",
            "src/raft_consensus/log_manager.py",
            "src/raft_consensus/state_machine.py",
        ],
    )


# =============================================================================
# CANDIDATE 42 (Tier 3: FAM-T3-02)
# =============================================================================

def build_candidate_42() -> CandidateTaskPackage:
    """Tier 3: Distributed Read-Repair Cache Mesh with Version Vectors & Quorum Invalidation (5 files)."""
    task_id = "p8e-calibration-42"
    tier = "Tier 3"
    domain_family = "Distributed Storage & Mesh Coordination"

    mesh_init = \'\'\'"""Distributed cache mesh coordinator."""

from src.cache_mesh.mesh_node import MeshNode
from src.cache_mesh.quorum_evaluator import QuorumEvaluator, QuorumUnavailableError
from src.cache_mesh.version_tracker import VersionVector, CacheItem
from src.cache_mesh.repair_worker import RepairWorker


class CacheMesh:
    def __init__(self, node_ids: list[str], read_quorum: int = 2, write_quorum: int = 2):
        self.node_ids = node_ids
        self.nodes = {nid: MeshNode(nid) for nid in node_ids}
        self.quorum_evaluator = QuorumEvaluator(read_quorum=read_quorum, write_quorum=write_quorum, total_nodes=len(node_ids))
        self.repair_worker = RepairWorker(self.nodes)

    def get(self, key: str, auto_repair: bool = True):
        # Defect: Reads from single node without quorum evaluation or read-repair
        first_node = list(self.nodes.values())[0]
        item = first_node.local_get(key)
        return item.value if item and not item.deleted else None

    def put(self, key: str, value):
        # Defect: Puts to single node without quorum check or version vector advancement
        first_node = list(self.nodes.values())[0]
        first_node.local_put(key, value, VersionVector())
        return True
\'\'\'

    mesh_ref = \'\'\'"""Distributed cache mesh coordinator."""

from src.cache_mesh.mesh_node import MeshNode
from src.cache_mesh.quorum_evaluator import QuorumEvaluator, QuorumUnavailableError
from src.cache_mesh.version_tracker import VersionVector, CacheItem
from src.cache_mesh.repair_worker import RepairWorker


class CacheMesh:
    def __init__(self, node_ids: list[str], read_quorum: int = 2, write_quorum: int = 2):
        self.node_ids = node_ids
        self.nodes = {nid: MeshNode(nid) for nid in node_ids}
        self.quorum_evaluator = QuorumEvaluator(read_quorum=read_quorum, write_quorum=write_quorum, total_nodes=len(node_ids))
        self.repair_worker = RepairWorker(self.nodes)

    def get(self, key: str, auto_repair: bool = True):
        responses = []
        for nid, node in self.nodes.items():
            if node.is_online:
                item = node.local_get(key)
                responses.append((nid, item))

        freshest, stale_nodes = self.quorum_evaluator.evaluate_read_quorum(responses)

        if auto_repair and freshest is not None and stale_nodes:
            self.repair_worker.enqueue_repair(key, freshest, stale_nodes)
            self.repair_worker.flush_repairs()

        if freshest is None or freshest.deleted:
            return None
        return freshest.value

    def put(self, key: str, value):
        # Gather latest version from online nodes
        current_version = VersionVector()
        for nid, node in self.nodes.items():
            if node.is_online:
                it = node.local_get(key)
                if it is not None:
                    current_version = current_version.merge(it.version)

        # Coordinate write by incrementing version
        leader_id = self.node_ids[0]
        new_version = current_version.increment(leader_id)

        acks = []
        for nid, node in self.nodes.items():
            if node.is_online:
                node.local_put(key, value, new_version)
                acks.append(nid)

        self.quorum_evaluator.evaluate_write_quorum(acks)
        return new_version

    def delete(self, key: str):
        current_version = VersionVector()
        for nid, node in self.nodes.items():
            if node.is_online:
                it = node.local_get(key)
                if it is not None:
                    current_version = current_version.merge(it.version)

        leader_id = self.node_ids[0]
        new_version = current_version.increment(leader_id)

        acks = []
        for nid, node in self.nodes.items():
            if node.is_online:
                node.local_delete(key, new_version)
                acks.append(nid)

        self.quorum_evaluator.evaluate_write_quorum(acks)
        return True
\'\'\'

    node_init = \'\'\'"""Cache mesh peer storage node."""

from src.cache_mesh.version_tracker import VersionVector, CacheItem


class MeshNode:
    def __init__(self, node_id: str):
        self.node_id = node_id
        self.storage: dict[str, CacheItem] = {}
        self.is_online: bool = True

    def local_get(self, key: str) -> CacheItem | None:
        return self.storage.get(key)

    def local_put(self, key: str, value, version: VersionVector) -> CacheItem:
        # Defect: Ignores incoming version and stores a blank VersionVector
        item = CacheItem(key=key, value=value, version=VersionVector())
        self.storage[key] = item
        return item

    def local_delete(self, key: str, version: VersionVector) -> CacheItem:
        # Defect: Deletes key completely instead of recording tombstone
        item = CacheItem(key=key, value=None, version=VersionVector(), deleted=True)
        self.storage.pop(key, None)
        return item
\'\'\'

    node_ref = \'\'\'"""Cache mesh peer storage node."""

from src.cache_mesh.version_tracker import VersionVector, CacheItem


class MeshNode:
    def __init__(self, node_id: str):
        self.node_id = node_id
        self.storage: dict[str, CacheItem] = {}
        self.is_online: bool = True

    def local_get(self, key: str) -> CacheItem | None:
        return self.storage.get(key)

    def local_put(self, key: str, value, version: VersionVector) -> CacheItem:
        item = CacheItem(key=key, value=value, version=version, deleted=False)
        self.storage[key] = item
        return item

    def local_delete(self, key: str, version: VersionVector) -> CacheItem:
        item = CacheItem(key=key, value=None, version=version, deleted=True)
        self.storage[key] = item
        return item
\'\'\'

    quorum_init = \'\'\'"""Quorum evaluation for read/write operations."""

from src.cache_mesh.version_tracker import CacheItem


class QuorumUnavailableError(Exception):
    pass


class QuorumEvaluator:
    def __init__(self, read_quorum: int = 2, write_quorum: int = 2, total_nodes: int = 3):
        self.read_quorum = read_quorum
        self.write_quorum = write_quorum
        self.total_nodes = total_nodes

    def evaluate_read_quorum(self, responses: list[tuple[str, CacheItem | None]]) -> tuple[CacheItem | None, list[str]]:
        # Defect: Does not check read quorum threshold and returns empty stale nodes
        if not responses:
            return None, []
        return responses[0][1], []

    def evaluate_write_quorum(self, acknowledgments: list[str]) -> bool:
        # Defect: Always returns True without validating write_quorum
        return True
\'\'\'

    quorum_ref = \'\'\'"""Quorum evaluation for read/write operations."""

from src.cache_mesh.version_tracker import CacheItem


class QuorumUnavailableError(Exception):
    pass


class QuorumEvaluator:
    def __init__(self, read_quorum: int = 2, write_quorum: int = 2, total_nodes: int = 3):
        if read_quorum <= 0 or write_quorum <= 0:
            raise ValueError("Quorum values must be strictly positive")
        self.read_quorum = read_quorum
        self.write_quorum = write_quorum
        self.total_nodes = total_nodes

    def evaluate_read_quorum(self, responses: list[tuple[str, CacheItem | None]]) -> tuple[CacheItem | None, list[str]]:
        if len(responses) < self.read_quorum:
            raise QuorumUnavailableError(f"Read quorum requires {self.read_quorum} responses, got {len(responses)}")

        non_empty = [item for _, item in responses if item is not None]
        if not non_empty:
            return None, []

        # Find freshest item using version dominance
        freshest = non_empty[0]
        for item in non_empty[1:]:
            if item.version.dominates(freshest.version):
                freshest = item

        # Identify stale nodes
        stale_nodes = []
        for nid, item in responses:
            if item is None:
                stale_nodes.append(nid)
            elif freshest.version.dominates(item.version):
                stale_nodes.append(nid)

        return freshest, stale_nodes

    def evaluate_write_quorum(self, acknowledgments: list[str]) -> bool:
        if len(acknowledgments) < self.write_quorum:
            raise QuorumUnavailableError(f"Write quorum requires {self.write_quorum} acks, got {len(acknowledgments)}")
        return True
\'\'\'

    version_init = \'\'\'"""Version vector tracking and item definitions."""

from dataclasses import dataclass, field


@dataclass
class VersionVector:
    clocks: dict[str, int] = field(default_factory=dict)

    def increment(self, node_id: str) -> "VersionVector":
        new_clocks = dict(self.clocks)
        new_clocks[node_id] = new_clocks.get(node_id, 0) + 1
        return VersionVector(new_clocks)

    def dominates(self, other: "VersionVector") -> bool:
        # Defect: Always returns False, breaking partial order comparisons
        return False

    def merge(self, other: "VersionVector") -> "VersionVector":
        merged = dict(self.clocks)
        for nid, val in other.clocks.items():
            merged[nid] = max(merged.get(nid, 0), val)
        return VersionVector(merged)


@dataclass
class CacheItem:
    key: str
    value: any
    version: VersionVector
    deleted: bool = False
\'\'\'

    version_ref = \'\'\'"""Version vector tracking and item definitions."""

from dataclasses import dataclass, field


@dataclass
class VersionVector:
    clocks: dict[str, int] = field(default_factory=dict)

    def increment(self, node_id: str) -> "VersionVector":
        new_clocks = dict(self.clocks)
        new_clocks[node_id] = new_clocks.get(node_id, 0) + 1
        return VersionVector(new_clocks)

    def dominates(self, other: "VersionVector") -> bool:
        all_keys = set(self.clocks.keys()) | set(other.clocks.keys())
        greater_in_at_least_one = False
        for k in all_keys:
            v_self = self.clocks.get(k, 0)
            v_other = other.clocks.get(k, 0)
            if v_self < v_other:
                return False
            if v_self > v_other:
                greater_in_at_least_one = True
        return greater_in_at_least_one

    def merge(self, other: "VersionVector") -> "VersionVector":
        merged = dict(self.clocks)
        for nid, val in other.clocks.items():
            merged[nid] = max(merged.get(nid, 0), val)
        return VersionVector(merged)


@dataclass
class CacheItem:
    key: str
    value: any
    version: VersionVector
    deleted: bool = False
\'\'\'

    repair_init = \'\'\'"""Background read-repair synchronization worker."""

from src.cache_mesh.version_tracker import CacheItem


class RepairWorker:
    def __init__(self, nodes: dict):
        self.nodes = nodes
        self.pending_repairs: list[tuple[str, CacheItem, list[str]]] = []

    def enqueue_repair(self, key: str, freshest: CacheItem, stale_nodes: list[str]):
        self.pending_repairs.append((key, freshest, stale_nodes))

    def flush_repairs(self) -> int:
        # Defect: Clears pending repairs without updating stale node storage
        repaired = len(self.pending_repairs)
        self.pending_repairs.clear()
        return 0
\'\'\'

    repair_ref = \'\'\'"""Background read-repair synchronization worker."""

from src.cache_mesh.version_tracker import CacheItem


class RepairWorker:
    def __init__(self, nodes: dict):
        self.nodes = nodes
        self.pending_repairs: list[tuple[str, CacheItem, list[str]]] = []

    def enqueue_repair(self, key: str, freshest: CacheItem, stale_nodes: list[str]):
        self.pending_repairs.append((key, freshest, stale_nodes))

    def flush_repairs(self) -> int:
        total_applied = 0
        for key, freshest, stale_nodes in self.pending_repairs:
            for nid in stale_nodes:
                node = self.nodes.get(nid)
                if node is not None and node.is_online:
                    if freshest.deleted:
                        node.local_delete(key, freshest.version)
                    else:
                        node.local_put(key, freshest.value, freshest.version)
                    total_applied += 1
        self.pending_repairs.clear()
        return total_applied
\'\'\'

    test_acceptance = \'\'\'"""Acceptance tests for distributed cache mesh."""

import pytest
from src.cache_mesh.cache_mesh import CacheMesh
from src.cache_mesh.version_tracker import VersionVector, CacheItem


def test_acceptance_cache_mesh_put_and_quorum_get():
    mesh = CacheMesh(node_ids=["node1", "node2", "node3"], read_quorum=2, write_quorum=2)
    mesh.put("alpha_key", "value_100")

    val = mesh.get("alpha_key")
    assert val == "value_100"


def test_acceptance_cache_mesh_read_repair_synchronization():
    mesh = CacheMesh(node_ids=["node1", "node2", "node3"], read_quorum=2, write_quorum=2)
    mesh.put("repair_key", "initial_val")

    # Manually downgrade node3 to simulate stale partition
    stale_version = VersionVector({"node1": 0})
    mesh.nodes["node3"].storage["repair_key"] = CacheItem(
        key="repair_key", value="stale_old_val", version=stale_version
    )

    # Perform quorum read which should trigger read-repair on node3
    val = mesh.get("repair_key", auto_repair=True)
    assert val == "initial_val"

    # Verify node3 now has the updated freshest value
    repaired_item = mesh.nodes["node3"].local_get("repair_key")
    assert repaired_item.value == "initial_val"


def test_acceptance_cache_mesh_delete_tombstone():
    mesh = CacheMesh(node_ids=["node1", "node2", "node3"], read_quorum=2, write_quorum=2)
    mesh.put("del_key", "to_be_deleted")
    assert mesh.get("del_key") == "to_be_deleted"

    mesh.delete("del_key")
    assert mesh.get("del_key") is None
\'\'\'

    test_invariants = \'\'\'"""Invariant tests for distributed cache mesh."""

import pytest
from src.cache_mesh.cache_mesh import CacheMesh
from src.cache_mesh.quorum_evaluator import QuorumEvaluator, QuorumUnavailableError
from src.cache_mesh.version_tracker import VersionVector


def test_invariant_version_vector_partial_order():
    v1 = VersionVector({"n1": 1, "n2": 1})
    v2 = VersionVector({"n1": 2, "n2": 1})
    v3 = VersionVector({"n1": 1, "n2": 2})

    assert v2.dominates(v1) is True
    assert v1.dominates(v2) is False
    # Concurrent versions should not dominate each other
    assert v2.dominates(v3) is False
    assert v3.dominates(v2) is False


def test_invariant_read_quorum_unavailable():
    evaluator = QuorumEvaluator(read_quorum=3, write_quorum=2, total_nodes=3)
    # Only 2 responses when 3 are required
    with pytest.raises(QuorumUnavailableError):
        evaluator.evaluate_read_quorum([("n1", None), ("n2", None)])


def test_invariant_write_quorum_unavailable():
    evaluator = QuorumEvaluator(read_quorum=2, write_quorum=3, total_nodes=3)
    # Only 2 acks when 3 are required
    with pytest.raises(QuorumUnavailableError):
        evaluator.evaluate_write_quorum(["n1", "n2"])
\'\'\'

    difficulty = StructuredDifficultyRecord(
        task_id=task_id,
        tier=tier,
        domain_family=domain_family,
        affected_files_count=5,
        relevant_modules_count=5,
        dependency_graph_characteristics="Mesh coordinator architecture connecting node storage peers, quorum evaluator, version vector partial order math, and background repair queue.",
        cross_boundary_contracts="Coordinates read/write quorum thresholds, partial order version vector comparisons, and asynchronous storage peer update synchronization.",
        state_concurrency_requirements="Peer nodes handle concurrent read responses with version vector dominance tracking and read-repair synchronization across storage partitions.",
        expected_reasoning_horizon="Requires multi-file understanding of distributed quorum reads and writes, vector clocks, and eventual consistency repair mechanics.",
        expected_non_local_failure_modes="Failure in version tracking causes stale value reads; failure in repair worker leaves partition nodes desynchronized indefinitely.",
        why_int5_alone_insufficient="Single-file edits fail because quorum consensus requires simultaneous coordination across evaluator, version algebra, and mesh dispatcher.",
        why_not_merely_more_tokens="Complexity arises from distributed quorum math, version vector dominance logic, and repair synchronization rather than code volume.",
    )

    return CandidateTaskPackage(
        task_id=task_id,
        tier=tier,
        domain_family=domain_family,
        description="Implement a distributed read-repair cache mesh with version vector dominance tracking and quorum evaluations across 5 files.",
        acceptance_criteria=(
            "CacheMesh coordinates quorum writes and reads across peer storage nodes without dropping updates.",
            "Read-repair automatically detects stale peer nodes during quorum reads and synchronizes freshest values.",
            "Deletes record tombstones that propagate across quorum evaluations and mask deleted items.",
        ),
        invariant_criteria=(
            "VersionVector dominates method strictly follows partial order vector clock rules.",
            "QuorumEvaluator raises QuorumUnavailableError when read responses fall below read quorum threshold.",
            "QuorumEvaluator raises QuorumUnavailableError when write acknowledgments fall below write quorum threshold.",
        ),
        initial_files={
            "src/cache_mesh/cache_mesh.py": mesh_init,
            "src/cache_mesh/mesh_node.py": node_init,
            "src/cache_mesh/quorum_evaluator.py": quorum_init,
            "src/cache_mesh/version_tracker.py": version_init,
            "src/cache_mesh/repair_worker.py": repair_init,
        },
        reference_solution={
            "src/cache_mesh/cache_mesh.py": mesh_ref,
            "src/cache_mesh/mesh_node.py": node_ref,
            "src/cache_mesh/quorum_evaluator.py": quorum_ref,
            "src/cache_mesh/version_tracker.py": version_ref,
            "src/cache_mesh/repair_worker.py": repair_ref,
        },
        test_acceptance_code=test_acceptance,
        test_invariants_code=test_invariants,
        difficulty_record=difficulty,
        expected_files=[
            "src/cache_mesh/cache_mesh.py",
            "src/cache_mesh/mesh_node.py",
            "src/cache_mesh/quorum_evaluator.py",
            "src/cache_mesh/version_tracker.py",
            "src/cache_mesh/repair_worker.py",
        ],
    )


# =============================================================================
# PERSISTENCE & EXECUTION INFRASTRUCTURE
# =============================================================================

def save_candidate_to_disk(package: CandidateTaskPackage, base_dir: str):
    cand_dir = os.path.join(base_dir, package.task_id)
    ws_dir = os.path.join(cand_dir, "workspace")
    oracle_dir = os.path.join(cand_dir, "oracle")

    os.makedirs(cand_dir, exist_ok=True)
    os.makedirs(ws_dir, exist_ok=True)
    os.makedirs(oracle_dir, exist_ok=True)

    spec_dict = package.to_manifest_dict()
    with open(os.path.join(cand_dir, "task_spec.json"), "w", encoding="utf-8") as f:
        json.dump(spec_dict, f, indent=2)

    with open(os.path.join(cand_dir, "difficulty_record.json"), "w", encoding="utf-8") as f:
        json.dump(package.difficulty_record.to_dict(), f, indent=2)

    for rel_path, content in package.initial_files.items():
        dest = os.path.join(ws_dir, rel_path)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "w", encoding="utf-8") as f:
            f.write(content)

    tests_dir = os.path.join(ws_dir, "tests")
    os.makedirs(tests_dir, exist_ok=True)
    with open(os.path.join(tests_dir, "test_acceptance.py"), "w", encoding="utf-8") as f:
        f.write(package.test_acceptance_code)
    with open(os.path.join(tests_dir, "test_invariants.py"), "w", encoding="utf-8") as f:
        f.write(package.test_invariants_code)

    for rel_path, content in package.reference_solution.items():
        dest = os.path.join(oracle_dir, rel_path)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "w", encoding="utf-8") as f:
            f.write(content)

    print(f"Saved candidate {package.task_id} to {cand_dir}")


def get_all_batch7_candidates() -> list[CandidateTaskPackage]:
    return [
        build_candidate_37(),
        build_candidate_38(),
        build_candidate_39(),
        build_candidate_40(),
        build_candidate_41(),
        build_candidate_42(),
    ]


def main():
    base_dir = "scratch/phase8e_authoring/candidates"
    cands = get_all_batch7_candidates()
    manifest = {
        "manifest_version": "1.0.0-Phase8E.9",
        "description": "Batch 7 calibration candidates (p8e-calibration-37 to 42)",
        "candidates": {},
    }
    for c in cands:
        save_candidate_to_disk(c, base_dir)
        manifest["candidates"][c.task_id] = c.to_manifest_dict()

    manifest_path = "scratch/phase8e_authoring/manifests/batch7_candidates_manifest.json"
    os.makedirs(os.path.dirname(manifest_path), exist_ok=True)
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
    print(f"Saved batch 7 manifest to {manifest_path}")


if __name__ == "__main__":
    main()
'''

with open("scratch/phase8e_authoring/build_batch7_candidates.py", "a", encoding="utf-8") as f:
    f.write(code_41_42)

print("Appended candidate 41, 42, and main infrastructure successfully!")
