"""Acceptance tests for Raft consensus engine."""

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
