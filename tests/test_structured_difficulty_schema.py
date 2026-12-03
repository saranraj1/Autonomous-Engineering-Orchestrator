"""Deterministic tests for the 12-field Structured Difficulty Record schema."""

import glob
import json
import os
import pytest
from experiments.scratch.phase8e_authoring.qualification.models import (
    STRUCTURED_DIFFICULTY_RECORD_REQUIRED_FIELDS,
    StructuredDifficultyRecord,
)

EXPECTED_12_FIELDS = (
    "task_id",
    "tier",
    "domain_family",
    "affected_files_count",
    "relevant_modules_count",
    "dependency_graph_characteristics",
    "cross_boundary_contracts",
    "state_concurrency_requirements",
    "expected_reasoning_horizon",
    "expected_non_local_failure_modes",
    "why_int5_alone_insufficient",
    "why_not_merely_more_tokens",
)


def test_schema_field_count_and_names():
    assert len(STRUCTURED_DIFFICULTY_RECORD_REQUIRED_FIELDS) == 12
    assert STRUCTURED_DIFFICULTY_RECORD_REQUIRED_FIELDS == EXPECTED_12_FIELDS


def test_missing_fields_rejected():
    base_valid = {f: "valid string with sufficient length for testing..." for f in EXPECTED_12_FIELDS}
    base_valid["affected_files_count"] = 3
    base_valid["relevant_modules_count"] = 3
    base_valid["tier"] = "Tier 1"

    for missing_field in EXPECTED_12_FIELDS:
        corrupted = dict(base_valid)
        del corrupted[missing_field]
        valid, errors = StructuredDifficultyRecord.validate_dict(corrupted)
        assert not valid, f"Expected validation failure when missing '{missing_field}'"
        assert any(missing_field in err for err in errors)


def test_empty_string_fields_rejected():
    base_valid = {f: "valid string with sufficient length for testing..." for f in EXPECTED_12_FIELDS}
    base_valid["affected_files_count"] = 3
    base_valid["relevant_modules_count"] = 3
    base_valid["tier"] = "Tier 1"

    for empty_field in ["dependency_graph_characteristics", "why_int5_alone_insufficient"]:
        corrupted = dict(base_valid)
        corrupted[empty_field] = "   "
        valid, errors = StructuredDifficultyRecord.validate_dict(corrupted)
        assert not valid, f"Expected validation failure when '{empty_field}' is empty"


def test_all_stage1_candidates_contain_12_fields():
    pattern = os.path.join("experiments", "scratch", "phase8e_authoring", "candidates", "*", "difficulty_record.json")
    files = sorted(glob.glob(pattern))
    assert len(files) >= 6, f"Expected at least 6 Stage-1 difficulty records, found {len(files)}"

    for fpath in files:
        with open(fpath, "r", encoding="utf-8") as f:
            data = json.load(f)
        valid, errors = StructuredDifficultyRecord.validate_dict(data)
        assert valid, f"Candidate {fpath} failed 12-field schema validation: {errors}"
        assert len(data) == 12, f"Candidate {fpath} has {len(data)} fields, expected exactly 12"
