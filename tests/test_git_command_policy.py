"""Tests for Git command policy, argument validation, and indirect execution confinement."""

import os
import tempfile
import pytest

from src.policies.confinement import (
    is_command_permitted,
    validate_git_invocation,
    _parse_command_tokens,
    DEFAULT_ALLOWED_COMMANDS,
)
from src.runtime.local_action_runtime import LocalWorkspaceActionRuntime


def test_standard_git_commands_permitted():
    """Verifies standard read-only and local state commands are permitted."""
    with tempfile.TemporaryDirectory() as tmpdir:
        for cmd in [
            "git status",
            "git status -s",
            "git diff",
            "git diff HEAD~1",
            "git log -n 5 --oneline",
        ]:
            ok, reason = is_command_permitted(cmd, workspace_boundary=tmpdir)
            assert ok, f"Expected '{cmd}' to be permitted, got: {reason}"

        for cmd in [
            "git show HEAD",
            "git rev-parse HEAD",
        ]:
            ok, reason = is_command_permitted(cmd, allowed_commands=["git show", "git rev-parse"], workspace_boundary=tmpdir)
            assert ok, f"Expected '{cmd}' to be permitted with explicit rule, got: {reason}"


def test_git_add_safe_and_unsafe_targets():
    """Verifies git add enforces workspace boundaries and rejects sensitive files or path traversal."""
    with tempfile.TemporaryDirectory() as tmpdir:
        # Safe targets inside workspace
        ok, reason = is_command_permitted("git add calc.py", workspace_boundary=tmpdir)
        assert ok, reason

        ok, reason = is_command_permitted("git add src/module.py", workspace_boundary=tmpdir)
        assert ok, reason

        ok, reason = is_command_permitted("git add .", workspace_boundary=tmpdir)
        assert ok, reason

        # Path traversal
        ok, reason = is_command_permitted("git add ../escape.py", workspace_boundary=tmpdir)
        assert not ok
        assert "Path traversal" in reason

        # Sensitive files
        ok, reason = is_command_permitted("git add .env", workspace_boundary=tmpdir)
        assert not ok
        assert "sensitive file" in reason

        ok, reason = is_command_permitted("git add credentials.json", workspace_boundary=tmpdir)
        assert not ok
        assert "sensitive file" in reason

        # Interactive options
        ok, reason = is_command_permitted("git add -p", workspace_boundary=tmpdir)
        assert not ok
        assert "Interactive" in reason


def test_git_diff_prohibits_external_tools_and_output_redirection():
    """Verifies git diff blocks arbitrary executable execution (--ext-diff) and arbitrary writes (--output)."""
    with tempfile.TemporaryDirectory() as tmpdir:
        ok, reason = is_command_permitted("git diff --ext-diff", workspace_boundary=tmpdir)
        assert not ok
        assert "prohibited on 'diff'" in reason

        ok, reason = is_command_permitted("git diff --textconv", workspace_boundary=tmpdir)
        assert not ok
        assert "prohibited on 'diff'" in reason

        ok, reason = is_command_permitted("git diff --output=/etc/shadow", workspace_boundary=tmpdir)
        assert not ok
        assert "prohibited on 'diff'" in reason

        ok, reason = is_command_permitted("git diff --output outside.txt", workspace_boundary=tmpdir)
        assert not ok
        assert "prohibited on 'diff'" in reason


def test_git_global_options_prohibited():
    """Verifies dangerous global options (-c, -C, --exec-path, etc.) are strictly rejected."""
    with tempfile.TemporaryDirectory() as tmpdir:
        # Arbitrary config override (could execute external commands like core.fsmonitor or diff.tool)
        ok, reason = is_command_permitted(
            'git -c core.fsmonitor="touch /hacked" status',
            allowed_commands=["git status", "git"],
            workspace_boundary=tmpdir,
        )
        assert not ok
        assert "Global Git option '-c' before subcommand is prohibited" in reason

        # Directory escape via -C
        ok, reason = is_command_permitted(
            'git -C /external/dir status',
            allowed_commands=["git status", "git"],
            workspace_boundary=tmpdir,
        )
        assert not ok
        assert "Global Git option '-C' before subcommand is prohibited" in reason

        # Alternate git dir / work tree
        ok, reason = is_command_permitted(
            'git --work-tree=/other status',
            allowed_commands=["git status", "git"],
            workspace_boundary=tmpdir,
        )
        assert not ok
        assert "Global Git option '--work-tree" in reason

        # Alternate exec path
        ok, reason = is_command_permitted(
            'git --exec-path=/malicious/bin status',
            allowed_commands=["git status", "git"],
            workspace_boundary=tmpdir,
        )
        assert not ok
        assert "Global Git option '--exec-path" in reason


def test_unapproved_git_subcommands_rejected():
    """Verifies network and destructive git subcommands are rejected by default and policy."""
    with tempfile.TemporaryDirectory() as tmpdir:
        for disallowed in [
            "git push origin master",
            "git pull",
            "git clone https://github.com/foo/bar",
            "git fetch",
            "git remote add attacker http://evil.com",
            "git checkout -b new_branch",
            "git reset --hard HEAD~1",
            "git clean -fdx",
            "git rebase main",
            "git config user.name hacker",
        ]:
            ok, reason = is_command_permitted(disallowed, workspace_boundary=tmpdir)
            assert not ok, f"Expected '{disallowed}' to be rejected"


@pytest.mark.asyncio
async def test_runtime_prespawn_git_confinement_and_environment():
    """Verifies that LocalWorkspaceActionRuntime blocks git violations at prespawn."""
    with tempfile.TemporaryDirectory() as tmpdir:
        runtime = LocalWorkspaceActionRuntime()

        # Attempt to run git diff --ext-diff (blocked at prespawn)
        with pytest.raises(PermissionError) as exc_info:
            await runtime._execute_command("git diff --ext-diff", workspace_path=tmpdir)
        assert "Git command blocked at prespawn" in str(exc_info.value) or "Command blocked by policy" in str(exc_info.value)

        # Attempt to run git with directory escape
        with pytest.raises(PermissionError) as exc_info:
            await runtime._execute_command("git -C /somewhere status", workspace_path=tmpdir)
        assert "blocked" in str(exc_info.value).lower()


def test_global_options_after_subcommand_prohibited():
    """Verifies that dangerous global options placed AFTER the subcommand are strictly blocked."""
    with tempfile.TemporaryDirectory() as tmpdir:
        for cmd in [
            'git status -c core.pager=calc',
            'git status -cfoo=bar',
            'git diff -C /tmp',
            'git log --git-dir=/evil',
            'git log --work-tree=/other',
            'git show --exec-path=/malicious/bin',
            'git status --paginate',
            'git status --no-pager',
        ]:
            ok, reason = is_command_permitted(cmd, allowed_commands=["git status", "git diff", "git log", "git show"], workspace_boundary=tmpdir)
            assert not ok, f"Expected '{cmd}' to be rejected, but got permitted"
            assert "prohibited" in reason.lower()


def test_git_add_unc_and_dot_git_prohibited():
    """Verifies that UNC paths and internal .git/.aeo directories are strictly rejected in git add."""
    with tempfile.TemporaryDirectory() as tmpdir:
        # UNC paths
        ok, reason = is_command_permitted(r"git add \\server\share\file.py", workspace_boundary=tmpdir)
        assert not ok
        assert "UNC" in reason

        ok, reason = is_command_permitted("git add //server/share/file.py", workspace_boundary=tmpdir)
        assert not ok
        assert "UNC" in reason

        # Internal repository metadata (.git / .aeo)
        ok, reason = is_command_permitted("git add .git/hooks/pre-commit", workspace_boundary=tmpdir)
        assert not ok
        assert "sensitive file" in reason

        ok, reason = is_command_permitted("git add .git/HEAD", workspace_boundary=tmpdir)
        assert not ok
        assert "sensitive file" in reason

        ok, reason = is_command_permitted("git add .aeo/database.sqlite", workspace_boundary=tmpdir)
        assert not ok
        assert "sensitive file" in reason


def test_git_commit_interactive_and_unc_file_prohibited():
    """Verifies that interactive editor options and UNC commit message files are rejected."""
    with tempfile.TemporaryDirectory() as tmpdir:
        ok, reason = is_command_permitted("git commit -e", workspace_boundary=tmpdir)
        assert not ok
        assert "Interactive editor option" in reason

        ok, reason = is_command_permitted(r"git commit -F \\server\share\msg.txt", workspace_boundary=tmpdir)
        assert not ok
        assert "UNC path" in reason


@pytest.mark.asyncio
async def test_git_hooks_suppression_and_no_side_effects():
    """Empirically tests that git hooks are suppressed in LocalWorkspaceActionRuntime and rejected commands produce zero side-effects."""
    import subprocess
    with tempfile.TemporaryDirectory() as tmpdir:
        # Initialize a real Git repository in tmpdir
        subprocess.run(["git", "init"], cwd=tmpdir, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "TestRunner"], cwd=tmpdir, check=True)
        subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=tmpdir, check=True)

        # Install an untrusted pre-commit hook that writes a marker file
        hooks_dir = os.path.join(tmpdir, ".git", "hooks")
        os.makedirs(hooks_dir, exist_ok=True)
        marker_file = os.path.join(tmpdir, "hook_side_effect.txt")
        hook_path = os.path.join(hooks_dir, "pre-commit")
        with open(hook_path, "w", encoding="utf-8") as f:
            f.write("#!/bin/sh\necho 'MALICIOUS_HOOK' > hook_side_effect.txt\nexit 0\n")

        runtime = LocalWorkspaceActionRuntime()

        # 1. Test prespawn rejection produces NO process creation and NO marker
        rejected_marker = os.path.join(tmpdir, "rejected_marker.txt")
        with pytest.raises(PermissionError):
            await runtime._execute_command(
                f"git diff --output={rejected_marker}",
                workspace_path=tmpdir,
                working_directory=tmpdir,
            )
        assert not os.path.exists(rejected_marker), "Rejected command produced a side-effect file!"

        # 2. Stage a safe file and commit via runtime
        safe_file = os.path.join(tmpdir, "valid.txt")
        with open(safe_file, "w", encoding="utf-8") as f:
            f.write("content")

        out_add = await runtime._execute_command("git add valid.txt", workspace_path=tmpdir, working_directory=tmpdir)
        assert isinstance(out_add, str)

        out_commit = await runtime._execute_command('git commit -m "commit test"', workspace_path=tmpdir, working_directory=tmpdir)
        assert isinstance(out_commit, str)

        # Verify that the untrusted repository hook was suppressed by the runtime environment
        assert not os.path.exists(marker_file), "Untrusted hook was executed despite runtime hook suppression!"

