"""Acceptance tests for SemVer constraint resolution and solver mechanics."""

import pytest
from src.semver_solver.solver import DependencySolver, VersionConflictError


def test_resolve_caret_and_tilde_constraints():
    solver = DependencySolver()
    pool = ["1.0.0", "1.2.0", "1.2.4", "1.3.0", "2.0.0", "2.1.0"]
    # Caret constraint ^1.2.0 allows up to < 2.0.0
    res = solver.resolve(pool, ["^1.2.0"])
    assert res == "1.3.0"

    # Tilde constraint ~1.2.0 allows up to < 1.3.0
    res_tilde = solver.resolve(pool, ["~1.2.0"])
    assert res_tilde == "1.2.4"


def test_resolve_multiple_intersecting_constraints():
    solver = DependencySolver()
    pool = ["1.1.0", "1.2.0", "1.2.5", "1.3.0", "1.4.0"]
    # Intersection: >=1.2.0 and <1.3.0
    res = solver.resolve(pool, [">=1.2.0", "<1.3.0"])
    assert res == "1.2.5"


def test_conflict_raises_exception():
    solver = DependencySolver()
    pool = ["1.0.0", "1.1.0", "2.0.0"]
    # Incompatible constraints
    with pytest.raises(VersionConflictError):
        solver.resolve(pool, [">=2.0.0", "<1.5.0"])
