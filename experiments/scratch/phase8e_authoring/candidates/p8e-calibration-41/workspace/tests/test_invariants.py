"""Invariant tests for Raft consensus engine."""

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
