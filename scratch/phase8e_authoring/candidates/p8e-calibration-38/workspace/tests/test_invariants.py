"""Invariant tests for SemVer parsing, ordering, and caret operator mathematics."""

import pytest
from src.semver_solver.version_parser import SemVer
from src.semver_solver.constraint_evaluator import ConstraintEvaluator


def test_semver_numerical_ordering_invariant():
    v1 = SemVer.parse("1.2.9")
    v2 = SemVer.parse("1.2.10")
    # Numerical ordering must hold (10 > 9, unlike alphabetical)
    assert v1 < v2
    assert v2 > v1
    assert v1 != v2

    v_major = SemVer.parse("2.0.0")
    assert v2 < v_major


def test_caret_zero_major_invariants():
    evaluator = ConstraintEvaluator()
    # ^0.2.3 must allow 0.2.4 but reject 0.3.0
    c = "^0.2.3"
    assert evaluator.satisfies(SemVer.parse("0.2.3"), c) is True
    assert evaluator.satisfies(SemVer.parse("0.2.9"), c) is True
    assert evaluator.satisfies(SemVer.parse("0.3.0"), c) is False
    assert evaluator.satisfies(SemVer.parse("0.2.2"), c) is False
