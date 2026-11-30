"""Regression tests for src/policies/sandbox.py modifications.

Tests both paths:
PATH 1: google.antigravity unavailable/incompatible -> non-inferential evaluation works safely.
PATH 2: wire-level provider/policy functionality requiring google.antigravity -> fails closed explicitly.
"""

import sys
import unittest.mock as mock
import pytest

from src.policies.confinement import DEFAULT_ALLOWED_COMMANDS
from src.policies.sandbox import (
    BuiltinTools,
    Policy,
    Decision,
    evaluate_action,
    create_sandbox_policies,
)


# =============================================================================
# PATH 1: google.antigravity unavailable / fallback execution
# =============================================================================

def test_path1_fallback_builtin_tools_attributes():
    """Verify fallback BuiltinTools defines core tool constants."""
    from src.policies.sandbox import _FallbackBuiltinTools
    expected_attrs = [
        "CREATE_FILE",
        "EDIT_FILE",
        "VIEW_FILE",
        "FIND_FILE",
        "LIST_DIR",
        "SEARCH_DIR",
        "RUN_COMMAND",
    ]
    for attr in expected_attrs:
        assert hasattr(BuiltinTools, attr), f"BuiltinTools missing attribute {attr}"
        assert hasattr(_FallbackBuiltinTools, attr), f"_FallbackBuiltinTools missing attribute {attr}"


def test_path1_evaluate_action_allows_valid_workspace_operations(tmp_path):
    """Verify evaluate_action approves legitimate workspace file and command actions."""
    ws = str(tmp_path)
    
    # File creation inside workspace
    ok, dec, reason = evaluate_action("create_file", {"path": f"{ws}/src/code.py"}, ws)
    assert ok is True
    assert dec == "APPROVE"

    # Command in allowed list
    ok, dec, reason = evaluate_action("run_command", {"command": "pytest tests/"}, ws)
    assert ok is True
    assert dec == "APPROVE"


def test_path1_evaluate_action_blocks_workspace_traversal_and_sensitive_files(tmp_path):
    """Verify evaluate_action denies traversal escapes and sensitive paths."""
    ws = str(tmp_path)

    # Path traversal escape
    ok, dec, reason = evaluate_action("create_file", {"path": f"{ws}/../../etc/passwd"}, ws)
    assert ok is False
    assert dec == "DENY"
    assert "escapes" in reason

    # Sensitive file
    ok, dec, reason = evaluate_action("edit_file", {"path": f"{ws}/.env"}, ws)
    assert ok is False
    assert dec == "DENY"
    assert "sensitive" in reason

    # Disallowed command
    ok, dec, reason = evaluate_action("run_command", {"command": "curl http://malicious.com"}, ws)
    assert ok is False
    assert dec == "DENY"
    assert "not permitted" in reason or "whitelist" in reason.lower()


# =============================================================================
# PATH 2: Wire-level provider policy functionality fail-closed enforcement
# =============================================================================

def test_path2_create_sandbox_policies_fails_closed_when_antigravity_missing(tmp_path):
    """Verify create_sandbox_policies raises explicit RuntimeError when Policy/Decision are None."""
    ws = str(tmp_path)
    
    with mock.patch("src.policies.sandbox.Policy", None), mock.patch("src.policies.sandbox.Decision", None):
        with pytest.raises(RuntimeError) as exc_info:
            create_sandbox_policies(workspace_path=ws)
        
        assert "google.antigravity is required" in str(exc_info.value)


def test_path2_create_sandbox_policies_succeeds_when_antigravity_available(tmp_path):
    """Verify create_sandbox_policies constructs policies correctly when wire-level objects exist."""
    ws = str(tmp_path)

    class MockDecision:
        APPROVE = "APPROVE"
        DENY = "DENY"

    class MockPolicy:
        def __init__(self, tool, decision, when=None, name=""):
            self.tool = tool
            self.decision = decision
            self.when = when
            self.name = name

    with mock.patch("src.policies.sandbox.Policy", MockPolicy), mock.patch("src.policies.sandbox.Decision", MockDecision):
        policies = create_sandbox_policies(workspace_path=ws)
        assert len(policies) > 0
        policy_names = [p.name for p in policies]
        assert "fail_closed_filesystem_boundary" in policy_names
        assert "fail_closed_command_boundary" in policy_names
        assert "allow_create_file" in policy_names
