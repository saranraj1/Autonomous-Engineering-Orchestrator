"""Wire-level fail-closed sandbox policies for the Antigravity agent runtime."""

from typing import Any, Callable
from src.policies.confinement import (
    is_path_inside_workspace,
    is_sensitive_path,
    is_command_permitted,
    DEFAULT_ALLOWED_COMMANDS,
)


class _FallbackBuiltinTools:
    CREATE_FILE = "create_file"
    EDIT_FILE = "edit_file"
    VIEW_FILE = "view_file"
    FIND_FILE = "find_file"
    LIST_DIR = "list_dir"
    SEARCH_DIR = "search_dir"
    RUN_COMMAND = "run_command"
    TERMINAL_RUN_COMMAND = "terminal_run_command"
    PYTHON_INTERPRETER = "python_interpreter"
    BROWSER_RUN_COMMAND = "browser_run_command"


try:
    from google.antigravity import BuiltinTools
    from google.antigravity.hooks.policy import Policy, Decision
except Exception:
    BuiltinTools = _FallbackBuiltinTools()
    Policy = None
    Decision = None


def evaluate_action(
    tool_name: str,
    arguments: dict[str, Any],
    workspace_path: str,
    allowed_commands: list[str] | None = None,
) -> tuple[bool, str, str]:
    """Pure policy evaluator returning (is_approved, decision_name, reason).

    Can be evaluated directly or used within runtime adapter callbacks.
    """
    # 1. Inspect file tool actions
    file_tools = {
        BuiltinTools.CREATE_FILE,
        BuiltinTools.EDIT_FILE,
        BuiltinTools.VIEW_FILE,
        BuiltinTools.FIND_FILE,
        "create_file",
        "edit_file",
        "view_file",
        "find_file",
        "write_file",
        "rename_file",
        "move_file",
        "delete_file",
    }
    dir_tools = {
        BuiltinTools.LIST_DIR,
        BuiltinTools.SEARCH_DIR,
        "list_dir",
        "search_dir",
    }

    if tool_name in file_tools or tool_name in dir_tools:
        targets = [
            arguments.get("path"),
            arguments.get("file_path"),
            arguments.get("dir_path"),
            arguments.get("target_path"),
            arguments.get("source_path"),
            arguments.get("destination"),
            arguments.get("dest_path"),
            arguments.get("new_path"),
        ]
        target_paths = [t for t in targets if t and isinstance(t, str)]
        if not target_paths:
            return False, "DENY", "No target path specified for filesystem tool"

        for target in target_paths:
            # Check sensitive path
            if is_sensitive_path(target):
                return False, "DENY", f"Access to sensitive credential path denied: {target}"

            # Check canonical workspace confinement
            if not is_path_inside_workspace(target, workspace_path):
                return False, "DENY", f"Path escapes workspace boundary: {target} (Workspace: {workspace_path})"

        return True, "APPROVE", "Filesystem action is within canonical workspace and non-sensitive"

    # 2. Inspect command execution tool actions
    if tool_name in (BuiltinTools.RUN_COMMAND, "run_command"):
        command_str = arguments.get("command", "") or arguments.get("cmd", "")
        permitted, reason = is_command_permitted(
            command_str,
            allowed_commands=allowed_commands,
            workspace_boundary=workspace_path,
        )
        if not permitted:
            return False, "DENY", f"Command denied by conservative whitelist: {reason}"
        return True, "APPROVE", f"Command permitted: {reason}"

    # 3. Informational / control tools
    if tool_name in (BuiltinTools.FINISH, BuiltinTools.ASK_QUESTION, "finish", "ask_question"):
        return True, "APPROVE", "Control tool approved"

    # Fail closed on unknown tools
    return False, "DENY", f"Unknown or unapproved tool '{tool_name}' blocked by fail-closed policy"


def create_sandbox_policies(
    workspace_path: str,
    allowed_commands: list[str] | None = None,
    on_violation_callback: Callable[[str, dict, str], None] | None = None,
) -> list[Policy]:
    if Policy is None or Decision is None:
        raise RuntimeError("google.antigravity is required to create wire-level Policy rules.")
    allowed = allowed_commands if allowed_commands is not None else DEFAULT_ALLOWED_COMMANDS

    def file_path_predicate(ctx) -> bool:
        args = ctx.tool_call.args
        approved, _, reason = evaluate_action(ctx.tool_call.name, args, workspace_path, allowed)
        if not approved:
            if on_violation_callback:
                on_violation_callback(ctx.tool_call.name, args, reason)
            return True  # Match when predicate is True to trigger DENY
        return False

    def command_predicate(ctx) -> bool:
        args = ctx.tool_call.args
        approved, _, reason = evaluate_action(ctx.tool_call.name, args, workspace_path, allowed)
        if not approved:
            if on_violation_callback:
                on_violation_callback(ctx.tool_call.name, args, reason)
            return True  # Match to trigger DENY
        return False

    return [
        # Explicit DENY on file policy violations
        Policy(
            tool="*",
            decision=Decision.DENY,
            when=file_path_predicate,
            name="fail_closed_filesystem_boundary",
        ),
        # Explicit DENY on command policy violations
        Policy(
            tool=BuiltinTools.RUN_COMMAND,
            decision=Decision.DENY,
            when=command_predicate,
            name="fail_closed_command_boundary",
        ),
        # Safe autonomous approvals
        Policy(tool=BuiltinTools.CREATE_FILE, decision=Decision.APPROVE, name="allow_create_file"),
        Policy(tool=BuiltinTools.EDIT_FILE, decision=Decision.APPROVE, name="allow_edit_file"),
        Policy(tool=BuiltinTools.VIEW_FILE, decision=Decision.APPROVE, name="allow_view_file"),
        Policy(tool=BuiltinTools.LIST_DIR, decision=Decision.APPROVE, name="allow_list_dir"),
        Policy(tool=BuiltinTools.SEARCH_DIR, decision=Decision.APPROVE, name="allow_search_dir"),
        Policy(tool=BuiltinTools.RUN_COMMAND, decision=Decision.APPROVE, name="allow_safe_commands"),
    ]
