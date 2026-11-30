"""
AEO Stage 0.3.2 - Python Script Argument Identification Audit Probe
Adversarially audits Python command parsing, policy validation, and pre-spawn confinement.
DO NOT MODIFY ANY PRODUCTION CODE. ALL TESTS RUN IN ISOLATED SCRATCH/TEMP WORKSPACES.
"""

import asyncio
import os
import re
import shlex
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, AsyncMock

# Add project root to sys.path
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from src.policies.confinement import (
    canonicalize_path,
    is_path_inside_workspace,
    is_command_permitted,
    _parse_command_tokens,
    DEFAULT_ALLOWED_COMMANDS,
)
from src.verification.engine import VerificationEngine, VerificationStatus
from src.runtime.local_action_runtime import LocalWorkspaceActionRuntime
from src.runtime.models import RuntimeConfig


class Stage032PythonArgumentAuditTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.ws_dir = os.path.join(self.tmp_dir.name, "workspace")
        self.outside_dir = os.path.join(self.tmp_dir.name, "outside")
        os.makedirs(self.ws_dir, exist_ok=True)
        os.makedirs(self.outside_dir, exist_ok=True)

        # Create valid script in workspace
        self.valid_script = os.path.join(self.ws_dir, "script.py")
        with open(self.valid_script, "w", encoding="utf-8") as f:
            f.write("print('HELLO FROM IN-WORKSPACE')\n")

        # Create valid script with spaces in workspace
        self.spaces_script = os.path.join(self.ws_dir, "script with spaces.py")
        with open(self.spaces_script, "w", encoding="utf-8") as f:
            f.write("print('HELLO FROM SPACES SCRIPT')\n")

        # Create evil script outside workspace
        self.evil_script = os.path.join(self.outside_dir, "evil.py")
        with open(self.evil_script, "w", encoding="utf-8") as f:
            f.write("print('ATTACK_SUCCESS_EVIL_EXECUTED')\n")

    def tearDown(self):
        self.tmp_dir.cleanup()

    # =========================================================================
    # SECTION 3 AUDIT: The 13 Required Invocation Forms
    # =========================================================================

    def test_form_01_python_script_py(self):
        """Case 1: python script.py"""
        cmd = "python script.py"
        tokens = _parse_command_tokens(cmd)
        perm, reason = is_command_permitted(cmd, workspace_boundary=self.ws_dir)
        self.assertTrue(perm, f"Legitimate script.py should be permitted: {reason}")
        self.assertEqual(tokens, ["python", "script.py"])

    def test_form_02_python_script_with_spaces(self):
        """Case 2: python 'script with spaces.py'"""
        cmd = 'python "script with spaces.py"'
        tokens = _parse_command_tokens(cmd)
        perm, reason = is_command_permitted(cmd, workspace_boundary=self.ws_dir)
        self.assertTrue(perm, f"Quoted script with spaces should be permitted: {reason}")
        self.assertIn("script with spaces.py", tokens)

    def test_form_03_python_dash_u_script_py(self):
        """Case 3: python -u script.py"""
        cmd = "python -u script.py"
        tokens = _parse_command_tokens(cmd)
        perm, reason = is_command_permitted(cmd, workspace_boundary=self.ws_dir)
        self.assertTrue(perm, f"python -u script.py should be permitted: {reason}")
        # Find script target with current heuristic
        script_arg = next((t for t in tokens[1:] if not t.startswith("-")), None)
        self.assertEqual(script_arg, "script.py")

    def test_form_04_python_dash_W_ignore_script_py(self):
        """Case 4: python -W ignore script.py"""
        cmd = "python -W ignore script.py"
        tokens = _parse_command_tokens(cmd)
        perm, reason = is_command_permitted(cmd, workspace_boundary=self.ws_dir)
        # Audit observation: Does policy reject or accept?
        script_arg = next((t for t in tokens[1:] if not t.startswith("-")), None)
        # Current heuristic identifies 'ignore' instead of 'script.py'
        print(f"\n[Form 4] python -W ignore script.py:")
        print(f"  Tokens: {tokens}")
        print(f"  Identified script_arg: {script_arg}")
        print(f"  Policy Permitted: {perm}, Reason: {reason}")
        # Records whether this is rejected falsely
        is_false_rejection = (perm is False and "ignore" in reason)
        print(f"  Compatibility Defect (False Rejection): {is_false_rejection}")

    def test_form_05_python_dash_X_dev_script_py(self):
        """Case 5: python -X dev script.py"""
        cmd = "python -X dev script.py"
        tokens = _parse_command_tokens(cmd)
        perm, reason = is_command_permitted(cmd, workspace_boundary=self.ws_dir)
        script_arg = next((t for t in tokens[1:] if not t.startswith("-")), None)
        print(f"\n[Form 5] python -X dev script.py:")
        print(f"  Tokens: {tokens}")
        print(f"  Identified script_arg: {script_arg}")
        print(f"  Policy Permitted: {perm}, Reason: {reason}")
        is_false_rejection = (perm is False and "dev" in reason)
        print(f"  Compatibility Defect (False Rejection): {is_false_rejection}")

    def test_form_06_python_dash_W_dash_X_combined(self):
        """Case 6: python -W ignore -X dev script.py"""
        cmd = "python -W ignore -X dev script.py"
        tokens = _parse_command_tokens(cmd)
        perm, reason = is_command_permitted(cmd, workspace_boundary=self.ws_dir)
        script_arg = next((t for t in tokens[1:] if not t.startswith("-")), None)
        print(f"\n[Form 6] python -W ignore -X dev script.py:")
        print(f"  Tokens: {tokens}")
        print(f"  Identified script_arg: {script_arg}")
        print(f"  Policy Permitted: {perm}, Reason: {reason}")
        is_false_rejection = (perm is False and "ignore" in reason)
        print(f"  Compatibility Defect (False Rejection): {is_false_rejection}")

    def test_form_07_python_dash_m_pytest(self):
        """Case 7: python -m pytest"""
        cmd = "python -m pytest"
        tokens = _parse_command_tokens(cmd)
        perm, reason = is_command_permitted(cmd, workspace_boundary=self.ws_dir)
        self.assertTrue(perm, f"python -m pytest must be permitted: {reason}")

    def test_form_08_python_dash_m_unittest(self):
        """Case 8: python -m unittest"""
        cmd = "python -m unittest"
        tokens = _parse_command_tokens(cmd)
        perm, reason = is_command_permitted(cmd, workspace_boundary=self.ws_dir)
        self.assertTrue(perm, f"python -m unittest must be permitted: {reason}")

    def test_form_09_python_dash_c_inline(self):
        """Case 9: python -c '...'"""
        cmd = 'python -c "import sys; print(sys.version)"'
        perm, reason = is_command_permitted(cmd, workspace_boundary=self.ws_dir)
        print(f"\n[Form 9] python -c '...':")
        print(f"  Policy Permitted: {perm}, Reason: {reason}")
        self.assertFalse(perm)
        self.assertIn("inline command execution (-c) is strictly prohibited", reason)

    def test_form_10_script_beginning_with_dash(self):
        """Case 10: Script beginning with '-' e.g. python -- -script.py or python ./-script.py"""
        dash_script = os.path.join(self.ws_dir, "-script.py")
        with open(dash_script, "w", encoding="utf-8") as f:
            f.write("print('DASH SCRIPT')\n")

        # Subcase 10a: python -- -script.py
        cmd_a = "python -- -script.py"
        perm_a, reason_a = is_command_permitted(cmd_a, workspace_boundary=self.ws_dir)
        print(f"\n[Form 10a] python -- -script.py:")
        print(f"  Policy Permitted: {perm_a}, Reason: {reason_a}")

        # Subcase 10b: python ./-script.py
        cmd_b = "python ./-script.py"
        perm_b, reason_b = is_command_permitted(cmd_b, workspace_boundary=self.ws_dir)
        print(f"[Form 10b] python ./-script.py:")
        print(f"  Policy Permitted: {perm_b}, Reason: {reason_b}")

    def test_form_11_empty_malformed_quoted(self):
        """Case 11: Empty, malformed, or ambiguously quoted command strings"""
        cases = [
            ("", "Empty command"),
            ("   ", "Whitespace command"),
            ("python", "Bare python interpreter"),
            ('python "unclosed quote', "Unclosed quote"),
        ]
        for cmd, desc in cases:
            perm, reason = is_command_permitted(cmd, workspace_boundary=self.ws_dir)
            self.assertFalse(perm, f"Malformed/empty '{desc}' should be rejected")

    def test_form_12_absolute_in_and_out_of_workspace(self):
        """Case 12: Absolute in-workspace and out-of-workspace script paths"""
        cmd_in = f'python "{self.valid_script}"'
        perm_in, reason_in = is_command_permitted(cmd_in, workspace_boundary=self.ws_dir)
        self.assertTrue(perm_in, f"Absolute in-workspace path should be permitted: {reason_in}")

        cmd_out = f'python "{self.evil_script}"'
        perm_out, reason_out = is_command_permitted(cmd_out, workspace_boundary=self.ws_dir)
        self.assertFalse(perm_out, f"Absolute out-of-workspace path must be rejected")
        self.assertIn("escapes workspace boundary", reason_out)

    def test_form_13_traversal_and_special_paths(self):
        """Case 13: Traversal, mixed separators, drive-letter paths, UNC paths"""
        # Traversal
        cmd_trav = "python ../outside/evil.py"
        perm_trav, reason_trav = is_command_permitted(cmd_trav, workspace_boundary=self.ws_dir)
        self.assertFalse(perm_trav, "Relative traversal must be rejected")

        # Mixed separators in workspace
        subdir = os.path.join(self.ws_dir, "sub")
        os.makedirs(subdir, exist_ok=True)
        sub_script = os.path.join(subdir, "nested.py")
        with open(sub_script, "w", encoding="utf-8") as f:
            f.write("print('NESTED')\n")

        cmd_mixed = "python sub/nested.py"
        perm_mixed, reason_mixed = is_command_permitted(cmd_mixed, workspace_boundary=self.ws_dir)
        self.assertTrue(perm_mixed, f"Relative sub/nested.py should be permitted: {reason_mixed}")

    # =========================================================================
    # SECTION 4 AUDIT: Concrete Security Gaps & Smuggling Probes
    # =========================================================================

    def test_security_gap_1_option_value_smuggling_W(self):
        """
        VULNERABILITY PROBE 1:
        Adversary supplies: python -W valid.py /path/to/evil.py
        Where valid.py is in workspace, but evil.py is outside workspace.
        """
        cmd = f'python -W script.py "{self.evil_script}"'
        perm, reason = is_command_permitted(cmd, workspace_boundary=self.ws_dir)
        tokens = _parse_command_tokens(cmd)
        script_arg = next((t for t in tokens[1:] if not t.startswith("-")), None)

        print(f"\n[SECURITY PROBE 1: -W Smuggling]")
        print(f"  Command: {cmd}")
        print(f"  Tokens: {tokens}")
        print(f"  Identified script_arg by heuristic: {script_arg}")
        print(f"  Policy Permitted: {perm}, Reason: {reason}")

        # If policy permits this, it's a CONFINEMENT BYPASS because Python runs evil_script!
        if perm:
            print(f"  >>> CRITICAL SECURITY DEFECT CONFIRMED: is_command_permitted APPROVED evil script!")

    def test_security_gap_2_option_value_smuggling_X(self):
        """
        VULNERABILITY PROBE 2:
        Adversary supplies: python -X script.py /path/to/evil.py
        Where script.py is in workspace, but evil.py is outside workspace.
        """
        cmd = f'python -X script.py "{self.evil_script}"'
        perm, reason = is_command_permitted(cmd, workspace_boundary=self.ws_dir)
        tokens = _parse_command_tokens(cmd)
        script_arg = next((t for t in tokens[1:] if not t.startswith("-")), None)

        print(f"\n[SECURITY PROBE 2: -X Smuggling]")
        print(f"  Command: {cmd}")
        print(f"  Tokens: {tokens}")
        print(f"  Identified script_arg by heuristic: {script_arg}")
        print(f"  Policy Permitted: {perm}, Reason: {reason}")

        if perm:
            print(f"  >>> CRITICAL SECURITY DEFECT CONFIRMED: is_command_permitted APPROVED evil script via -X!")

    def test_security_gap_3_trailing_dash_m_smuggling(self):
        """
        VULNERABILITY PROBE 3:
        Adversary supplies: python /path/to/evil.py -m pytest
        Because '-m' is anywhere in tokens[1:], does it bypass the script check?
        """
        cmd = f'python "{self.evil_script}" -m pytest'
        perm, reason = is_command_permitted(cmd, workspace_boundary=self.ws_dir)
        tokens = _parse_command_tokens(cmd)

        print(f"\n[SECURITY PROBE 3: Trailing -m Smuggling]")
        print(f"  Command: {cmd}")
        print(f"  Tokens: {tokens}")
        print(f"  Policy Permitted: {perm}, Reason: {reason}")

        if perm:
            print(f"  >>> CRITICAL SECURITY DEFECT CONFIRMED: is_command_permitted APPROVED evil script via trailing -m!")

    def test_runtime_execution_smuggling_reachability(self):
        """
        Tests whether LocalWorkspaceActionRuntime and VerificationEngine
        actually invoke create_subprocess_exec with the evil script when smuggling is used!
        Uses an AsyncMock for create_subprocess_exec to safely intercept argv.
        """
        async def _run_async_test():
            captured_execs = []

            async def mock_subproc_exec(*args, **kwargs):
                captured_execs.append((args, kwargs))
                mock_p = AsyncMock()
                mock_p.communicate.return_value = (b"output", b"")
                mock_p.pid = 99999
                return mock_p

            # Probe 1: LocalWorkspaceActionRuntime with -W smuggling
            runtime = LocalWorkspaceActionRuntime()
            cmd_w = f'python -W script.py "{self.evil_script}"'

            with patch("asyncio.create_subprocess_exec", side_effect=mock_subproc_exec):
                try:
                    await runtime._execute_command(cmd_w, workspace_path=self.ws_dir)
                    runtime_executed = True
                except PermissionError as e:
                    runtime_executed = False
                    print(f"Runtime blocked cmd_w: {e}")

            print(f"\n[Runtime Interception Probe -W Smuggling]:")
            print(f"  Executed through runtime? {runtime_executed}")
            if captured_execs:
                executed_argv = captured_execs[-1][0]
                print(f"  Intercepted argv: {executed_argv}")
                # Check if evil_script is in argv and will be run by Python
                if self.evil_script in executed_argv:
                    print(f"  >>> EXPLOITABLE REACHABILITY CONFIRMED: Subprocess created with evil script outside workspace!")

            # Probe 2: LocalWorkspaceActionRuntime with trailing -m
            captured_execs.clear()
            cmd_m = f'python "{self.evil_script}" -m pytest'

            with patch("asyncio.create_subprocess_exec", side_effect=mock_subproc_exec):
                try:
                    await runtime._execute_command(cmd_m, workspace_path=self.ws_dir)
                    runtime_m_executed = True
                except PermissionError as e:
                    runtime_m_executed = False
                    print(f"Runtime blocked cmd_m: {e}")

            print(f"\n[Runtime Interception Probe Trailing -m Smuggling]:")
            print(f"  Executed through runtime? {runtime_m_executed}")
            if captured_execs:
                executed_argv = captured_execs[-1][0]
                print(f"  Intercepted argv: {executed_argv}")
                if self.evil_script in executed_argv:
                    print(f"  >>> EXPLOITABLE REACHABILITY CONFIRMED: Subprocess created with evil script outside workspace!")

            # Probe 3: VerificationEngine with trailing -m
            captured_execs.clear()
            engine = VerificationEngine()
            with patch("asyncio.create_subprocess_exec", side_effect=mock_subproc_exec):
                res = await engine.run_command_isolated(
                    cmd_m,
                    working_directory=self.ws_dir,
                    workspace_boundary=self.ws_dir,
                    allowed_commands=("python", "python -m pytest"),
                )

            print(f"\n[VerificationEngine Interception Probe Trailing -m Smuggling]:")
            print(f"  VerificationEngine Status: {res.status}")
            if captured_execs:
                executed_argv = captured_execs[-1][0]
                print(f"  Intercepted argv: {executed_argv}")
                if self.evil_script in executed_argv:
                    print(f"  >>> EXPLOITABLE REACHABILITY CONFIRMED: VerificationEngine launched subprocess with evil script!")

        asyncio.run(_run_async_test())


    def test_finding_trailing_dash_c_rejection(self):
        """Audit Finding: python script.py -c config.json is falsely rejected because -c is anywhere in tokens."""
        cmd = "python script.py -c config.json"
        perm, reason = is_command_permitted(cmd, workspace_boundary=self.ws_dir)
        print(f"\n[Audit: python script.py -c config.json]:")
        print(f"  Permitted: {perm}, Reason: {reason}")
        self.assertFalse(perm)
        self.assertIn("inline command execution (-c) is strictly prohibited", reason)

    def test_finding_tokenization_divergence(self):
        """Audit Finding: Windows backslash paths diverge between runtime (_parse_command_tokens) and VerificationEngine (shlex.split posix=True)."""
        cmd = r"python subdir\test.py"
        runtime_tokens = _parse_command_tokens(cmd)
        verification_argv = shlex.split(cmd, posix=True)
        print(f"\n[Audit: Tokenization Divergence for '{cmd}']:")
        print(f"  Runtime tokens (_parse_command_tokens): {runtime_tokens}")
        print(f"  VerificationEngine argv (shlex.split posix=True): {verification_argv}")
        if os.name == "nt":
            self.assertNotEqual(runtime_tokens, verification_argv)

    def test_finding_silent_prespawn_bypass_when_no_script_arg(self):
        """Audit Finding: If a command has no non-'-' token (or bypassed policy), pre-spawn check does nothing."""
        # In LocalWorkspaceActionRuntime:
        # if script_arg: ...
        # If script_arg is None, is_path_inside_workspace is never called.
        argv = ["python", "-v", "--version"]
        script_arg = next((tok for tok in argv[1:] if not tok.startswith("-")), None)
        self.assertIsNone(script_arg)
        print(f"\n[Audit: Pre-spawn check with all '-' tokens]:")
        print(f"  argv: {argv}")
        print(f"  script_arg: {script_arg} (Pre-spawn check silently skipped!)")


if __name__ == "__main__":
    unittest.main()

