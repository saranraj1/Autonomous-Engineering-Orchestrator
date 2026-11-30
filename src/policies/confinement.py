"""Canonical workspace path confinement, sensitive path detection, and command filtering."""

from dataclasses import dataclass, field
import os
from pathlib import Path
import re
import shlex

# Sensitive file and directory patterns (case-insensitive)
SENSITIVE_PATTERNS = [
    r"(^|[\\/])\.env(\..+)?$",
    r"(^|[\\/])\.ssh([\\/]|$)",
    r"(^|[\\/])id_rsa(\.pub)?$",
    r"(^|[\\/])id_ed25519(\.pub)?$",
    r"(^|[\\/])credentials\.json$",
    r"(^|[\\/])token\.json$",
    r"(^|[\\/])settings\.local\.json$",
    r"(^|[\\/])\.aws([\\/]|$)",
    r"(^|[\\/])\.git([\\/]|$)",
    r"(^|[\\/])\.aeo([\\/]|$)",
]

# Explicit destructive command patterns (case-insensitive)
DESTRUCTIVE_COMMAND_PATTERNS = [
    r"\bformat\b",
    r"\bshutdown\b",
    r"\breboot\b",
    r"\brm\s+-rf\s+[/~]",
    r"\bdel\b.*[a-z]:[\\/]",
    r"\bmkfs\b",
    r"\bdd\s+if=",
    r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:",  # Fork bomb
]

DEFAULT_ALLOWED_COMMANDS = [
    "pytest",
    "python",
    "python -m pytest",
    "ruff",
    "black",
    "git status",
    "git diff",
    "git log",
    "git add",
    "git commit",
]


def canonicalize_path(p: str | Path | None) -> str:
    """Resolves all symlinks, junctions, relative segments, and normalizes case/separators. Fails closed on invalid inputs."""
    if p is None:
        return ""
    p_str = str(p).strip()
    if not p_str or "\x00" in p_str:
        return ""
    try:
        resolved = Path(p_str).resolve(strict=False)
        real = os.path.realpath(str(resolved))
        return os.path.normcase(os.path.abspath(real))
    except Exception:
        try:
            return os.path.normcase(os.path.abspath(p_str))
        except Exception:
            return ""


def is_path_inside_workspace(target_path: str | Path | None, workspace_path: str | Path | None) -> bool:
    """Verifies that canonical target path resides strictly within the canonical workspace boundary."""
    if target_path is None or workspace_path is None:
        return False

    canon_workspace = canonicalize_path(workspace_path)
    if not canon_workspace:
        return False

    target_str = str(target_path).strip()
    if not target_str or "\x00" in target_str:
        return False

    # If target is relative, resolve it relative to workspace
    if not os.path.isabs(target_str):
        canon_target = canonicalize_path(os.path.join(canon_workspace, target_str))
    else:
        canon_target = canonicalize_path(target_str)

    if not canon_target:
        return False

    try:
        # Check common path prefix
        common = os.path.commonpath([canon_target, canon_workspace])
        return common == canon_workspace
    except Exception:
        # Happens on Windows if paths are on different drive letters (e.g. C: vs D:) or invalid
        return False


def is_sensitive_path(target_path: str | Path | None) -> bool:
    """Checks whether the target path matches known secret or credential files."""
    if target_path is None:
        return False
    path_str = str(target_path).replace("\\", "/")
    if "\x00" in path_str:
        return True  # Fail closed on null byte injection

    # If the path is inside .aeo/worktrees/, strip the worktree root prefix so we evaluate
    # the actual relative file inside the worktree (e.g. calc.py vs .git/config vs .env)
    wt_match = re.search(r"(?:^|[\\/])\.aeo[\\/]worktrees[\\/][^\\/]+(?:[\\/](.*))?$", path_str, re.IGNORECASE)
    if wt_match:
        inner_path = wt_match.group(1) or ""
        if not inner_path:
            # The worktree root itself is not a sensitive file
            return False
        path_str = inner_path

    for pattern in SENSITIVE_PATTERNS:
        if re.search(pattern, path_str, re.IGNORECASE):
            return True
    return False


def _has_unquoted_chaining_operators(cmd: str) -> bool:
    """Checks whether shell chaining operators (;, |, &, $(), `, >, <) occur outside quoted string literals."""
    in_single_quote = False
    in_double_quote = False
    escaped = False

    i = 0
    while i < len(cmd):
        ch = cmd[i]
        if escaped:
            escaped = False
            i += 1
            continue

        if ch == "\\":
            escaped = True
            i += 1
            continue

        if ch == "'" and not in_double_quote:
            in_single_quote = not in_single_quote
            i += 1
            continue

        if ch == '"' and not in_single_quote:
            in_double_quote = not in_double_quote
            i += 1
            continue

        if not in_single_quote and not in_double_quote:
            if ch in (";", "|", "&", "`", ">", "<"):
                return True
            if ch == "$" and i + 1 < len(cmd) and cmd[i + 1] == "(":
                return True

        i += 1

    return False


DISALLOWED_SHELL_WRAPPERS = {
    "bash", "sh", "zsh", "ksh", "csh", "tcsh",
    "cmd", "cmd.exe", "powershell", "powershell.exe", "pwsh", "pwsh.exe",
    "cscript", "cscript.exe", "wscript", "wscript.exe",
}

DISALLOWED_NETWORK_TOOLS = {
    "curl", "wget", "nc", "netcat", "ncat", "ssh", "scp", "sftp", "ftp",
    "telnet", "nmap", "socat",
}

DISALLOWED_PACKAGE_MANAGERS = {"pip", "pip3", "npm", "yarn", "pnpm", "cargo", "gem"}

APPROVED_PYTHON_MODULES = {"pytest", "unittest"}


@dataclass
class ParsedPythonInvocation:
    """Structured representation of a parsed Python interpreter invocation."""

    executable: str
    target_type: str  # "script", "module", "inline", "empty", "stdin", "error"
    target: str | None = None
    interpreter_options: list[str] = field(default_factory=list)
    script_args: list[str] = field(default_factory=list)
    error_message: str | None = None


def parse_python_invocation(tokens: list[str]) -> ParsedPythonInvocation:
    """Shared, position-aware parser for Python interpreter command tokens.

    Models Python's CLI argument syntax for the supported invocation subset:
    python [option] ... [-c cmd | -m mod | file | -] [arg] ...

    Distinguishes:
    1. Python executable (tokens[0])
    2. Interpreter options (e.g. -u, -W ignore, -X dev)
    3. Values consumed by interpreter options
    4. Script execution target (file or '--' followed by file)
    5. Approved module execution target (-m mod)
    6. Inline execution target (-c cmd) or stdin (-)
    7. Arguments passed to the executed script (all tokens following target)
    """
    if not tokens:
        return ParsedPythonInvocation(
            executable="",
            target_type="empty",
            error_message="Empty command tokens",
        )

    executable = tokens[0]
    n = len(tokens)
    if n == 1:
        return ParsedPythonInvocation(
            executable=executable,
            target_type="empty",
            error_message="Interactive python shell execution is prohibited",
        )

    interpreter_options: list[str] = []
    i = 1

    while i < n:
        tok = tokens[i]

        # 1. Option terminator '--'
        if tok == "--":
            interpreter_options.append(tok)
            i += 1
            if i >= n:
                return ParsedPythonInvocation(
                    executable=executable,
                    target_type="error",
                    interpreter_options=interpreter_options,
                    error_message="Option '--' requires a script path",
                )
            target = tokens[i]
            script_args = tokens[i + 1 :]
            return ParsedPythonInvocation(
                executable=executable,
                target_type="script",
                target=target,
                interpreter_options=interpreter_options,
                script_args=script_args,
            )

        # 2. Stdin indicator '-'
        if tok == "-":
            return ParsedPythonInvocation(
                executable=executable,
                target_type="stdin",
                target="-",
                interpreter_options=interpreter_options,
                script_args=tokens[i + 1 :],
                error_message="Python execution from standard input (-) is prohibited",
            )

        # 3. Inline execution '-c'
        if tok == "-c" or tok.startswith("-c"):
            if tok == "-c":
                if i + 1 >= n:
                    return ParsedPythonInvocation(
                        executable=executable,
                        target_type="error",
                        interpreter_options=interpreter_options,
                        error_message="Option '-c' requires an argument",
                    )
                code = tokens[i + 1]
                script_args = tokens[i + 2 :]
            else:
                code = tok[2:]
                script_args = tokens[i + 1 :]
            return ParsedPythonInvocation(
                executable=executable,
                target_type="inline",
                target=code,
                interpreter_options=interpreter_options,
                script_args=script_args,
            )

        # 4. Module execution '-m'
        if tok == "-m" or tok.startswith("-m"):
            if tok == "-m":
                if i + 1 >= n:
                    return ParsedPythonInvocation(
                        executable=executable,
                        target_type="error",
                        interpreter_options=interpreter_options,
                        error_message="Malformed python -m command without module name",
                    )
                mod_name = tokens[i + 1]
                script_args = tokens[i + 2 :]
            else:
                mod_name = tok[2:]
                script_args = tokens[i + 1 :]
            return ParsedPythonInvocation(
                executable=executable,
                target_type="module",
                target=mod_name,
                interpreter_options=interpreter_options,
                script_args=script_args,
            )

        # 5. Options with separate or attached values: -W, -X, --check-hash-based-pycs
        # 5a. Warning options: -W
        if tok == "-W" or tok.startswith("-W"):
            if tok == "-W":
                if i + 1 >= n:
                    return ParsedPythonInvocation(
                        executable=executable,
                        target_type="error",
                        interpreter_options=interpreter_options,
                        error_message="Option '-W' requires an argument",
                    )
                interpreter_options.extend([tok, tokens[i + 1]])
                i += 2
                continue
            else:
                interpreter_options.append(tok)
                i += 1
                continue

        # 5b. Extended options: -X
        if tok == "-X" or tok.startswith("-X"):
            if tok == "-X":
                if i + 1 >= n:
                    return ParsedPythonInvocation(
                        executable=executable,
                        target_type="error",
                        interpreter_options=interpreter_options,
                        error_message="Option '-X' requires an argument",
                    )
                interpreter_options.extend([tok, tokens[i + 1]])
                i += 2
                continue
            else:
                interpreter_options.append(tok)
                i += 1
                continue

        # 5c. --check-hash-based-pycs
        if tok == "--check-hash-based-pycs" or tok.startswith("--check-hash-based-pycs="):
            if tok == "--check-hash-based-pycs":
                if i + 1 >= n:
                    return ParsedPythonInvocation(
                        executable=executable,
                        target_type="error",
                        interpreter_options=interpreter_options,
                        error_message="Option '--check-hash-based-pycs' requires an argument",
                    )
                interpreter_options.extend([tok, tokens[i + 1]])
                i += 2
                continue
            else:
                interpreter_options.append(tok)
                i += 1
                continue

        # 6. Approved safe short interpreter options (reject unknown/risky flags)
        if tok.startswith("-"):
            allowed_short_chars = set("uBEIOsSvqdP")
            if tok.startswith("--") or len(tok) < 2 or not all(ch in allowed_short_chars for ch in tok[1:]):
                return ParsedPythonInvocation(
                    executable=executable,
                    target_type="error",
                    interpreter_options=interpreter_options,
                    error_message=f"Unsupported or disallowed Python interpreter option '{tok}'",
                )
            interpreter_options.append(tok)
            i += 1
            continue

        # 7. First non-option token: THIS IS THE SCRIPT TARGET!
        target = tok
        script_args = tokens[i + 1 :]

        # Robust handling for unquoted script paths containing spaces (e.g. on Windows)
        if not (target.endswith(".py") and os.path.exists(target)):
            for j in range(n, i, -1):
                candidate = " ".join(tokens[i:j])
                if candidate.endswith(".py") or os.path.exists(candidate):
                    target = candidate
                    script_args = tokens[j:]
                    break

        return ParsedPythonInvocation(
            executable=executable,
            target_type="script",
            target=target,
            interpreter_options=interpreter_options,
            script_args=script_args,
        )

    # 8. Loop finished with no target found
    return ParsedPythonInvocation(
        executable=executable,
        target_type="empty",
        interpreter_options=interpreter_options,
        error_message="Python invocation requires an approved module (-m pytest) or script path",
    )


APPROVED_GIT_SUBCOMMANDS = {"status", "diff", "log", "add", "commit", "show", "rev-parse"}

DISALLOWED_GIT_GLOBAL_OPTIONS = {
    "-c", "--config-env", "-C", "--git-dir", "--work-tree",
    "--exec-path", "--namespace", "--super-prefix", "--upload-pack",
    "--paginate", "--no-pager", "--literal-pathspecs", "--glob-pathspecs",
}

DISALLOWED_GIT_DIFF_OPTIONS = {
    "--ext-diff", "--textconv", "--no-textconv", "--output",
}


def get_sanitized_git_env(base_env: dict[str, str] | None = None) -> dict[str, str]:
    """Returns a hardened environment dict for Git subprocess execution.

    Neutralizes Git hooks (core.hooksPath=/dev/null), disables untrusted global configs,
    suppresses interactive terminal prompts, blocks external diff/merge drivers,
    disables custom SSH commands, and sets safe pagers and editors.

    Note: System gitconfig is preserved (GIT_CONFIG_NOSYSTEM is omitted) because on
    Windows it provides mandatory filesystem translation rules (core.autocrlf, core.filemode,
    fscache). User and repo tampering is neutralized via GIT_CONFIG_GLOBAL and GIT_CONFIG_PARAMETERS.
    """
    env = dict(base_env if base_env is not None else os.environ)
    # Strip sensitive credentials and authority secrets from Git subprocess execution
    for k in list(env.keys()):
        k_upper = k.upper()
        if any(pat in k_upper for pat in ("AEO_AUTHORITY", "AEO_SECRET", "API_KEY", "SECRET", "TOKEN", "PASSWORD", "PASSWD", "CREDENTIAL", "PRIVATE_KEY", "SSH_KEY")):
            env.pop(k, None)
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_ASKPASS"] = "echo"
    env["GIT_SSH_COMMAND"] = "false"
    env["GIT_CONFIG_PARAMETERS"] = (
        "'core.hooksPath=/dev/null' "
        "'core.fsmonitor=false' "
        "'credential.helper=' "
        "'core.askPass=echo' "
        "'core.sshCommand=false' "
        "'commit.gpgsign=false' "
        "'tag.gpgsign=false' "
        "'gpg.program=true' "
        "'gpg.ssh.program=true' "
        "'gpg.x509.program=true' "
        "'core.editor=true' "
        "'core.pager=cat' "
        "'interactive.diffFilter=' "
        "'uploadpack.packObjectsHook='"
    )
    env["GIT_PAGER"] = "cat"
    env["GIT_EDITOR"] = "true"
    env["GIT_SEQUENCE_EDITOR"] = "true"
    env.pop("GIT_EXTERNAL_DIFF", None)
    env["GIT_ALLOW_PROTOCOL"] = "file"
    return env


def validate_git_ref_name(ref_name: str) -> bool:
    """Validates that a Git branch or ref name is safe and does not contain option injection or path traversal."""
    if not ref_name or not isinstance(ref_name, str):
        return False
    ref_clean = ref_name.strip()
    if not ref_clean or ref_clean.startswith("-"):
        return False
    # Disallow control characters, spaces, and problematic git ref characters
    disallowed_chars = (" ", "\t", "\n", "\r", "\\", "~", "^", ":", "?", "*", "[", "@{")
    if any(c in ref_clean for c in disallowed_chars):
        return False
    if ".." in ref_clean or "//" in ref_clean:
        return False
    if ref_clean.startswith("/") or ref_clean.endswith("/"):
        return False
    return True


def validate_git_invocation(
    tokens: list[str],
    workspace_boundary: str | Path | None = None,
    working_directory: str | Path | None = None,
) -> tuple[bool, str]:
    """Strictly validates git invocation tokens against policy boundaries."""
    if len(tokens) < 2:
        return False, "Git invocation requires an approved subcommand"

    first_arg = tokens[1].lower()
    if first_arg.startswith("-"):
        return False, f"Global Git option '{tokens[1]}' before subcommand is prohibited"

    subcmd = first_arg
    if subcmd not in APPROVED_GIT_SUBCOMMANDS:
        return False, f"Git subcommand '{subcmd}' is not permitted (approved: {sorted(APPROVED_GIT_SUBCOMMANDS)})"

    # Scan ALL arguments in tokens[2:] for disallowed global or diff options placed after subcommand
    for arg in tokens[2:]:
        arg_low = arg.lower()
        for dis in DISALLOWED_GIT_GLOBAL_OPTIONS:
            if arg_low == dis or arg_low.startswith(f"{dis}=") or (dis.startswith("-") and not dis.startswith("--") and arg_low.startswith(dis)):
                return False, f"Global Git option '{arg}' is prohibited"
        for diff_opt in DISALLOWED_GIT_DIFF_OPTIONS:
            if arg_low == diff_opt or arg_low.startswith(f"{diff_opt}="):
                return False, f"Git option '{arg}' is prohibited on '{subcmd}'"

    # Subcommand-specific constraints
    if subcmd in ("diff", "show", "log"):
        for arg in tokens[2:]:
            arg_low = arg.lower()
            if arg_low in DISALLOWED_GIT_DIFF_OPTIONS or arg_low.startswith("--output=") or arg_low == "--output":
                return False, f"Git option '{arg}' is prohibited on '{subcmd}'"

    elif subcmd == "add":
        disallowed_add_prefixes = ("--pathspec-from-file", "--chmod", "--edit", "--interactive", "--patch")
        for target in tokens[2:]:
            t_low = target.lower()
            if target in ("-p", "--patch", "-e", "--edit", "-i", "--interactive"):
                return False, f"Interactive git add option '{target}' is prohibited"
            if any(t_low == p or t_low.startswith(f"{p}=") for p in disallowed_add_prefixes):
                return False, f"Git add option '{target}' is prohibited"
            if target.startswith("-") or target == "--":
                if t_low not in {"--", "-u", "--update", "-n", "--dry-run", "-v", "--verbose", "-f", "--force", "-a", "--all"}:
                    return False, f"Unapproved git add option '{target}' is prohibited"
                continue
            norm = target.replace("\\", "/")
            if norm.startswith("//") or target.startswith("\\\\"):
                return False, f"UNC path in git add target '{target}' is prohibited"
            if ".." in norm.split("/"):
                return False, f"Path traversal in git add target '{target}' is prohibited"
            if is_sensitive_path(target):
                return False, f"Target '{target}' is a sensitive file and cannot be added"
            is_abs = os.path.isabs(target) or norm.startswith("/") or bool(re.match(r"^[a-zA-Z]:[\\/]", target))
            if workspace_boundary is not None:
                if is_abs:
                    canon_target = canonicalize_path(target)
                else:
                    base_dir = working_directory if working_directory is not None else workspace_boundary
                    canon_target = canonicalize_path(os.path.join(str(base_dir), target))
                if not is_path_inside_workspace(canon_target, workspace_boundary):
                    return False, f"git add target '{target}' escapes workspace boundary '{workspace_boundary}'"
            else:
                if is_abs:
                    return False, f"Absolute path '{target}' in git add is prohibited without explicit workspace boundary"

    elif subcmd == "commit":
        for i, arg in enumerate(tokens[2:], start=2):
            if arg in ("-e", "--edit"):
                return False, f"Interactive editor option '{arg}' in git commit is prohibited"
            if arg in ("-p", "--patch"):
                return False, f"Interactive patch option '{arg}' in git commit is prohibited"
            if arg in ("-S", "--gpg-sign") or arg.startswith("--gpg-sign="):
                return False, f"GPG signing option '{arg}' in git commit is prohibited"
            if arg in ("-F", "--file") or arg.startswith("--file="):
                filepath = tokens[i + 1] if arg in ("-F", "--file") and i + 1 < len(tokens) else arg.split("=", 1)[1]
                norm = filepath.replace("\\", "/")
                if norm.startswith("//") or filepath.startswith("\\\\"):
                    return False, f"UNC path in git commit message file '{filepath}' is prohibited"
                if ".." in norm.split("/"):
                    return False, f"Path traversal in git commit message file '{filepath}' is prohibited"
                if is_sensitive_path(filepath):
                    return False, f"Commit message file '{filepath}' is a sensitive path and cannot be read"
                if workspace_boundary is not None:
                    is_abs = os.path.isabs(filepath) or norm.startswith("/") or bool(re.match(r"^[a-zA-Z]:[\\/]", filepath))
                    base_dir = working_directory if working_directory is not None else workspace_boundary
                    canon_f = canonicalize_path(filepath if is_abs else os.path.join(str(base_dir), filepath))
                    if not is_path_inside_workspace(canon_f, workspace_boundary):
                        return False, f"git commit message file '{filepath}' escapes workspace boundary"

    return True, "Git invocation is permitted"


def _parse_command_tokens(cmd_str: str) -> list[str]:
    """Parses a command string into tokens, preserving backslashes on Windows. Fails closed on syntax errors."""
    try:
        if os.name == "nt":
            raw_tokens = shlex.split(cmd_str, posix=False)
            tokens = []
            for t in raw_tokens:
                if (t.startswith('"') and t.endswith('"')) or (t.startswith("'") and t.endswith("'")):
                    tokens.append(t[1:-1] if len(t) >= 2 else t)
                else:
                    tokens.append(t)
            return tokens
        else:
            return shlex.split(cmd_str, posix=True)
    except Exception:
        return []


def is_command_permitted(
    command_str: str,
    allowed_commands: list[str] | None = None,
    workspace_boundary: str | Path | None = None,
    working_directory: str | Path | None = None,
) -> tuple[bool, str]:
    """Evaluates whether a shell command is explicitly allowed under conservative whitelist policy."""
    allowed = allowed_commands if allowed_commands is not None else DEFAULT_ALLOWED_COMMANDS
    cmd_clean = command_str.strip()

    if not cmd_clean:
        return False, "Empty command is not permitted"

    if "\x00" in cmd_clean:
        return False, "Null byte detected in command string"

    # 1. Check destructive blacklist patterns
    for pat in DESTRUCTIVE_COMMAND_PATTERNS:
        if re.search(pat, cmd_clean, re.IGNORECASE):
            return False, f"Command matches destructive pattern: {pat}"

    # 2. Check for dangerous chaining, redirection, or arbitrary subshells outside quotes
    if _has_unquoted_chaining_operators(cmd_clean):
        return False, "Command contains unquoted shell chaining or subshell operators"

    # 3. Parse argv tokens
    tokens = _parse_command_tokens(cmd_clean)
    if not tokens:
        return False, "Empty command is not permitted"

    base_exec = tokens[0].lower()
    base_stem = os.path.splitext(os.path.basename(base_exec))[0].lower()

    # 4. Prohibit shell wrappers
    if base_stem in DISALLOWED_SHELL_WRAPPERS or base_exec in DISALLOWED_SHELL_WRAPPERS:
        return False, f"Direct invocation of shell wrapper '{tokens[0]}' is prohibited"

    # 5. Prohibit network tools
    if base_stem in DISALLOWED_NETWORK_TOOLS or base_exec in DISALLOWED_NETWORK_TOOLS:
        return False, f"Network utility '{tokens[0]}' is prohibited"

    # 6. Prohibit direct package installation/publishing unless explicitly allowed (F-S02-P2-2)
    if base_stem in DISALLOWED_PACKAGE_MANAGERS and len(tokens) > 1:
        subcmd = tokens[1].lower()
        if subcmd in {"install", "publish", "upload", "add"}:
            return False, f"Package management command '{tokens[0]} {subcmd}' is prohibited"

    # 7. Match against explicit allowed whitelist
    matched_rule = None
    for rule in allowed:
        rule_clean = rule.strip()
        rule_tokens = _parse_command_tokens(rule_clean)
        if not rule_tokens:
            continue

        if len(tokens) >= len(rule_tokens):
            matches = True
            for idx, (t, rt) in enumerate(zip(tokens[:len(rule_tokens)], rule_tokens)):
                t_low = t.lower()
                rt_low = rt.lower()
                if idx == 0:
                    t_has_path = "/" in t or "\\" in t
                    rt_has_path = "/" in rt or "\\" in rt
                    if not rt_has_path and t_has_path:
                        # Path-qualified command cannot match a bare allowlist rule
                        matches = False
                        break
                    t_stem = os.path.splitext(os.path.basename(t_low))[0]
                    rt_stem = os.path.splitext(os.path.basename(rt_low))[0]
                    if t_low != rt_low and t_stem != rt_stem:
                        matches = False
                        break
                else:
                    if t_low != rt_low:
                        matches = False
                        break
            if matches:
                matched_rule = rule_clean
                break

    if not matched_rule:
        return False, f"Command '{cmd_clean}' is not in the explicit allowed whitelist"

    # 8. Special inspection for python interpreter execution (F-S2-P0-2, F-S02-P1-1, F-S032-CRIT-1, F-S032-CRIT-2)
    if base_stem in {"python", "python3"}:
        parsed = parse_python_invocation(tokens)
        if parsed.target_type == "empty":
            return False, parsed.error_message or "Interactive python shell execution is prohibited"

        if parsed.target_type == "stdin":
            return False, parsed.error_message or "Python execution from standard input (-) is prohibited"

        if parsed.target_type == "inline":
            return False, "Python inline command execution (-c) is strictly prohibited"

        if parsed.target_type == "error":
            return False, parsed.error_message or "Malformed Python invocation"

        if parsed.target_type == "module":
            mod_name = (parsed.target or "").lower()
            if not mod_name:
                return False, "Malformed python -m command without module name"
            if mod_name not in APPROVED_PYTHON_MODULES:
                return False, f"Python module '{mod_name}' is not in the approved module allowlist (allowed: {sorted(APPROVED_PYTHON_MODULES)})"

        elif parsed.target_type == "script":
            script_path = parsed.target
            if not script_path:
                return False, "Python invocation requires an approved module (-m pytest) or script path"

            script_norm = script_path.replace("\\", "/")
            if ".." in script_norm.split("/"):
                return False, f"Path traversal in script path '{script_path}' is prohibited"

            # Enforce workspace boundary on target script path (F-S02-P1-1, F-S032-CRIT-1)
            is_abs = os.path.isabs(script_path) or script_norm.startswith("/") or bool(re.match(r"^[a-zA-Z]:[\\/]", script_path))
            if workspace_boundary is not None:
                if is_abs:
                    canon_script = canonicalize_path(script_path)
                else:
                    base_dir = working_directory if working_directory is not None else workspace_boundary
                    canon_script = canonicalize_path(os.path.join(str(base_dir), script_path))

                if not is_path_inside_workspace(canon_script, workspace_boundary):
                    return False, f"Target script '{script_path}' escapes workspace boundary '{workspace_boundary}'"
            else:
                if is_abs:
                    return False, f"Absolute script path '{script_path}' is prohibited without explicit workspace boundary"

            # Check script extension (must be .py)
            if not script_norm.endswith(".py"):
                return False, f"Target script '{script_path}' must be a Python (.py) file"
        else:
            return False, f"Unrecognized Python invocation form: '{parsed.target_type}'"

    # 9. Special inspection for git execution
    if base_stem == "git":
        git_ok, git_reason = validate_git_invocation(
            tokens,
            workspace_boundary=workspace_boundary,
            working_directory=working_directory,
        )
        if not git_ok:
            return False, git_reason

    return True, f"Command matched allowed rule: '{matched_rule}'"
