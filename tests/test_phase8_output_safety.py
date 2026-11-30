"""Test Phase 8 Code Output Safety, Extraction Hardening, and AST Pre-Flight Gate."""

import os
import pytest
import tempfile
from pathlib import Path

from src.benchmarking.multi_agent.roles import (
    GeneratedSourceSyntaxError,
    PathTraversalSecurityError,
    RoleOutputParseError,
    parse_and_validate_code_mutations,
)


def test_clean_json_extraction():
    raw = '{"main.py": "def hello():\\n    return 42\\n"}'
    res = parse_and_validate_code_mutations(raw, expected_files=("main.py",))
    assert "main.py" in res
    assert res["main.py"] == "def hello():\n    return 42\n"


def test_json_fenced_extraction():
    raw = "```json\n{\n  \"utils.py\": \"def add(a, b):\\n    return a + b\\n\"\n}\n```"
    res = parse_and_validate_code_mutations(raw, expected_files=("utils.py",))
    assert "utils.py" in res
    assert "def add(a, b):" in res["utils.py"]


def test_nested_files_json_extraction():
    raw = '{"files": {"pkg/sub.py": "class Sub:\\n    pass\\n"}}'
    res = parse_and_validate_code_mutations(raw, expected_files=("pkg/sub.py",))
    assert "pkg/sub.py" in res
    assert "class Sub:" in res["pkg/sub.py"]


def test_markdown_python_fence_extraction_with_preamble_and_trailer():
    raw = (
        "Here is the complete implementation for the requested module:\n\n"
        "```python\n"
        "def compute_total(items):\n"
        "    return sum(items)\n"
        "```\n\n"
        "This function satisfies all acceptance criteria."
    )
    res = parse_and_validate_code_mutations(raw, expected_files=("total.py",))
    assert "total.py" in res
    assert res["total.py"].strip() == "def compute_total(items):\n    return sum(items)"
    assert "Here is the complete" not in res["total.py"]
    assert "acceptance criteria" not in res["total.py"]


def test_markdown_py_fence_extraction():
    raw = "```py\nx = 10\ny = 20\n```"
    res = parse_and_validate_code_mutations(raw, expected_files=("config.py",))
    assert "config.py" in res
    assert "x = 10" in res["config.py"]


def test_ast_preflight_gate_rejects_syntax_error():
    raw = (
        "```python\n"
        "def broken_function(\n"
        "    return 42\n"
        "```"
    )
    with pytest.raises(GeneratedSourceSyntaxError) as exc_info:
        parse_and_validate_code_mutations(raw, expected_files=("broken.py",))
    assert "GENERATED_SOURCE_SYNTAX_INVALID" in str(exc_info.value)


def test_empty_response_fails_closed():
    with pytest.raises(RoleOutputParseError) as exc_info:
        parse_and_validate_code_mutations("", expected_files=("app.py",))
    assert "Empty model response" in str(exc_info.value)


def test_unparseable_conversational_text_fails_closed():
    raw = "I am sorry, but I cannot write this code right now without more specifications."
    with pytest.raises(RoleOutputParseError) as exc_info:
        parse_and_validate_code_mutations(raw, expected_files=("app.py",))
    assert "ROLE_OUTPUT_PARSE_ERROR" in str(exc_info.value)


def test_multiple_code_blocks():
    raw = (
        "Step 1:\n```python\ndef first(): pass\n```\n"
        "Step 2:\n```python\ndef second(): pass\n```\n"
    )
    res = parse_and_validate_code_mutations(raw, expected_files=("steps.py",))
    assert "steps.py" in res
    assert "def first():" in res["steps.py"]
