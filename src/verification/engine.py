"""Independent verification engine enforcing execution isolation, command filtering, and immutable evidence capture."""

import asyncio
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import time
from typing import Any, Callable
from src.policies.confinement import (
    canonicalize_path,
    is_path_inside_workspace,
    is_command_permitted,
    _parse_command_tokens,
    parse_python_invocation,
    APPROVED_PYTHON_MODULES,
)
from src.verification.models import (
    VerificationSpec,
    VerificationResult,
    VerificationCommandResult,
    VerificationStatus,
    compute_evidence_hash,
    utc_now_iso,
)
from src.diagnostics.redaction import SecretRedactor

# Sensitive environment variable patterns to strip from verification subprocesses
SENSITIVE_ENV_PATTERNS = (
    "GEMINI_",
    "GOOGLE_",
    "AWS_",
    "AZURE_",
    "OPENAI_",
    "ANTHROPIC_",
    "CLAUDE_",
    "API_KEY",
    "SECRET",
    "TOKEN",
    "PASSWORD",
    "PASSWD",
    "CREDENTIAL",
    "SSH_",
    "AEO_AUTHORITY",
    "AEO_SECRET",
    "PRIVATE_KEY",
    "AUTH_KEY",
)
SENSITIVE_ENV_PREFIXES = SENSITIVE_ENV_PATTERNS


def sanitize_environment(extra_env: dict[str, str] | None = None) -> dict[str, str]:
    """Builds a sanitized environment dictionary stripping credentials and secret tokens."""
    clean_env: dict[str, str] = {}

    # Safe system variables to preserve
    safe_keys = {
        "PATH",
        "PATHEXT",
        "SYSTEMROOT",
        "WINDIR",
        "TEMP",
        "TMP",
        "USERPROFILE",
        "HOMEDRIVE",
        "HOMEPATH",
        "COMSPEC",
        "PYTHONPATH",
        "LANG",
        "LC_ALL",
    }

    for k, v in os.environ.items():
        k_upper = k.upper()
        # Security invariant: Never retain any key containing sensitive patterns, even if in safe_keys
        if any(pat in k_upper for pat in SENSITIVE_ENV_PATTERNS):
            continue
        if k in safe_keys or not any(k_upper.startswith(prefix) for prefix in SENSITIVE_ENV_PREFIXES):
            clean_env[k] = v

    if extra_env:
        for ek, ev in extra_env.items():
            ek_upper = ek.upper()
            if not any(pat in ek_upper for pat in SENSITIVE_ENV_PATTERNS):
                clean_env[ek] = ev

    return clean_env


def kill_process_tree(pid: int) -> None:
    """Terminates an entire process tree forcefully across platforms."""
    try:
        if platform.system() == "Windows":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        else:
            import signal
            os.killpg(os.getpgid(pid), signal.SIGKILL)
    except Exception:
        pass


class VerificationEngine:
    """Independent verification engine that executes verification suites in isolated subprocesses."""

    def __init__(self, default_workspace_boundary: str | None = None):
        self.default_workspace_boundary = default_workspace_boundary

    async def run_command_isolated(
        self,
        command_str: str,
        working_directory: str,
        workspace_boundary: str,
        allowed_commands: tuple[str, ...],
        timeout_seconds: float = 60.0,
        max_output_bytes: int = 512 * 1024,
        extra_env: dict[str, str] | None = None,
        stream_callback: Callable[[str, str], None] | None = None,
    ) -> VerificationCommandResult:
        """Runs a single verification command within strict boundaries and captures raw evidence."""
        start_time_iso = utc_now_iso()
        start_t = time.time()
        working_dir_canon = canonicalize_path(working_directory)

        # 1. Verify working directory confinement
        if not is_path_inside_workspace(working_dir_canon, workspace_boundary):
            end_time_iso = utc_now_iso()
            return VerificationCommandResult(
                command=command_str,
                working_directory=working_dir_canon,
                start_time=start_time_iso,
                end_time=end_time_iso,
                duration_seconds=time.time() - start_t,
                exit_code=-1,
                stdout="",
                stderr="Working directory escapes canonical workspace boundary",
                timed_out=False,
                status=VerificationStatus.BLOCKED,
                error_message=f"Working directory '{working_directory}' is outside workspace '{workspace_boundary}'",
            )

        # 2. Verify command allowlist
        permitted, reason = is_command_permitted(
            command_str,
            allowed_commands=list(allowed_commands),
            workspace_boundary=workspace_boundary,
            working_directory=working_dir_canon,
        )
        if not permitted:
            end_time_iso = utc_now_iso()
            return VerificationCommandResult(
                command=command_str,
                working_directory=working_dir_canon,
                start_time=start_time_iso,
                end_time=end_time_iso,
                duration_seconds=time.time() - start_t,
                exit_code=-1,
                stdout="",
                stderr=f"Command blocked by verification security policy: {reason}",
                timed_out=False,
                status=VerificationStatus.BLOCKED,
                error_message=reason,
            )

        # 3. Prepare sanitized environment
        env = sanitize_environment(extra_env)
        existing_ppath = env.get("PYTHONPATH", "")
        if working_dir_canon not in existing_ppath.split(os.pathsep):
            env["PYTHONPATH"] = (
                f"{working_dir_canon}{os.pathsep}{existing_ppath}"
                if existing_ppath
                else working_dir_canon
            )

        # 4. Parse command into direct argv (no shell invocation, unified tokenization)
        argv = _parse_command_tokens(command_str)
        if not argv:
            end_time_iso = utc_now_iso()
            return VerificationCommandResult(
                command=command_str,
                working_directory=working_dir_canon,
                start_time=start_time_iso,
                end_time=end_time_iso,
                duration_seconds=time.time() - start_t,
                exit_code=-1,
                stdout="",
                stderr="Empty or malformed command argv",
                timed_out=False,
                status=VerificationStatus.BLOCKED,
                error_message="Empty or malformed command argv",
            )

        # Resolve binary path
        executable = argv[0]
        base_exec_stem = os.path.splitext(os.path.basename(executable))[0].lower()
        if base_exec_stem in ("python", "python3"):
            executable = sys.executable
            # Defense-in-depth: Verify invocation target boundary immediately before process creation
            parsed = parse_python_invocation(argv)
            if parsed.target_type == "script":
                script_arg = parsed.target
                if not script_arg:
                    end_time_iso = utc_now_iso()
                    return VerificationCommandResult(
                        command=command_str,
                        working_directory=working_dir_canon,
                        start_time=start_time_iso,
                        end_time=end_time_iso,
                        duration_seconds=time.time() - start_t,
                        exit_code=-1,
                        stdout="",
                        stderr="Missing script target in Python invocation",
                        timed_out=False,
                        status=VerificationStatus.BLOCKED,
                        error_message="Missing script target in Python invocation",
                    )
                is_abs = os.path.isabs(script_arg) or script_arg.replace("\\", "/").startswith("/") or bool(re.match(r"^[a-zA-Z]:[\\/]", script_arg))
                if is_abs:
                    script_canon = canonicalize_path(script_arg)
                else:
                    script_canon = canonicalize_path(os.path.join(working_dir_canon, script_arg))

                if not is_path_inside_workspace(script_canon, workspace_boundary):
                    end_time_iso = utc_now_iso()
                    return VerificationCommandResult(
                        command=command_str,
                        working_directory=working_dir_canon,
                        start_time=start_time_iso,
                        end_time=end_time_iso,
                        duration_seconds=time.time() - start_t,
                        exit_code=-1,
                        stdout="",
                        stderr=f"Target script '{script_arg}' escapes workspace boundary '{workspace_boundary}'",
                        timed_out=False,
                        status=VerificationStatus.BLOCKED,
                        error_message=f"Target script '{script_arg}' escapes workspace boundary",
                    )
            elif parsed.target_type == "module":
                mod_name = (parsed.target or "").lower()
                if not mod_name or mod_name not in APPROVED_PYTHON_MODULES:
                    end_time_iso = utc_now_iso()
                    err = f"Python module '{mod_name}' is not in approved allowlist"
                    return VerificationCommandResult(
                        command=command_str,
                        working_directory=working_dir_canon,
                        start_time=start_time_iso,
                        end_time=end_time_iso,
                        duration_seconds=time.time() - start_t,
                        exit_code=-1,
                        stdout="",
                        stderr=err,
                        timed_out=False,
                        status=VerificationStatus.BLOCKED,
                        error_message=err,
                    )
            elif parsed.target_type in ("inline", "stdin", "empty", "error"):
                end_time_iso = utc_now_iso()
                err = parsed.error_message or f"Prohibited Python invocation form: '{parsed.target_type}'"
                return VerificationCommandResult(
                    command=command_str,
                    working_directory=working_dir_canon,
                    start_time=start_time_iso,
                    end_time=end_time_iso,
                    duration_seconds=time.time() - start_t,
                    exit_code=-1,
                    stdout="",
                    stderr=err,
                    timed_out=False,
                    status=VerificationStatus.BLOCKED,
                    error_message=err,
                )
            else:
                end_time_iso = utc_now_iso()
                err = f"Unrecognized Python invocation form: '{parsed.target_type}'"
                return VerificationCommandResult(
                    command=command_str,
                    working_directory=working_dir_canon,
                    start_time=start_time_iso,
                    end_time=end_time_iso,
                    duration_seconds=time.time() - start_t,
                    exit_code=-1,
                    stdout="",
                    stderr=err,
                    timed_out=False,
                    status=VerificationStatus.BLOCKED,
                    error_message=err,
                )
        else:
            executable = shutil.which(executable) or executable

        # 5. Execute subprocess directly without shell
        if stream_callback is not None:
            try:
                stream_callback("input", f"$ {command_str}")
            except Exception:
                pass
        process = None
        job = None
        try:
            process = await asyncio.create_subprocess_exec(
                executable,
                *argv[1:],
                cwd=working_dir_canon,
                env=env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )

            if sys.platform == "win32" and process and process.pid:
                from src.policies.job_object import WindowsJobObject
                try:
                    job = WindowsJobObject(kill_on_close=True)
                    job.assign_pid(process.pid)
                except Exception:
                    pass

            try:
                if stream_callback is not None:
                    out_buf = bytearray()
                    err_buf = bytearray()

                    async def _drain_stream(reader: asyncio.StreamReader | None, stream_name: str, buf: bytearray) -> None:
                        if reader is None:
                            return
                        while True:
                            line = await reader.readline()
                            if not line:
                                break
                            if len(buf) < max_output_bytes:
                                buf.extend(line[: max(0, max_output_bytes - len(buf))])
                            decoded = line.decode("utf-8", errors="replace").rstrip("\r\n")
                            if decoded:
                                try:
                                    stream_callback(stream_name, SecretRedactor.redact(decoded))
                                except Exception:
                                    pass

                    await asyncio.wait_for(
                        asyncio.gather(
                            _drain_stream(process.stdout, "stdout", out_buf),
                            _drain_stream(process.stderr, "stderr", err_buf),
                            process.wait(),
                        ),
                        timeout=timeout_seconds,
                    )
                    stdout_bytes = bytes(out_buf)
                    stderr_bytes = bytes(err_buf)
                else:
                    stdout_bytes, stderr_bytes = await asyncio.wait_for(
                        process.communicate(),
                        timeout=timeout_seconds,
                    )
                timed_out = False
            except asyncio.TimeoutError:
                timed_out = True
                if process and process.pid:
                    kill_process_tree(process.pid)
                if process is not None:
                    try:
                        if process.returncode is None:
                            await asyncio.wait_for(process.wait(), timeout=2.0)
                    except Exception:
                        pass
                    tr = getattr(process, "_transport", None)
                    if tr is not None:
                        try:
                            tr.close()
                        except Exception:
                            pass
                stdout_bytes = b""
                stderr_bytes = f"Command timed out after {timeout_seconds} seconds".encode("utf-8")

            duration = time.time() - start_t
            end_time_iso = utc_now_iso()

            # Bounded output truncation
            stdout_str = stdout_bytes.decode("utf-8", errors="replace")
            stderr_str = stderr_bytes.decode("utf-8", errors="replace")

            if len(stdout_str.encode("utf-8")) > max_output_bytes:
                stdout_str = stdout_str[: max_output_bytes // 2] + "\n[TRUNCATED: max stdout limit reached]"
            if len(stderr_str.encode("utf-8")) > max_output_bytes:
                stderr_str = stderr_str[: max_output_bytes // 2] + "\n[TRUNCATED: max stderr limit reached]"

            # Deterministic secret redaction
            stdout_str = SecretRedactor.redact(stdout_str)
            stderr_str = SecretRedactor.redact(stderr_str)

            exit_code = process.returncode if process.returncode is not None else (-1 if timed_out else 0)

            if timed_out:
                cmd_status = VerificationStatus.TIMEOUT
            elif exit_code == 0:
                cmd_status = VerificationStatus.PASS
            else:
                cmd_status = VerificationStatus.FAIL

            return VerificationCommandResult(
                command=command_str,
                working_directory=working_dir_canon,
                start_time=start_time_iso,
                end_time=end_time_iso,
                duration_seconds=duration,
                exit_code=exit_code,
                stdout=stdout_str,
                stderr=stderr_str,
                timed_out=timed_out,
                status=cmd_status,
                error_message=stderr_str if cmd_status != VerificationStatus.PASS else None,
            )

        except Exception as e:
            if process and process.pid:
                kill_process_tree(process.pid)
            end_time_iso = utc_now_iso()
            redacted_err = SecretRedactor.redact(str(e))
            return VerificationCommandResult(
                command=command_str,
                working_directory=working_dir_canon,
                start_time=start_time_iso,
                end_time=end_time_iso,
                duration_seconds=time.time() - start_t,
                exit_code=-1,
                stdout="",
                stderr=redacted_err,
                timed_out=False,
                status=VerificationStatus.ERROR,
                error_message=redacted_err,
            )
        finally:
            if job:
                try:
                    job.close()
                except Exception:
                    pass

    async def execute_command(
        self,
        command_str: str,
        working_directory: str,
        workspace_boundary: str,
        allowed_commands: tuple[str, ...] = ("pytest", "python", "python -m pytest", "ruff", "black"),
        timeout_seconds: float = 60.0,
        max_output_bytes: int = 512 * 1024,
        extra_env: dict[str, str] | None = None,
    ) -> VerificationCommandResult:
        """Executes a single verification command in isolated subprocess."""
        return await self.run_command_isolated(
            command_str=command_str,
            working_directory=working_directory,
            workspace_boundary=workspace_boundary,
            allowed_commands=allowed_commands,
            timeout_seconds=timeout_seconds,
            max_output_bytes=max_output_bytes,
            extra_env=extra_env,
        )

    async def execute_verification(
        self,
        task_id: str,
        spec: VerificationSpec,
        workspace_boundary: str | None = None,
        run_id: str | None = None,
        container_runner: Any | None = None,
        stream_callback: Callable[[str, str], None] | None = None,
    ) -> VerificationResult:
        """Executes an immutable declarative verification specification."""
        boundary = workspace_boundary or self.default_workspace_boundary or spec.working_directory
        working_dir = spec.working_directory
        if not os.path.isabs(working_dir):
            working_dir = os.path.join(boundary, working_dir)

        command_results: list[VerificationCommandResult] = []
        overall_status = VerificationStatus.PASS

        for cmd in spec.commands:
            if container_runner is not None:
                if stream_callback is not None:
                    try:
                        stream_callback("input", f"$ {cmd}")
                    except Exception:
                        pass
                res = await container_runner.execute_verification_command(
                    command_str=cmd,
                    workspace_boundary=boundary,
                    allowed_commands=spec.allowed_commands,
                    timeout_seconds=spec.timeout_seconds,
                    max_output_bytes=spec.max_output_bytes,
                )
                if stream_callback is not None:
                    if res.stdout:
                        for ln in res.stdout.splitlines():
                            stream_callback("stdout", SecretRedactor.redact(ln))
                    if res.stderr:
                        for ln in res.stderr.splitlines():
                            stream_callback("stderr", SecretRedactor.redact(ln))
            else:
                res = await self.run_command_isolated(
                    command_str=cmd,
                    working_directory=working_dir,
                    workspace_boundary=boundary,
                    allowed_commands=spec.allowed_commands,
                    timeout_seconds=spec.timeout_seconds,
                    max_output_bytes=spec.max_output_bytes,
                    extra_env=spec.env_vars,
                    stream_callback=stream_callback,
                )
            command_results.append(res)

            if res.status != VerificationStatus.PASS:
                # First non-pass status determines overall status priority
                if overall_status == VerificationStatus.PASS:
                    overall_status = res.status
                elif res.status in (VerificationStatus.TIMEOUT, VerificationStatus.ERROR, VerificationStatus.BLOCKED):
                    overall_status = res.status

        evidence_hash = compute_evidence_hash(command_results)
        passed = (overall_status == VerificationStatus.PASS)

        summary = (
            f"Verification '{spec.name}' passed ({len(command_results)} commands passed)"
            if passed
            else f"Verification '{spec.name}' failed with status {overall_status.value}"
        )

        return VerificationResult(
            task_id=task_id,
            run_id=run_id,
            passed=passed,
            status=overall_status,
            command_results=tuple(command_results),
            summary=summary,
            evidence_hash=evidence_hash,
            created_at=utc_now_iso(),
            metadata={"spec_name": spec.name, "commands_count": len(spec.commands)},
        )
