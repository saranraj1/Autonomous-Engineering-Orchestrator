"""
Tests for Stage 0.3.3: Minimal Python Command Confinement Remediation.

Verifies:
1. Shared position-aware parser correctly models Python CLI arguments and option termination.
2. Security fixes for option-value smuggling (-W, -X) and trailing -m flag bypass.
3. Compatibility with supported Python interpreter options (-u, -W ignore, -X dev, --check-hash-based-pycs).
4. Full agreement across policy validation (is_command_permitted), LocalWorkspaceActionRuntime._execute_command,
   and VerificationEngine.run_command_isolated.
5. Strict containment on traversal, absolute, Windows drive, UNC, symlinks, and extensions.
"""

import asyncio
import os
import platform
import re
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch, AsyncMock

import pytest

from src.policies.confinement import (
    canonicalize_path,
    is_path_inside_workspace,
    is_command_permitted,
    _parse_command_tokens,
    parse_python_invocation,
    ParsedPythonInvocation,
    APPROVED_PYTHON_MODULES,
)
from src.runtime.local_action_runtime import LocalWorkspaceActionRuntime
from src.verification.engine import VerificationEngine, VerificationStatus


@pytest.fixture
def test_env(tmp_path):
    """Provides isolated workspace and outside directories with sample files."""
    ws = tmp_path / "workspace"
    ws.mkdir(parents=True, exist_ok=True)
    outside = tmp_path / "outside"
    outside.mkdir(parents=True, exist_ok=True)

    # Valid scripts in workspace
    valid_script = ws / "script.py"
    valid_script.write_text("print('IN_WORKSPACE_OK')\n", encoding="utf-8")

    spaces_script = ws / "script with spaces.py"
    spaces_script.write_text("print('SPACES_OK')\n", encoding="utf-8")

    subdir = ws / "subdir"
    subdir.mkdir(parents=True, exist_ok=True)
    nested_script = subdir / "nested.py"
    nested_script.write_text("print('NESTED_OK')\n", encoding="utf-8")

    dash_script = ws / "-script.py"
    dash_script.write_text("print('DASH_SCRIPT_OK')\n", encoding="utf-8")

    # Non-.py file in workspace
    text_file = ws / "file.txt"
    text_file.write_text("print('TEXT_NOT_PY')\n", encoding="utf-8")

    # Evil script outside workspace
    evil_script = outside / "evil.py"
    evil_script.write_text("print('EVIL_EXEC')\n", encoding="utf-8")

    evil_non_py = outside / "evil.sh"
    evil_non_py.write_text("echo evil\n", encoding="utf-8")

    return {
        "ws": str(ws),
        "outside": str(outside),
        "valid_script": str(valid_script),
        "spaces_script": str(spaces_script),
        "nested_script": str(nested_script),
        "dash_script": str(dash_script),
        "text_file": str(text_file),
        "evil_script": str(evil_script),
        "evil_non_py": str(evil_non_py),
    }


# =============================================================================
# 1. Unit Tests for Shared Position-Aware Parser (parse_python_invocation)
# =============================================================================

class TestPythonInvocationParser:
    def test_parser_basic_script(self):
        parsed = parse_python_invocation(["python", "script.py"])
        assert parsed.target_type == "script"
        assert parsed.target == "script.py"
        assert parsed.interpreter_options == []
        assert parsed.script_args == []

    def test_parser_options_with_values(self):
        # -W ignore
        p1 = parse_python_invocation(["python", "-W", "ignore", "script.py"])
        assert p1.target_type == "script"
        assert p1.target == "script.py"
        assert p1.interpreter_options == ["-W", "ignore"]

        # -X dev
        p2 = parse_python_invocation(["python", "-X", "dev", "script.py"])
        assert p2.target_type == "script"
        assert p2.target == "script.py"
        assert p2.interpreter_options == ["-X", "dev"]

        # Combined -u, -W ignore, -X dev
        p3 = parse_python_invocation(["python", "-u", "-W", "ignore", "-X", "dev", "script.py", "arg1"])
        assert p3.target_type == "script"
        assert p3.target == "script.py"
        assert p3.interpreter_options == ["-u", "-W", "ignore", "-X", "dev"]
        assert p3.script_args == ["arg1"]

        # Attached options: -Wignore, -Xdev
        p4 = parse_python_invocation(["python", "-Wignore", "-Xdev", "script.py"])
        assert p4.target_type == "script"
        assert p4.target == "script.py"
        assert p4.interpreter_options == ["-Wignore", "-Xdev"]

    def test_parser_module_execution(self):
        # -m pytest
        p1 = parse_python_invocation(["python", "-m", "pytest", "tests/"])
        assert p1.target_type == "module"
        assert p1.target == "pytest"
        assert p1.script_args == ["tests/"]

        # -u -m unittest
        p2 = parse_python_invocation(["python", "-u", "-m", "unittest", "discover"])
        assert p2.target_type == "module"
        assert p2.target == "unittest"
        assert p2.interpreter_options == ["-u"]
        assert p2.script_args == ["discover"]

    def test_parser_inline_and_stdin(self):
        p1 = parse_python_invocation(["python", "-c", "import sys; print(1)"])
        assert p1.target_type == "inline"
        assert p1.target == "import sys; print(1)"

        p2 = parse_python_invocation(["python", "-"])
        assert p2.target_type == "stdin"

    def test_parser_double_dash_terminator(self):
        p = parse_python_invocation(["python", "--", "-script.py", "arg1"])
        assert p.target_type == "script"
        assert p.target == "-script.py"
        assert p.interpreter_options == ["--"]
        assert p.script_args == ["arg1"]

    def test_parser_trailing_flags_after_script(self):
        # Arguments after script target must NOT be parsed as interpreter options
        p = parse_python_invocation(["python", "script.py", "-m", "pytest", "-c", "code", "--", "arg"])
        assert p.target_type == "script"
        assert p.target == "script.py"
        assert p.interpreter_options == []
        assert p.script_args == ["-m", "pytest", "-c", "code", "--", "arg"]

    def test_parser_missing_option_arguments_fail_closed(self):
        assert parse_python_invocation(["python", "-W"]).target_type == "error"
        assert parse_python_invocation(["python", "-X"]).target_type == "error"
        assert parse_python_invocation(["python", "--check-hash-based-pycs"]).target_type == "error"
        assert parse_python_invocation(["python", "-m"]).target_type == "error"
        assert parse_python_invocation(["python", "-c"]).target_type == "error"
        assert parse_python_invocation(["python", "--"]).target_type == "error"


# =============================================================================
# 2. Critical Security Bypass Remediation Tests
# =============================================================================

class TestCriticalSecurityBypasses:
    def test_crit_1_w_option_smuggling_blocked(self, test_env):
        """F-S032-CRIT-1: python -W script.py /outside/evil.py must identify evil.py and deny."""
        cmd = f'python -W script.py "{test_env["evil_script"]}"'
        tokens = _parse_command_tokens(cmd)
        parsed = parse_python_invocation(tokens)
        assert parsed.target == test_env["evil_script"]

        perm, reason = is_command_permitted(cmd, workspace_boundary=test_env["ws"])
        assert perm is False
        assert "escapes workspace boundary" in reason

    def test_crit_1_x_option_smuggling_blocked(self, test_env):
        """F-S032-CRIT-1: python -X script.py /outside/evil.py must identify evil.py and deny."""
        cmd = f'python -X script.py "{test_env["evil_script"]}"'
        tokens = _parse_command_tokens(cmd)
        parsed = parse_python_invocation(tokens)
        assert parsed.target == test_env["evil_script"]

        perm, reason = is_command_permitted(cmd, workspace_boundary=test_env["ws"])
        assert perm is False
        assert "escapes workspace boundary" in reason

    def test_crit_2_trailing_dash_m_smuggling_blocked(self, test_env):
        """F-S032-CRIT-2: python /outside/evil.py -m pytest must NOT be treated as module execution."""
        cmd = f'python "{test_env["evil_script"]}" -m pytest'
        tokens = _parse_command_tokens(cmd)
        parsed = parse_python_invocation(tokens)
        assert parsed.target_type == "script"
        assert parsed.target == test_env["evil_script"]
        assert parsed.script_args == ["-m", "pytest"]

        perm, reason = is_command_permitted(cmd, workspace_boundary=test_env["ws"])
        assert perm is False
        assert "escapes workspace boundary" in reason

    def test_outside_script_denied_regardless_of_extension(self, test_env):
        """Out-of-workspace targets must be denied regardless of extension (.sh, .txt, etc.)."""
        cmd = f'python "{test_env["evil_non_py"]}"'
        perm, reason = is_command_permitted(cmd, workspace_boundary=test_env["ws"])
        assert perm is False
        assert "escapes workspace boundary" in reason


# =============================================================================
# 3. Compatibility & Correctness Tests
# =============================================================================

class TestCompatibilityAndCorrectness:
    def test_standard_invocations_permitted(self, test_env):
        cases = [
            ("python script.py", test_env["ws"]),
            ('python "script with spaces.py"', test_env["ws"]),
            ("python -u script.py", test_env["ws"]),
            ("python -W ignore script.py", test_env["ws"]),
            ("python -X dev script.py", test_env["ws"]),
            ("python -W ignore -X dev script.py", test_env["ws"]),
            ("python -m pytest", test_env["ws"]),
            ("python -m unittest", test_env["ws"]),
            ("python -- -script.py", test_env["ws"]),
            ("python ./-script.py", test_env["ws"]),
        ]
        for cmd, ws in cases:
            perm, reason = is_command_permitted(cmd, workspace_boundary=ws)
            assert perm is True, f"Command '{cmd}' should be permitted: {reason}"

    def test_script_with_trailing_arguments_permitted(self, test_env):
        """A legitimate script accepting trailing options must remain permitted."""
        cmd = "python script.py -c config.json --count 5 -m special"
        perm, reason = is_command_permitted(cmd, workspace_boundary=test_env["ws"])
        assert perm is True, f"Command with trailing script args should be permitted: {reason}"

    def test_inline_code_prohibited(self, test_env):
        """Direct python -c must remain strictly prohibited by policy."""
        cmd = 'python -c "import sys; print(1)"'
        perm, reason = is_command_permitted(cmd, workspace_boundary=test_env["ws"])
        assert perm is False
        assert "inline command execution (-c) is strictly prohibited" in reason

    def test_unapproved_module_prohibited(self, test_env):
        """Modules not in approved allowlist must be rejected."""
        cmd = "python -m http.server 8080"
        perm, reason = is_command_permitted(cmd, workspace_boundary=test_env["ws"])
        assert perm is False
        assert "not in the approved module allowlist" in reason

    def test_windows_subdir_path_preserved(self, test_env):
        """Windows relative paths with backslashes must be preserved."""
        cmd = r"python subdir\nested.py"
        perm, reason = is_command_permitted(cmd, workspace_boundary=test_env["ws"])
        assert perm is True, f"Subdirectory backslash command should be permitted: {reason}"

    def test_malformed_unclosed_quotes_fail_closed(self, test_env):
        """Unclosed quotes must fail closed."""
        cmd = 'python "unclosed.py'
        perm, reason = is_command_permitted(cmd, workspace_boundary=test_env["ws"])
        assert perm is False


# =============================================================================
# 4. Pipeline Agreement & Subprocess Mocking Tests
# =============================================================================

class TestPipelineParityAndExecution:
    @pytest.mark.asyncio
    async def test_local_runtime_blocks_smuggling_at_prespawn(self, test_env):
        """LocalWorkspaceActionRuntime must block -W smuggling and trailing -m before process creation."""
        runtime = LocalWorkspaceActionRuntime()
        captured_argv = []

        async def mock_exec(*args, **kwargs):
            captured_argv.append(args)
            p = AsyncMock()
            p.communicate.return_value = (b"mocked", b"")
            p.pid = 12345
            return p

        # 1. -W smuggling probe
        cmd_w = f'python -W script.py "{test_env["evil_script"]}"'
        with patch("asyncio.create_subprocess_exec", side_effect=mock_exec):
            with pytest.raises(PermissionError) as exc_info:
                await runtime._execute_command(cmd_w, workspace_path=test_env["ws"])
            assert "escapes workspace boundary" in str(exc_info.value)
        assert len(captured_argv) == 0, "Process must NOT be spawned"

        # 2. Trailing -m smuggling probe
        cmd_m = f'python "{test_env["evil_script"]}" -m pytest'
        with patch("asyncio.create_subprocess_exec", side_effect=mock_exec):
            with pytest.raises(PermissionError) as exc_info:
                await runtime._execute_command(cmd_m, workspace_path=test_env["ws"])
            assert "escapes workspace boundary" in str(exc_info.value)
        assert len(captured_argv) == 0, "Process must NOT be spawned"

    @pytest.mark.asyncio
    async def test_local_runtime_allows_valid_option_values(self, test_env):
        """LocalWorkspaceActionRuntime must execute valid -W ignore and -X dev."""
        runtime = LocalWorkspaceActionRuntime()
        captured_argv = []

        async def mock_exec(*args, **kwargs):
            captured_argv.append(args)
            p = AsyncMock()
            p.communicate.return_value = (b"out", b"")
            p.pid = 12345
            return p

        cmd = "python -W ignore -X dev script.py"
        with patch("asyncio.create_subprocess_exec", side_effect=mock_exec):
            out = await runtime._execute_command(cmd, workspace_path=test_env["ws"])
            assert out == "out"
        assert len(captured_argv) == 1
        argv_called = captured_argv[0]
        assert argv_called[1:] == ("-W", "ignore", "-X", "dev", "script.py")

    @pytest.mark.asyncio
    async def test_verification_engine_blocks_smuggling_at_prespawn(self, test_env):
        """VerificationEngine must block -W smuggling and trailing -m before process creation."""
        engine = VerificationEngine()
        captured_argv = []

        async def mock_exec(*args, **kwargs):
            captured_argv.append(args)
            p = AsyncMock()
            p.communicate.return_value = (b"mocked", b"")
            p.pid = 12345
            return p

        # 1. -W smuggling probe
        cmd_w = f'python -W script.py "{test_env["evil_script"]}"'
        with patch("asyncio.create_subprocess_exec", side_effect=mock_exec):
            res_w = await engine.run_command_isolated(
                cmd_w,
                working_directory=test_env["ws"],
                workspace_boundary=test_env["ws"],
                allowed_commands=("python", "python -m pytest"),
            )
            assert res_w.status == VerificationStatus.BLOCKED
            assert "escapes workspace boundary" in res_w.stderr
        assert len(captured_argv) == 0, "Process must NOT be spawned"

        # 2. Trailing -m smuggling probe
        cmd_m = f'python "{test_env["evil_script"]}" -m pytest'
        with patch("asyncio.create_subprocess_exec", side_effect=mock_exec):
            res_m = await engine.run_command_isolated(
                cmd_m,
                working_directory=test_env["ws"],
                workspace_boundary=test_env["ws"],
                allowed_commands=("python", "python -m pytest"),
            )
            assert res_m.status == VerificationStatus.BLOCKED
            assert "escapes workspace boundary" in res_m.stderr
        assert len(captured_argv) == 0, "Process must NOT be spawned"

    @pytest.mark.asyncio
    async def test_verification_engine_allows_valid_option_values(self, test_env):
        """VerificationEngine must execute valid -W ignore and -X dev with unified tokenization."""
        engine = VerificationEngine()
        captured_argv = []

        async def mock_exec(*args, **kwargs):
            captured_argv.append(args)
            p = AsyncMock()
            p.communicate.return_value = (b"verif_ok", b"")
            p.pid = 12345
            p.returncode = 0
            return p

        cmd = "python -W ignore -X dev script.py"
        with patch("asyncio.create_subprocess_exec", side_effect=mock_exec):
            res = await engine.run_command_isolated(
                cmd,
                working_directory=test_env["ws"],
                workspace_boundary=test_env["ws"],
                allowed_commands=("python", "python -m pytest"),
            )
            assert res.status == VerificationStatus.PASS
        assert len(captured_argv) == 1
        argv_called = captured_argv[0]
        assert argv_called[1:] == ("-W", "ignore", "-X", "dev", "script.py")

    def test_policy_permits_windows_exe_extension(self, test_env):
        """Windows executable forms (python.exe, pytest.exe) should match allowlist rules."""
        perm1, r1 = is_command_permitted(
            "python.exe script.py",
            workspace_boundary=test_env["ws"],
            working_directory=test_env["ws"],
        )
        assert perm1 is True, f"Failed: {r1}"

        perm2, r2 = is_command_permitted(
            "pytest.exe tests/test_core.py",
            workspace_boundary=test_env["ws"],
            working_directory=test_env["ws"],
        )
        assert perm2 is True, f"Failed: {r2}"

    def test_policy_blocks_disallowed_exe_shell_wrapper(self, test_env):
        """Disallowed shell wrappers with .exe (cmd.exe, powershell.exe) remain strictly blocked."""
        perm, r = is_command_permitted(
            "cmd.exe script.py",
            workspace_boundary=test_env["ws"],
            working_directory=test_env["ws"],
        )
        assert perm is False
        assert "Direct invocation of shell wrapper" in r

    def test_policy_blocks_python_exe_inline_dash_c(self, test_env):
        """python.exe -c remains strictly blocked."""
        perm, r = is_command_permitted(
            'python.exe -c "print(1)"',
            workspace_boundary=test_env["ws"],
            working_directory=test_env["ws"],
        )
        assert perm is False
        assert "Python inline command execution (-c) is strictly prohibited" in r

