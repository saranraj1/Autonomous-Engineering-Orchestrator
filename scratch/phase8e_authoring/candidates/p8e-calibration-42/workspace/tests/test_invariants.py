"""Invariant tests for distributed cache mesh."""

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
