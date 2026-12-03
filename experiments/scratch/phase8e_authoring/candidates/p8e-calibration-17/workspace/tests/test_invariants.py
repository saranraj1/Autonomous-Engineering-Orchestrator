"""Invariant tests for lease expiration, demotion, and stale token rejection."""

import pytest
from src.election_coordinator import ElectionCoordinator

def test_expired_lease_demotes_leader_and_raises_timeout_error():
    coord = ElectionCoordinator("node-1", total_nodes=3)
    coord.start_election(votes_granted=2, now=10.0)
    
    # Lease duration is 5.0s -> expires at 15.0s. At 16.0s, step must fail
    with pytest.raises(TimeoutError, match="leader lease expired"):
        coord.execute_leader_step(now=16.0)
    
    assert coord.state.role == "FOLLOWER"
    assert coord.active_fencing_token is None

def test_unauthorized_node_cannot_execute_leader_step():
    coord = ElectionCoordinator("node-2", total_nodes=3)
    coord.start_election(votes_granted=1, now=10.0)  # Fails majority (1 < 2)
    assert coord.state.role == "FOLLOWER"
    
    with pytest.raises(PermissionError, match="not LEADER"):
        coord.execute_leader_step(now=10.5)
