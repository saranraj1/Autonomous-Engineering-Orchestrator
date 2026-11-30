"""Local Workspace Action Runtime executing sandboxed file and shell operations directly against a workspace."""

import asyncio
import json
import os
import re
import shlex
import sys
import time
import uuid
from typing import Callable, Any, Sequence

from src.runtime.interface import AgentRuntime
from src.runtime.models import (
    RuntimeConfig,
    RuntimeStatus,
    AgentExecutionResult,
)
from src.runtime.events import (
    AgentEvent,
    AgentStarted,
    AgentMessage,
    ToolCallStarted,
    ToolCallCompleted,
    PolicyDecision,
    AgentCompleted,
    AgentFailed,
)
from src.policies.confinement import (
    canonicalize_path,
    is_path_inside_workspace,
    is_command_permitted,
    _parse_command_tokens,
    parse_python_invocation,
    validate_git_invocation,
    get_sanitized_git_env,
    APPROVED_PYTHON_MODULES,
)
from src.verification.engine import sanitize_environment, kill_process_tree
from src.diagnostics.redaction import SecretRedactor


class LocalWorkspaceActionRuntime(AgentRuntime):
    """Deterministic, sandbox-confined runtime that inspects and mutates real workspace files."""

    def __init__(
        self,
        default_config: RuntimeConfig | None = None,
        action_generator: Callable[[str, str], list[dict[str, Any]] | None] | None = None,
    ):
        self.config = default_config or RuntimeConfig()
        self._is_cancelled = False
        self.action_generator = action_generator
        self._current_proc: asyncio.subprocess.Process | None = None

    def set_action_generator(
        self, generator: Callable[[str, str], list[dict[str, Any]] | None] | None
    ) -> None:
        """Sets or clears an action generator callback for procedural action synthesis."""
        self.action_generator = generator

    async def initialize(self, config: RuntimeConfig) -> None:
        self.config = config

    async def cancel(self) -> None:
        self._is_cancelled = True
        proc = self._current_proc
        self._current_proc = None
        if proc and proc.pid:
            kill_process_tree(proc.pid)

    async def close(self) -> None:
        await self.cancel()

    def _resolve_and_confine(self, rel_path: str, workspace_path: str, allow_root: bool = False) -> str:
        """Resolves target file path and strictly enforces workspace confinement and sensitive path protection."""
        canon_ws = canonicalize_path(workspace_path)
        stripped = (rel_path or "").strip()
        if allow_root and stripped in ("", ".", "./", ".\\"):
            return canon_ws
        raw_target = os.path.join(canon_ws, stripped.lstrip("/\\"))
        canon_target = canonicalize_path(raw_target)

        # For files that do not exist yet, check the parent directory or common prefix
        if not is_path_inside_workspace(canon_target, canon_ws):
            raise PermissionError(
                f"Path confinement violation: Target path '{rel_path}' resolves to '{canon_target}', "
                f"which escapes canonical workspace boundary '{canon_ws}'."
            )

        from src.policies.confinement import is_sensitive_path
        rel_inside_ws = os.path.relpath(canon_target, canon_ws)
        if not (allow_root and rel_inside_ws == "."):
            if is_sensitive_path(rel_inside_ws) or is_sensitive_path(rel_path) or is_sensitive_path(canon_target):
                raise PermissionError(
                    f"Path confinement violation: Target path '{rel_path}' is a sensitive path and cannot be accessed."
                )

        return canon_target

    def _execute_read_file(self, target_path: str, max_chars: int = 16000) -> str:
        if not os.path.exists(target_path) or not os.path.isfile(target_path):
            raise FileNotFoundError(f"Cannot read non-existent file: {os.path.basename(target_path)}")
        with open(target_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read(max_chars + 1)
        truncated = len(content) > max_chars
        if truncated:
            content = content[:max_chars] + "\n... [truncated]"
        return SecretRedactor.redact(content)

    def _execute_list_dir(self, target_path: str, max_entries: int = 200) -> str:
        if not os.path.exists(target_path) or not os.path.isdir(target_path):
            raise FileNotFoundError(f"Cannot list non-existent directory: {os.path.basename(target_path)}")
        from src.policies.confinement import is_sensitive_path
        entries: list[str] = []
        for entry in sorted(os.listdir(target_path)):
            if entry in (".git", ".aeo", "__pycache__", ".pytest_cache", "node_modules"):
                continue
            if is_sensitive_path(entry):
                continue
            full = os.path.join(target_path, entry)
            entries.append(f"{entry}/" if os.path.isdir(full) else entry)
            if len(entries) >= max_entries:
                entries.append("... [truncated]")
                break
        return "\n".join(entries) if entries else "(empty directory)"

    def _execute_write_file(self, target_path: str, content: str) -> str:
        os.makedirs(os.path.dirname(target_path), exist_ok=True)
        with open(target_path, "w", encoding="utf-8") as f:
            f.write(content)
        return f"Wrote {len(content)} bytes to {os.path.basename(target_path)}"

    def _execute_edit_file(self, target_path: str, search: str, replace: str) -> str:
        if not os.path.exists(target_path):
            raise FileNotFoundError(f"Cannot edit non-existent file: {target_path}")
        with open(target_path, "r", encoding="utf-8") as f:
            current = f.read()

        if search in current:
            updated = current.replace(search, replace, 1)
        elif search.strip() and search.strip() in current:
            updated = current.replace(search.strip(), replace.strip(), 1)
        else:
            # Tier 3: Line-by-line whitespace/indentation-normalized sliding window match
            src_lines = current.splitlines(keepends=True)
            search_lines = [ln.strip() for ln in search.strip("\r\n").splitlines()]
            while search_lines and not search_lines[0]:
                search_lines.pop(0)
            while search_lines and not search_lines[-1]:
                search_lines.pop()

            matched_idx: int | None = None
            if search_lines:
                win_len = len(search_lines)
                for i in range(0, len(src_lines) - win_len + 1):
                    window = [src_lines[i + j].strip() for j in range(win_len)]
                    if window == search_lines:
                        matched_idx = i
                        break

            if matched_idx is None:
                raise ValueError(f"Search block not found in file: {os.path.basename(target_path)}")

            rep_lines = replace.splitlines()
            rep_text = replace
            if len(rep_lines) == 1 and rep_lines[0] and not rep_lines[0].startswith((" ", "\t")):
                orig_line = src_lines[matched_idx]
                base_indent = orig_line[: len(orig_line) - len(orig_line.lstrip(" \t"))]
                if base_indent:
                    rep_text = f"{base_indent}{rep_lines[0]}"
            if rep_text and not rep_text.endswith(("\n", "\r")) and matched_idx + len(search_lines) < len(src_lines):
                rep_text += "\n"
            updated = "".join(src_lines[:matched_idx]) + rep_text + "".join(src_lines[matched_idx + len(search_lines):])

        with open(target_path, "w", encoding="utf-8") as f:
            f.write(updated)
        return f"Successfully edited {os.path.basename(target_path)}"

    def _execute_grep_search(self, target_path: str, pattern: str, max_hits: int = 60) -> str:
        """Searches workspace files for substring/regex pattern while excluding sensitive files."""
        from src.policies.confinement import is_sensitive_path

        if not pattern or not pattern.strip():
            raise ValueError("grep_search requires a non-empty pattern.")
        try:
            rx = re.compile(pattern)
            use_regex = True
        except re.error:
            use_regex = False

        hits: list[str] = []
        ignore_dirs = {".git", ".aeo", "__pycache__", ".pytest_cache", "venv", ".venv", "node_modules"}

        def _scan_file(fpath: str, label: str) -> None:
            if len(hits) >= max_hits or is_sensitive_path(label):
                return
            try:
                with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
                    for idx, line in enumerate(f, start=1):
                        matched = bool(rx.search(line)) if use_regex else (pattern in line)
                        if matched:
                            hits.append(f"{label}:{idx}: {SecretRedactor.redact(line.rstrip())[:180]}")
                            if len(hits) >= max_hits:
                                return
            except OSError:
                pass

        if os.path.isfile(target_path):
            _scan_file(target_path, os.path.basename(target_path))
        elif os.path.isdir(target_path):
            for dp, dns, fns in os.walk(target_path):
                dns[:] = sorted(d for d in dns if d not in ignore_dirs and not d.startswith(".worktree_aeo_"))
                for fn in sorted(fns):
                    rel = os.path.relpath(os.path.join(dp, fn), target_path).replace("\\", "/")
                    _scan_file(os.path.join(dp, fn), rel)
                    if len(hits) >= max_hits:
                        break
        else:
            raise FileNotFoundError(f"Cannot search non-existent path: {os.path.basename(target_path)}")

        return "\n".join(hits) if hits else f"(no matches for '{pattern}')"

    async def _execute_command(
        self,
        cmd_str: str,
        workspace_path: str,
        working_directory: str | None = None,
        timeout: float = 30.0,
    ) -> str:
        # Guard against positional timeout argument from legacy callers
        if isinstance(working_directory, (int, float)):
            timeout = float(working_directory)
            working_directory = None

        if not workspace_path or not str(workspace_path).strip():
            raise PermissionError("Missing authorized workspace boundary")

        canon_ws = canonicalize_path(workspace_path)
        if not canon_ws or not os.path.exists(canon_ws) or not os.path.isdir(canon_ws):
            raise PermissionError(f"Authorized workspace boundary '{workspace_path}' does not exist or is not a directory")

        if working_directory is not None:
            canon_cwd = canonicalize_path(working_directory)
            if not os.path.exists(canon_cwd) or not os.path.isdir(canon_cwd):
                raise PermissionError(f"Working directory '{working_directory}' does not exist or is not a directory")
            if not is_path_inside_workspace(canon_cwd, canon_ws):
                raise PermissionError(
                    f"Working directory '{working_directory}' escapes authorized workspace boundary '{canon_ws}'"
                )
        else:
            canon_cwd = canon_ws

        permitted, reason = is_command_permitted(
            cmd_str,
            allowed_commands=self.config.allowed_commands,
            workspace_boundary=canon_ws,
            working_directory=canon_cwd,
        )
        if not permitted:
            raise PermissionError(f"Command blocked by policy: {reason}")

        argv = _parse_command_tokens(cmd_str)
        if not argv:
            raise ValueError("Empty command string")

        executable = argv[0]
        base_exec_stem = os.path.splitext(os.path.basename(executable))[0].lower()
        if base_exec_stem in ("python", "python3"):
            executable = sys.executable
            # Defense-in-depth: Verify invocation target boundary immediately before process creation
            parsed = parse_python_invocation(argv)
            if parsed.target_type == "script":
                script_arg = parsed.target
                if not script_arg:
                    raise PermissionError("Missing script target in Python invocation")
                is_abs = os.path.isabs(script_arg) or script_arg.replace("\\", "/").startswith("/") or bool(re.match(r"^[a-zA-Z]:[\\/]", script_arg))
                if is_abs:
                    script_canon = canonicalize_path(script_arg)
                else:
                    script_canon = canonicalize_path(os.path.join(canon_cwd, script_arg))

                if not is_path_inside_workspace(script_canon, canon_ws):
                    raise PermissionError(
                        f"Target script '{script_arg}' escapes workspace boundary '{canon_ws}'"
                    )
            elif parsed.target_type == "module":
                mod_name = (parsed.target or "").lower()
                if not mod_name or mod_name not in APPROVED_PYTHON_MODULES:
                    raise PermissionError(f"Python module '{mod_name}' is not in approved allowlist")
            elif parsed.target_type in ("inline", "stdin", "empty", "error"):
                raise PermissionError(parsed.error_message or f"Prohibited Python invocation form: '{parsed.target_type}'")
            else:
                raise PermissionError(f"Unrecognized Python invocation form: '{parsed.target_type}'")
        elif base_exec_stem == "git":
            git_ok, git_reason = validate_git_invocation(
                argv,
                workspace_boundary=canon_ws,
                working_directory=canon_cwd,
            )
            if not git_ok:
                raise PermissionError(f"Git command blocked at prespawn: {git_reason}")

        if self._is_cancelled:
            raise asyncio.CancelledError("Runtime execution was cancelled")

        env = sanitize_environment()
        final_args = list(argv[1:])
        git_subcmd = argv[1].lower() if base_exec_stem == "git" and len(argv) >= 2 else ""
        if base_exec_stem == "git":
            env = get_sanitized_git_env(env)
            if git_subcmd in ("diff", "show", "log"):
                safe_flags = []
                if "--no-ext-diff" not in final_args:
                    safe_flags.append("--no-ext-diff")
                if "--no-textconv" not in final_args:
                    safe_flags.append("--no-textconv")
                if safe_flags:
                    final_args = [final_args[0]] + safe_flags + final_args[1:]
            elif git_subcmd == "commit":
                if "--no-gpg-sign" not in final_args:
                    final_args = [final_args[0], "--no-gpg-sign"] + final_args[1:]

        from contextlib import nullcontext
        from src.worktree.manager import scoped_safe_git_attributes

        attr_context = scoped_safe_git_attributes(canon_ws) if (base_exec_stem == "git" and git_subcmd in ("add", "commit")) else nullcontext()
        job = None
        with attr_context:
            proc = await asyncio.create_subprocess_exec(
                executable,
                *final_args,
                cwd=canon_cwd,
                env=env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            if self._is_cancelled:
                if proc.pid:
                    kill_process_tree(proc.pid)
                raise asyncio.CancelledError("Runtime execution was cancelled")
            self._current_proc = proc

            if sys.platform == "win32" and proc.pid:
                from src.policies.job_object import WindowsJobObject
                try:
                    job = WindowsJobObject(kill_on_close=True)
                    job.assign_pid(proc.pid)
                except Exception:
                    pass

            async def _close_proc() -> None:
                if proc.pid:
                    kill_process_tree(proc.pid)
                try:
                    if proc.returncode is None:
                        await asyncio.wait_for(proc.wait(), timeout=2.0)
                except Exception:
                    pass
                tr = getattr(proc, "_transport", None)
                if tr is not None:
                    try:
                        tr.close()
                    except Exception:
                        pass

            try:
                stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
                out_str = stdout.decode("utf-8", errors="replace") + stderr.decode("utf-8", errors="replace")
                return out_str.strip()
            except asyncio.TimeoutError:
                await _close_proc()
                raise TimeoutError(f"Command '{cmd_str}' timed out after {timeout}s")
            except asyncio.CancelledError:
                await _close_proc()
                raise
            except Exception:
                if proc.pid and proc.returncode is None:
                    await _close_proc()
                raise
            finally:
                self._current_proc = None
                if job:
                    try:
                        job.close()
                    except Exception:
                        pass

    @staticmethod
    def _normalize_json_action(item: dict[str, Any]) -> dict[str, Any]:
        """Normalizes tool/argument aliases emitted by diverse LLMs into canonical action dicts."""
        act_name = str(
            item.get("action")
            or item.get("tool")
            or item.get("tool_name")
            or item.get("cmd")
            or item.get("name")
            or ""
        ).strip()
        args = item.get("arguments") if isinstance(item.get("arguments"), dict) else item
        normalized = dict(args)

        # Handle shorthand dicts such as {"list_dir": "."} or {"read_file": "foo.py"}
        if not act_name:
            shorthand_keys = (
                "write_file",
                "create_file",
                "edit_file",
                "apply_patch",
                "read_file",
                "list_dir",
                "grep_search",
                "run_command",
            )
            for sk in shorthand_keys:
                if sk in item:
                    act_name = "edit_file" if sk == "apply_patch" else sk
                    val = item[sk]
                    if isinstance(val, dict):
                        normalized = dict(val)
                    elif isinstance(val, str):
                        if sk in ("read_file", "list_dir", "write_file", "create_file", "edit_file"):
                            normalized["path"] = val
                        elif sk == "grep_search":
                            normalized["pattern"] = val
                        elif sk == "run_command":
                            normalized["command"] = val
                    break

        if act_name:
            normalized["action"] = "edit_file" if act_name == "apply_patch" else act_name
        if "path" not in normalized:
            for alt in ("file_path", "filepath", "target_path", "filename"):
                if alt in normalized and normalized[alt]:
                    normalized["path"] = str(normalized[alt])
                    break
        if "search" not in normalized:
            for alt in ("old_text", "old_string", "search_text", "old", "target"):
                if alt in normalized:
                    normalized["search"] = str(normalized[alt])
                    break
        if "replace" not in normalized:
            for alt in ("new_text", "new_string", "replace_text", "new", "replacement"):
                if alt in normalized:
                    normalized["replace"] = str(normalized[alt])
                    break
        return normalized

    def parse_actions_from_prompt(self, prompt: str) -> list[dict[str, Any]]:
        """Extracts structured file creation, editing, and execution actions from prompt text."""
        # 0. Pure JSON payload (single object covering entire prompt)
        stripped_prompt = prompt.strip()
        if stripped_prompt.startswith("{") and stripped_prompt.endswith("}"):
            try:
                raw_data = json.loads(stripped_prompt)
                if isinstance(raw_data, dict):
                    if isinstance(raw_data.get("actions"), list):
                        return [self._normalize_json_action(a) for a in raw_data["actions"] if isinstance(a, dict)]
                    if "tool" in raw_data or "action" in raw_data:
                        return [self._normalize_json_action(raw_data)]
            except Exception:
                pass

        # Collect (start_offset, order_tiebreaker, action_dict) across ALL formats so mixed replies
        # (e.g. ```edit_file: ...``` followed by ```json {"actions": [{"run_command": ...}]}```)
        # preserve every action in document order instead of dropping markdown blocks on early return.
        collected: list[tuple[int, int, dict[str, Any]]] = []
        occupied_spans: list[tuple[int, int]] = []
        seq = 0

        # 1. JSON action blocks: ```json ... {"actions": [...]} ... ```
        for m in re.finditer(r"```json\s*(\{.*?\})\s*```", prompt, re.DOTALL):
            try:
                data = json.loads(m.group(1))
                if isinstance(data, dict) and "actions" in data and isinstance(data["actions"], list):
                    occupied_spans.append((m.start(), m.end()))
                    for a in data["actions"]:
                        if isinstance(a, dict):
                            collected.append((m.start(), seq, self._normalize_json_action(a)))
                            seq += 1
                elif isinstance(data, dict) and ("tool" in data or "action" in data or any(
                    k in data for k in ("read_file", "list_dir", "grep_search", "write_file", "create_file", "edit_file", "run_command")
                )):
                    occupied_spans.append((m.start(), m.end()))
                    collected.append((m.start(), seq, self._normalize_json_action(data)))
                    seq += 1
            except Exception:
                pass

        # 2. ```write_file: <path> ... ``` or ```file: <path> ... ```
        for m in re.finditer(r"```(?:write_file|create_file|file):\s*([^\r\n]+)\r?\n(.*?)```", prompt, re.DOTALL):
            occupied_spans.append((m.start(), m.end()))
            collected.append((m.start(), seq, {"action": "write_file", "path": m.group(1).strip(), "content": m.group(2)}))
            seq += 1

        # 3. ```edit_file: <path> ... SEARCH ... REPLACE ... ```
        for m in re.finditer(
            r"```edit_file:\s*([^\r\n]+)\r?\n<<<<<<< SEARCH\r?\n(.*?)=======\r?\n(.*?)>>>>>>> REPLACE\s*```",
            prompt,
            re.DOTALL,
        ):
            occupied_spans.append((m.start(), m.end()))
            collected.append((
                m.start(),
                seq,
                {
                    "action": "edit_file",
                    "path": m.group(1).strip(),
                    "search": m.group(2),
                    "replace": m.group(3),
                },
            ))
            seq += 1

        # 4. ```read_file: <path>``` or ```read_file\n<path>\n```
        for m in re.finditer(r"```read_file(?::\s*([^\r\n`]+)|\s*\r?\n([^\r\n`]+))\s*```", prompt):
            rel_path = (m.group(1) or m.group(2) or "").strip()
            if rel_path:
                occupied_spans.append((m.start(), m.end()))
                collected.append((m.start(), seq, {"action": "read_file", "path": rel_path}))
                seq += 1

        # 5. ```list_dir: <path>``` or ```list_dir\n<path>\n```
        for m in re.finditer(r"```list_dir(?::\s*([^\r\n`]*)|\s*\r?\n([^\r\n`]*))```", prompt):
            rel_path = (m.group(1) if m.group(1) is not None else (m.group(2) or "")).strip() or "."
            occupied_spans.append((m.start(), m.end()))
            collected.append((m.start(), seq, {"action": "list_dir", "path": rel_path}))
            seq += 1

        # 5b. ```grep_search: <pattern>```
        for m in re.finditer(r"```grep_search:\s*([^\r\n`]+)\r?\n?```", prompt):
            pat = m.group(1).strip()
            if pat:
                occupied_spans.append((m.start(), m.end()))
                collected.append((m.start(), seq, {"action": "grep_search", "path": ".", "pattern": pat}))
                seq += 1

        # 6. ```run_command\n<cmd>\n```
        for m in re.finditer(r"```(?:run_command|command|shell)\r?\n(.*?)\r?\n```", prompt, re.DOTALL):
            cmd = m.group(1).strip()
            if cmd:
                occupied_spans.append((m.start(), m.end()))
                collected.append((m.start(), seq, {"action": "run_command", "command": cmd}))
                seq += 1

        # 7. ### File: <path>\n```...\n``` (skip if fence already matched above)
        for m in re.finditer(
            r"(?:^|\n)#{1,4}\s*File:\s*([^\r\n]+)\r?\n```(?:[a-zA-Z0-9_-]+)?\r?\n(.*?)```",
            prompt,
            re.DOTALL,
        ):
            if any(s <= m.start() < e or s < m.end() <= e for s, e in occupied_spans):
                continue
            rel_path = m.group(1).strip().strip("`")
            collected.append((m.start(), seq, {"action": "write_file", "path": rel_path, "content": m.group(2)}))
            seq += 1

        collected.sort(key=lambda item: (item[0], item[1]))
        return [item[2] for item in collected]

    async def execute_task(
        self,
        prompt: str,
        workspace_path: str,
        timeout_seconds: float | None = None,
        event_callback: Callable[[AgentEvent], None] | None = None,
    ) -> AgentExecutionResult:
        self._is_cancelled = False
        start_time = time.time()
        timeout = timeout_seconds or self.config.timeout_seconds
        events: list[AgentEvent] = []
        violations: list[dict] = []
        conversation_id = f"local-act-{uuid.uuid4().hex[:12]}"

        def dispatch_event(event: AgentEvent) -> None:
            events.append(event)
            if event_callback:
                try:
                    event_callback(event)
                except Exception:
                    pass

        canon_ws = canonicalize_path(workspace_path)
        if not canon_ws or not os.path.exists(canon_ws):
            err_msg = f"Target workspace path '{workspace_path}' does not exist."
            dispatch_event(AgentFailed(error_type="WorkspaceError", error_message=err_msg))
            return AgentExecutionResult(
                status=RuntimeStatus.FAILED,
                conversation_id=conversation_id,
                duration_seconds=0.0,
                events=events,
                error_message=err_msg,
            )

        dispatch_event(AgentStarted(conversation_id=conversation_id, workspace_path=canon_ws))

        actions: list[dict[str, Any]] = []
        if self.action_generator:
            try:
                gen_actions = self.action_generator(prompt, canon_ws)
                if gen_actions:
                    actions = list(gen_actions)
            except Exception:
                pass

        if not actions:
            actions = self.parse_actions_from_prompt(prompt)

        tool_calls_count = 0
        executed_summaries: list[str] = []

        try:
            for act in actions:
                if self._is_cancelled:
                    dispatch_event(AgentFailed(error_type="CancelledError", error_message="Task execution cancelled"))
                    return AgentExecutionResult(
                        status=RuntimeStatus.CANCELLED,
                        conversation_id=conversation_id,
                        duration_seconds=time.time() - start_time,
                        events=events,
                        error_message="Execution cancelled",
                    )

                action_type = act.get("action", "")

                if action_type in ("write_file", "create_file"):
                    rel_path = act["path"]
                    content = act.get("content", "")
                    try:
                        resolved = self._resolve_and_confine(rel_path, canon_ws)
                    except PermissionError as pe:
                        violations.append({"tool_name": "CREATE_FILE", "decision": "DENY", "args": {"path": rel_path}, "reason": str(pe)})
                        dispatch_event(PolicyDecision(tool_name="CREATE_FILE", decision="DENY", rule_name="sandbox_confinement", reason=str(pe)))
                        raise pe

                    started_ev = ToolCallStarted(tool_name="CREATE_FILE", arguments={"path": rel_path})
                    started_ev.details.update(
                        {
                            "io_direction": "input",
                            "channel": "tool_args",
                            "text": f"write_file: {rel_path}\n{SecretRedactor.redact(content[:1200])}",
                        }
                    )
                    dispatch_event(started_ev)
                    summary = self._execute_write_file(resolved, content)
                    tool_calls_count += 1
                    done_ev = ToolCallCompleted(tool_name="CREATE_FILE", result=summary)
                    done_ev.details.update(
                        {
                            "io_direction": "output",
                            "channel": "file_diff",
                            "text": f"+++ {rel_path}\n{SecretRedactor.redact(content[:1200])}",
                        }
                    )
                    dispatch_event(done_ev)
                    executed_summaries.append(summary)

                elif action_type == "edit_file":
                    rel_path = act["path"]
                    search = act.get("search", "")
                    replace = act.get("replace", "")
                    try:
                        resolved = self._resolve_and_confine(rel_path, canon_ws)
                    except PermissionError as pe:
                        violations.append({"tool_name": "EDIT_FILE", "decision": "DENY", "args": {"path": rel_path}, "reason": str(pe)})
                        dispatch_event(PolicyDecision(tool_name="EDIT_FILE", decision="DENY", rule_name="sandbox_confinement", reason=str(pe)))
                        raise pe

                    started_ev = ToolCallStarted(tool_name="EDIT_FILE", arguments={"path": rel_path})
                    started_ev.details.update(
                        {
                            "io_direction": "input",
                            "channel": "tool_args",
                            "text": f"edit_file: {rel_path}\n--- search ---\n{SecretRedactor.redact(search[:600])}\n+++ replace +++\n{SecretRedactor.redact(replace[:600])}",
                        }
                    )
                    dispatch_event(started_ev)
                    summary = self._execute_edit_file(resolved, search, replace)
                    tool_calls_count += 1
                    done_ev = ToolCallCompleted(tool_name="EDIT_FILE", result=summary)
                    done_ev.details.update(
                        {
                            "io_direction": "output",
                            "channel": "file_diff",
                            "text": f"@@ {rel_path} @@\n- {SecretRedactor.redact(search[:500])}\n+ {SecretRedactor.redact(replace[:500])}",
                        }
                    )
                    dispatch_event(done_ev)
                    executed_summaries.append(summary)

                elif action_type == "read_file":
                    rel_path = act["path"]
                    try:
                        resolved = self._resolve_and_confine(rel_path, canon_ws)
                    except PermissionError as pe:
                        violations.append({"tool_name": "VIEW_FILE", "decision": "DENY", "args": {"path": rel_path}, "reason": str(pe)})
                        dispatch_event(PolicyDecision(tool_name="VIEW_FILE", decision="DENY", rule_name="sandbox_confinement", reason=str(pe)))
                        raise pe

                    dispatch_event(ToolCallStarted(tool_name="VIEW_FILE", arguments={"path": rel_path}))
                    content = self._execute_read_file(resolved)
                    tool_calls_count += 1
                    dispatch_event(ToolCallCompleted(tool_name="VIEW_FILE", result=content[:500]))
                    executed_summaries.append(f"Read {rel_path}:\n{content}")

                elif action_type == "grep_search":
                    rel_path = act.get("path", ".")
                    pattern = act.get("pattern", "")
                    try:
                        resolved = self._resolve_and_confine(rel_path, canon_ws, allow_root=True)
                    except PermissionError as pe:
                        violations.append({"tool_name": "GREP_SEARCH", "decision": "DENY", "args": {"path": rel_path}, "reason": str(pe)})
                        dispatch_event(PolicyDecision(tool_name="GREP_SEARCH", decision="DENY", rule_name="sandbox_confinement", reason=str(pe)))
                        raise pe

                    dispatch_event(ToolCallStarted(tool_name="GREP_SEARCH", arguments={"path": rel_path, "pattern": pattern}))
                    matches = self._execute_grep_search(resolved, pattern)
                    tool_calls_count += 1
                    dispatch_event(ToolCallCompleted(tool_name="GREP_SEARCH", result=matches[:500]))
                    executed_summaries.append(f"Grep '{pattern}' in {rel_path}:\n{matches}")

                elif action_type == "list_dir":
                    rel_path = act.get("path", ".")
                    try:
                        resolved = self._resolve_and_confine(rel_path, canon_ws, allow_root=True)
                    except PermissionError as pe:
                        violations.append({"tool_name": "LIST_DIR", "decision": "DENY", "args": {"path": rel_path}, "reason": str(pe)})
                        dispatch_event(PolicyDecision(tool_name="LIST_DIR", decision="DENY", rule_name="sandbox_confinement", reason=str(pe)))
                        raise pe

                    dispatch_event(ToolCallStarted(tool_name="LIST_DIR", arguments={"path": rel_path}))
                    listing = self._execute_list_dir(resolved)
                    tool_calls_count += 1
                    dispatch_event(ToolCallCompleted(tool_name="LIST_DIR", result=listing[:500]))
                    executed_summaries.append(f"List {rel_path}:\n{listing}")

                elif action_type == "run_command":
                    cmd = act["command"]
                    started_ev = ToolCallStarted(tool_name="RUN_COMMAND", arguments={"command": cmd})
                    started_ev.details.update({"io_direction": "input", "channel": "verify_cmd", "text": f"$ {cmd}"})
                    dispatch_event(started_ev)
                    try:
                        out = await self._execute_command(cmd, canon_ws, timeout=timeout)
                    except PermissionError as pe:
                        violations.append(
                            {
                                "tool_name": "RUN_COMMAND",
                                "decision": "DENY",
                                "args": {"command": cmd},
                                "reason": str(pe),
                            }
                        )
                        dispatch_event(
                            PolicyDecision(
                                tool_name="RUN_COMMAND",
                                decision="DENY",
                                rule_name="sandbox_confinement",
                                reason=str(pe),
                            )
                        )
                        raise pe
                    tool_calls_count += 1
                    done_ev = ToolCallCompleted(tool_name="RUN_COMMAND", result=out[:500])
                    done_ev.details.update({"io_direction": "output", "channel": "stdout", "text": SecretRedactor.redact(out[:4000])})
                    dispatch_event(done_ev)
                    executed_summaries.append(f"Command '{cmd}' executed:\n{out[:4000]}")

            duration = time.time() - start_time
            if not actions:
                msg = "No executable file actions or commands detected in prompt."
                dispatch_event(AgentMessage(content=msg))
                out_text = msg
            else:
                out_text = f"Executed {len(actions)} workspace actions:\n" + "\n".join(f"- {s}" for s in executed_summaries)
                dispatch_event(AgentMessage(content=out_text))

            dispatch_event(AgentCompleted(text_output=out_text, duration_seconds=duration))
            return AgentExecutionResult(
                status=RuntimeStatus.COMPLETED,
                text_output=out_text,
                conversation_id=conversation_id,
                duration_seconds=duration,
                events=events,
                tool_calls_count=tool_calls_count,
                policy_violations=violations,
            )

        except Exception as e:
            duration = time.time() - start_time
            err_msg = SecretRedactor.redact(str(e))
            dispatch_event(AgentFailed(error_type=type(e).__name__, error_message=err_msg))
            partial_text = "\n".join(f"- {s}" for s in executed_summaries)[:4000] if executed_summaries else ""
            return AgentExecutionResult(
                status=RuntimeStatus.FAILED,
                text_output=partial_text,
                conversation_id=conversation_id,
                duration_seconds=duration,
                events=events,
                tool_calls_count=tool_calls_count,
                policy_violations=violations,
                error_message=err_msg,
            )
