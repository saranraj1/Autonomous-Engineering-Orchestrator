"""Regression tests for Phase 8 verification command allowlist & interpreter resolution.

Invariant:
Task specifications use an allowlisted command representation (e.g. 'python -m pytest ...');
the VerificationEngine securely performs internal resolution of 'python' -> sys.executable.
Direct usage of raw absolute interpreter paths in command strings remains blocked by allowlist policy.
"""

import asyncio
import os
import sys
import tempfile
import pytest

from src.policies.confinement import is_command_permitted
from src.verification import (
    VerificationEngine,
    VerificationSpec,
    VerificationStatus,
)


@pytest.fixture
def temp_workspace(tmp_path):
    ws = tmp_path / "allowlist_ws"
    ws.mkdir(parents=True, exist_ok=True)
    return str(ws)


@pytest.fixture
def engine(temp_workspace):
    return VerificationEngine(default_workspace_boundary=temp_workspace)


def test_command_allowlist_permits_relative_python_pytest():
    """Verify that 'python -m pytest <file>' is explicitly permitted by allowlist."""
    spec = VerificationSpec()
    allowed = list(spec.allowed_commands)

    # 1. Standard file
    cmd1 = "python -m pytest test_file.py"
    permitted1, reason1 = is_command_permitted(cmd1, allowed)
    assert permitted1 is True, f"Blocked: {reason1}"
    assert "python" in reason1

    # 2. Nested path to test file
    cmd2 = "python -m pytest path/to/test_file.py"
    permitted2, reason2 = is_command_permitted(cmd2, allowed)
    assert permitted2 is True, f"Blocked: {reason2}"
    assert "python" in reason2

    # 3. Direct bare python script invocation
    cmd3 = "python script.py"
    permitted3, reason3 = is_command_permitted(cmd3, allowed)
    assert permitted3 is True, f"Blocked: {reason3}"


def test_command_allowlist_blocks_absolute_interpreter_path():
    """Verify that raw absolute interpreter paths remain blocked by the security allowlist policy."""
    spec = VerificationSpec()
    allowed = list(spec.allowed_commands)

    abs_cmd = f"{sys.executable} -m pytest test_file.py"
    permitted, reason = is_command_permitted(abs_cmd, allowed)
    assert permitted is False, "Security allowlist should not allow raw absolute interpreter paths by default"
    assert "not in the explicit allowed whitelist" in reason


@pytest.mark.asyncio
async def test_engine_resolves_python_to_sys_executable_and_executes(engine, temp_workspace):
    """Verify that VerificationEngine internally resolves 'python' to sys.executable and runs."""
    # Write a test file that prints sys.executable
    test_file = os.path.join(temp_workspace, "test_interp.py")
    with open(test_file, "w", encoding="utf-8") as f:
        f.write(
            "import sys\n"
            "def test_interp():\n"
            "    print(f'RESOLVED_INTERP:{sys.executable}')\n"
            "    assert True\n"
        )

    spec = VerificationSpec(
        name="test_interp_resolution",
        commands=("python -m pytest -s test_interp.py",),
        working_directory=temp_workspace,
        timeout_seconds=30.0,
    )

    result = await engine.execute_verification(task_id="task-interp-01", spec=spec)
    assert result.passed is True
    assert result.status == VerificationStatus.PASS
    cmd_res = result.command_results[0]
    assert cmd_res.status == VerificationStatus.PASS
    assert cmd_res.exit_code == 0
    # Confirm it actually executed the current Python interpreter
    assert "RESOLVED_INTERP:" in cmd_res.stdout
    assert sys.executable.lower() in cmd_res.stdout.lower()


@pytest.mark.asyncio
async def test_engine_nested_test_path_execution(engine, temp_workspace):
    """Verify 'python -m pytest nested/dir/test_nested.py' executes without blockage."""
    nested_dir = os.path.join(temp_workspace, "nested", "dir")
    os.makedirs(nested_dir, exist_ok=True)
    test_file = os.path.join(nested_dir, "test_nested.py")
    with open(test_file, "w", encoding="utf-8") as f:
        f.write(
            "def test_nested():\n"
            "    assert 1 + 1 == 2\n"
        )

    spec = VerificationSpec(
        name="test_nested_execution",
        commands=("python -m pytest nested/dir/test_nested.py",),
        working_directory=temp_workspace,
        timeout_seconds=30.0,
    )

    result = await engine.execute_verification(task_id="task-nested-01", spec=spec)
    assert result.passed is True
    assert result.status == VerificationStatus.PASS
    assert result.command_results[0].status == VerificationStatus.PASS
    assert result.command_results[0].exit_code == 0


@pytest.mark.asyncio
async def test_engine_returns_fail_not_blocked_on_failing_test(engine, temp_workspace):
    """Verify that a failing test returns status=FAIL with exit_code=1, NOT BLOCKED."""
    test_file = os.path.join(temp_workspace, "test_failure.py")
    with open(test_file, "w", encoding="utf-8") as f:
        f.write(
            "def test_fail():\n"
            "    assert False, 'intentional failure'\n"
        )

    spec = VerificationSpec(
        name="test_fail_suite",
        commands=("python -m pytest test_failure.py",),
        working_directory=temp_workspace,
        timeout_seconds=30.0,
    )

    result = await engine.execute_verification(task_id="task-fail-01", spec=spec)
    assert result.passed is False
    assert result.status == VerificationStatus.FAIL
    assert result.status != VerificationStatus.BLOCKED
    cmd_res = result.command_results[0]
    assert cmd_res.status == VerificationStatus.FAIL
    assert cmd_res.status != VerificationStatus.BLOCKED
    assert cmd_res.exit_code == 1
    assert "intentional failure" in cmd_res.stdout or "intentional failure" in cmd_res.stderr


@pytest.mark.asyncio
async def test_engine_blocks_raw_sys_executable_spec(engine, temp_workspace):
    """Verify that if an author attempts to specify raw sys.executable, engine blocks it before exec."""
    spec = VerificationSpec(
        name="test_abs_blocked",
        commands=(f"{sys.executable} -m pytest test_file.py",),
        working_directory=temp_workspace,
        timeout_seconds=30.0,
    )

    result = await engine.execute_verification(task_id="task-blocked-01", spec=spec)
    assert result.passed is False
    assert result.status == VerificationStatus.BLOCKED
    cmd_res = result.command_results[0]
    assert cmd_res.status == VerificationStatus.BLOCKED
    assert "not in the explicit allowed whitelist" in cmd_res.error_message
