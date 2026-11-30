"""Acceptance tests for leader election, fencing token generation, and lease renewal."""

from src.election_coordinator import ElectionCoordinator

def test_election_win_grants_leader_and_monotonic_fencing_token():
    coord = ElectionCoordinator("node-1", total_nodes=3)
    won = coord.start_election(votes_granted=2, now=10.0)
    assert won is True
    assert coord.state.role == "LEADER"
    assert coord.active_fencing_token == 1
    
    # Leader step succeeds with valid lease
    res = coord.execute_leader_step(now=12.0)
    assert res["status"] == "SUCCESS"
    assert res["token"] == 1

def test_subsequent_election_increments_fencing_token():
    coord1 = ElectionCoordinator("node-1", total_nodes=3)
    coord1.start_election(votes_granted=2, now=10.0)
    token1 = coord1.active_fencing_token
    
    # New election on same coordinator
    coord1.start_election(votes_granted=2, now=20.0)
    token2 = coord1.active_fencing_token
    assert token2 > token1
