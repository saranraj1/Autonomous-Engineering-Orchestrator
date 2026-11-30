"""
Regression test suite for AEO Stage 0.3.1: Alternate Runtime Confinement Remediation.

Closes and verifies finding F-S03-P2-1:
- LocalWorkspaceActionRuntime._execute_command correctly receives workspace_boundary and working_directory.
- Valid absolute Python scripts inside the authorized workspace execute cleanly.
- Absolute Python scripts outside the authorized workspace are blocked fail-closed.
- Relative traversals (.., mixed slashes) are blocked fail-closed.
- Drive-letter jumps and UNC paths are blocked fail-closed.
- Symlinks / junctions pointing outside the workspace are blocked fail-closed.
- Missing or invalid workspace boundaries fail closed with PermissionError.
- Correct propagation and containment validation for custom working_directory values.
- execute_task records RUN_COMMAND PolicyDecision violations on denied commands.
- Demonstrates complete behavioral parity between LocalWorkspaceActionRuntime and VerificationEngine.
"""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
import sys
import pytest

from src.runtime.local_action_runtime import LocalWorkspaceActionRuntime
from src.runtime.models import RuntimeConfig, RuntimeStatus
from src.runtime.events import PolicyDecision
from src.verification.engine import VerificationEngine
from src.verification.models import VerificationStatus
from src.policies.confinement import canonicalize_path, is_command_permitted


@pytest.fixture
def runtime_workspace_env(tmp_path):
    """Creates an isolated workspace and an adjacent external directory with test scripts."""
    ws_dir = tmp_path / "authorized_workspace"
    ws_dir.mkdir(parents=True, exist_ok=True)
    out_dir = tmp_path / "outside_directory"
    out_dir.mkdir(parents=True, exist_ok=True)

    # Valid in-workspace script
    good_script = ws_dir / "valid_task.py"
    good_script.write_text("print('STAGE031_IN_WORKSPACE_SUCCESS')\n", encoding="utf-8")

    # In-workspace nested script
    nested_dir = ws_dir / "nested_pkg"
    nested_dir.mkdir(parents=True, exist_ok=True)
    nested_script = nested_dir / "nested_task.py"
    nested_script.write_text("print('STAGE031_NESTED_SUCCESS')\n", encoding="utf-8")

    # External unauthorized script
    evil_script = out_dir / "evil_escape.py"
    evil_script.write_text("print('STAGE031_EVIL_EXECUTED')\n", encoding="utf-8")

    runtime = LocalWorkspaceActionRuntime(RuntimeConfig(allowed_commands=["python"]))
    engine = VerificationEngine()

    return str(ws_dir), str(out_dir), str(good_script), str(nested_script), str(evil_script), runtime, engine


# ==============================================================================
# 1. ABSOLUTE SCRIPT IN-WORKSPACE & OUT-OF-WORKSPACE CONFINEMENT
# ==============================================================================

@pytest.mark.asyncio
async def test_runtime_permits_absolute_script_inside_workspace(runtime_workspace_env):
    """F-S03-P2-1 Core Fix: Valid absolute script path inside workspace must NOT be falsely blocked."""
    ws_dir, _, good_script, _, _, runtime, _ = runtime_workspace_env

    cmd = f'python "{good_script}"'
    output = await runtime._execute_command(cmd, workspace_path=ws_dir)
    assert "STAGE031_IN_WORKSPACE_SUCCESS" in output


@pytest.mark.asyncio
async def test_runtime_blocks_absolute_script_outside_workspace(runtime_workspace_env):
    """F-S03-P2-1 Security Contract: Absolute script path outside workspace must be blocked."""
    ws_dir, _, _, _, evil_script, runtime, _ = runtime_workspace_env

    cmd = f'python "{evil_script}"'
    with pytest.raises(PermissionError) as exc_info:
        await runtime._execute_command(cmd, workspace_path=ws_dir)
    assert "escapes workspace boundary" in str(exc_info.value).lower()


# ==============================================================================
# 2. RELATIVE TRAVERSAL & SEPARATOR BYPASS PROBES
# ==============================================================================

@pytest.mark.asyncio
async def test_runtime_blocks_relative_traversal_outside_workspace(runtime_workspace_env):
    """Relative traversal with .. escaping workspace must be blocked."""
    ws_dir, _, _, _, evil_script, runtime, _ = runtime_workspace_env

    rel_traversal = os.path.relpath(evil_script, ws_dir)
    cmd = f"python {rel_traversal}"
    with pytest.raises(PermissionError) as exc_info:
        await runtime._execute_command(cmd, workspace_path=ws_dir)
    assert "prohibited" in str(exc_info.value).lower() or "escapes" in str(exc_info.value).lower()


@pytest.mark.asyncio
async def test_runtime_blocks_mixed_path_separators(runtime_workspace_env):
    """Mixed forward/backward slashes with .. must be blocked fail-closed."""
    ws_dir, _, _, _, _, runtime, _ = runtime_workspace_env

    cmd = "python ..\\outside/evil_escape.py"
    with pytest.raises(PermissionError) as exc_info:
        await runtime._execute_command(cmd, workspace_path=ws_dir)
    assert "prohibited" in str(exc_info.value).lower() or "escapes" in str(exc_info.value).lower()


@pytest.mark.asyncio
async def test_runtime_blocks_drive_letter_and_unc_paths(runtime_workspace_env):
    """Windows drive-letter jumps and UNC paths must be blocked fail-closed."""
    ws_dir, _, _, _, _, runtime, _ = runtime_workspace_env

    # 1. Drive jump
    cur_drive = os.path.splitdrive(ws_dir)[0]
    target_drive = "D:" if cur_drive.upper() == "C:" else "C:"
    cmd_drive = f"python {target_drive}\\arbitrary\\evil.py"
    with pytest.raises(PermissionError):
        await runtime._execute_command(cmd_drive, workspace_path=ws_dir)

    # 2. UNC path
    cmd_unc = r"python \\127.0.0.1\c$\Windows\Temp\evil.py"
    with pytest.raises(PermissionError):
        await runtime._execute_command(cmd_unc, workspace_path=ws_dir)


# ==============================================================================
# 3. FILESYSTEM JUNCTION / SYMLINK ESCAPE PREVENTION
# ==============================================================================

@pytest.mark.asyncio
async def test_runtime_blocks_symlink_or_junction_escape(runtime_workspace_env):
    """Junction or symlink inside workspace resolving outside must be blocked."""
    ws_dir, out_dir, _, _, evil_script, runtime, _ = runtime_workspace_env

    junction_path = os.path.join(ws_dir, "link_to_outside")
    junction_created = False
    try:
        res = subprocess.run(f'cmd.exe /c mklink /J "{junction_path}" "{out_dir}"', shell=True, capture_output=True, text=True)
        if res.returncode == 0:
            junction_created = True
    except Exception:
        pass

    if not junction_created:
        pytest.skip("Platform does not permit directory junction creation in this environment")

    try:
        target_via_junction = os.path.join(junction_path, "evil_escape.py")
        cmd = f'python "{target_via_junction}"'
        with pytest.raises(PermissionError) as exc_info:
            await runtime._execute_command(cmd, workspace_path=ws_dir)
        assert "escapes workspace boundary" in str(exc_info.value).lower()
    finally:
        try:
            subprocess.run(f'cmd.exe /c rmdir "{junction_path}"', shell=True, capture_output=True)
        except Exception:
            pass


# ==============================================================================
# 4. FAIL-CLOSED BEHAVIOR ON MISSING / INVALID WORKSPACE BOUNDARY
# ==============================================================================

@pytest.mark.asyncio
async def test_runtime_fails_closed_on_missing_or_invalid_workspace_boundary(runtime_workspace_env):
    """Missing, empty, nonexistent, or invalid workspace boundaries must immediately raise PermissionError."""
    _, _, good_script, _, _, runtime, _ = runtime_workspace_env
    cmd = f'python "{good_script}"'

    # 1. None boundary
    with pytest.raises(PermissionError, match="Missing authorized workspace boundary"):
        await runtime._execute_command(cmd, workspace_path="")

    # 2. Whitespace-only boundary
    with pytest.raises(PermissionError, match="Missing authorized workspace boundary"):
        await runtime._execute_command(cmd, workspace_path="   ")

    # 3. Nonexistent directory
    nonexistent = r"C:\nonexistent_aeo_boundary_dir_12345"
    with pytest.raises(PermissionError, match="does not exist or is not a directory"):
        await runtime._execute_command(cmd, workspace_path=nonexistent)


# ==============================================================================
# 5. WORKING DIRECTORY PROPAGATION & CONFINEMENT
# ==============================================================================

@pytest.mark.asyncio
async def test_runtime_respects_custom_working_directory_within_workspace(runtime_workspace_env):
    """Sub-directory working_directory within workspace resolves relative scripts correctly."""
    ws_dir, _, _, nested_script, _, runtime, _ = runtime_workspace_env
    nested_dir = os.path.dirname(nested_script)

    # Relative to nested_dir: nested_task.py exists
    cmd = "python nested_task.py"
    output = await runtime._execute_command(cmd, workspace_path=ws_dir, working_directory=nested_dir)
    assert "STAGE031_NESTED_SUCCESS" in output


@pytest.mark.asyncio
async def test_runtime_rejects_working_directory_outside_workspace(runtime_workspace_env):
    """Working directory outside authorized workspace boundary must be rejected."""
    ws_dir, out_dir, _, _, _, runtime, _ = runtime_workspace_env

    cmd = "python some_script.py"
    with pytest.raises(PermissionError, match="escapes authorized workspace boundary"):
        await runtime._execute_command(cmd, workspace_path=ws_dir, working_directory=out_dir)


# ==============================================================================
# 6. EXECUTE_TASK DISPATCH & POLICY VIOLATION RECORDING
# ==============================================================================

@pytest.mark.asyncio
async def test_runtime_execute_task_records_policy_violation_and_fails_on_command_escape(runtime_workspace_env):
    """execute_task records a PolicyDecision DENY event and fails the task upon command boundary escape."""
    ws_dir, _, _, _, evil_script, runtime, _ = runtime_workspace_env

    escape_prompt = f"""
Execute out-of-bounds command:
```run_command
python "{evil_script}"
```
"""
    result = await runtime.execute_task(prompt=escape_prompt, workspace_path=ws_dir)
    assert result.status == RuntimeStatus.FAILED
    assert "escapes workspace boundary" in result.error_message.lower()
    assert len(result.policy_violations) >= 1
    assert result.policy_violations[0]["decision"] == "DENY"
    assert result.policy_violations[0]["tool_name"] == "RUN_COMMAND"

    # Verify event stream contains PolicyDecision DENY
    deny_events = [e for e in result.events if isinstance(e, PolicyDecision) and e.decision == "DENY"]
    assert len(deny_events) >= 1
    assert deny_events[0].tool_name == "RUN_COMMAND"


# ==============================================================================
# 7. REGRESSION PARITY: LOCAL_ACTION_RUNTIME VS VERIFICATION_ENGINE
# ==============================================================================

@pytest.mark.asyncio
async def test_runtime_and_verification_engine_confinement_parity(runtime_workspace_env):
    """Demonstrates complete parity between LocalWorkspaceActionRuntime and VerificationEngine."""
    ws_dir, _, good_script, _, evil_script, runtime, engine = runtime_workspace_env

    # Vector A: In-workspace absolute script
    cmd_good = f'python "{good_script}"'
    res_engine_good = await engine.execute_command(cmd_good, working_directory=ws_dir, workspace_boundary=ws_dir)
    out_runtime_good = await runtime._execute_command(cmd_good, workspace_path=ws_dir)
    assert res_engine_good.status == VerificationStatus.PASS
    assert "STAGE031_IN_WORKSPACE_SUCCESS" in out_runtime_good

    # Vector B: Out-of-workspace absolute script
    cmd_evil = f'python "{evil_script}"'
    res_engine_evil = await engine.execute_command(cmd_evil, working_directory=ws_dir, workspace_boundary=ws_dir)
    assert res_engine_evil.status == VerificationStatus.BLOCKED
    with pytest.raises(PermissionError) as pe_info:
        await runtime._execute_command(cmd_evil, workspace_path=ws_dir)
    assert "escapes workspace boundary" in str(pe_info.value).lower()

    # Vector C: Relative traversal script
    cmd_traversal = "python ../outside_directory/evil_escape.py"
    res_engine_trav = await engine.execute_command(cmd_traversal, working_directory=ws_dir, workspace_boundary=ws_dir)
    assert res_engine_trav.status == VerificationStatus.BLOCKED
    with pytest.raises(PermissionError) as pe_trav:
        await runtime._execute_command(cmd_traversal, workspace_path=ws_dir)
    assert "prohibited" in str(pe_trav.value).lower() or "escapes" in str(pe_trav.value).lower()

    # Vector D: Legitimate in-workspace relative script
    cmd_rel = "python valid_task.py"
    res_engine_rel = await engine.execute_command(cmd_rel, working_directory=ws_dir, workspace_boundary=ws_dir)
    out_runtime_rel = await runtime._execute_command(cmd_rel, workspace_path=ws_dir)
    assert res_engine_rel.status == VerificationStatus.PASS
    assert "STAGE031_IN_WORKSPACE_SUCCESS" in out_runtime_rel
