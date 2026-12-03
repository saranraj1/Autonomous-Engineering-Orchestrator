"""Tests for Phase 8E.3 oracle and non-locality hardening in qualification engine."""

import pytest
import os
from experiments.scratch.phase8e_authoring.qualification.models import (
    CandidateTaskPackage,
    StructuredDifficultyRecord,
    GateStatus,
)
from experiments.scratch.phase8e_authoring.qualification.engine import QualificationEngine


@pytest.fixture
def base_difficulty_record():
    return StructuredDifficultyRecord(
        task_id="test-task",
        tier="Tier 1",
        domain_family="Core Testing",
        affected_files_count=3,
        relevant_modules_count=3,
        dependency_graph_characteristics="Hierarchical graph for unit testing purposes",
        cross_boundary_contracts="Typed dataclass contracts across module boundaries",
        state_concurrency_requirements="Synchronous deterministic state machine execution",
        expected_reasoning_horizon="Cross-module contract synchronization across multiple files",
        expected_non_local_failure_modes="Local patch leaves downstream caller signature broken",
        why_int5_alone_insufficient="Local traceback does not expose multi-file schema discrepancy",
        why_not_merely_more_tokens="Structural multi-module coordination requires non-local reasoning",
    )


@pytest.mark.asyncio
async def test_gate1_rejects_target_file_mismatch(base_difficulty_record):
    """Gate 1 must fail if declared expected_files differs from actual modified files."""
    engine = QualificationEngine()
    
    # Candidate where reference modifies src/a.py and src/b.py, but expected_files only lists src/a.py
    package = CandidateTaskPackage(
        task_id="test-mismatch",
        title="Test Target File Mismatch",
        tier="Tier 1",
        domain_family="Core Testing",
        description="A task with target file mismatch between declaration and reference.",
        acceptance_criteria=("Criteria 1", "Criteria 2"),
        invariant_criteria=("Invariant 1", "Invariant 2"),
        initial_files={
            "src/a.py": "x = 1\n",
            "src/b.py": "y = 1\n",
            "src/c.py": "z = 1\n",
        },
        reference_solution={
            "src/a.py": "x = 2\n",
            "src/b.py": "y = 2\n",  # Modified, but omitted from expected_files
            "src/c.py": "z = 1\n",
        },
        test_acceptance_code="from src.a import x\nfrom src.b import y\ndef test_acc():\n    assert x == 2 and y == 2\n",
        test_invariants_code="def test_inv():\n    assert True is True\n",
        difficulty_record=base_difficulty_record,
        expected_files=("src/a.py",),  # src/b.py omitted!
    )

    res_g1, _ = await engine._evaluate_gate_1_oracle_solvability(package, timeout_seconds=10.0)
    assert res_g1.status == GateStatus.FAIL
    assert "Target file mismatch" in res_g1.error_message


@pytest.mark.asyncio
async def test_gate2_rejects_task_whose_acceptance_tests_already_pass(base_difficulty_record):
    """Gate 2 must fail if untouched workspace already passes test_acceptance.py."""
    engine = QualificationEngine()

    # Candidate where initial code already satisfies test_acceptance.py, but fails invariant
    package = CandidateTaskPackage(
        task_id="test-acceptance-already-passing",
        title="Test Initial Acceptance Pass Rejection",
        tier="Tier 1",
        domain_family="Core Testing",
        description="A task whose acceptance test already passes in untouched code.",
        acceptance_criteria=("Criteria 1", "Criteria 2"),
        invariant_criteria=("Invariant 1", "Invariant 2"),
        initial_files={
            "src/a.py": "x = 10\n",
            "src/b.py": "y = 20\n",
            "src/c.py": "z = 30\n",
        },
        reference_solution={
            "src/a.py": "x = 10\n",
            "src/b.py": "y = 20\n",
            "src/c.py": "z = 40\n",
        },
        # Acceptance test already passes in initial code!
        test_acceptance_code="from src.a import x\ndef test_acc():\n    assert x == 10\n",
        # Only invariant fails in initial code
        test_invariants_code="from src.c import z\ndef test_inv():\n    assert z == 40\n",
        difficulty_record=base_difficulty_record,
        expected_files=("src/c.py",),
    )

    res_g2, _ = await engine._evaluate_gate_2_initial_defect(package, timeout_seconds=10.0)
    assert res_g2.status == GateStatus.FAIL
    assert "acceptance tests" in res_g2.error_message.lower()
