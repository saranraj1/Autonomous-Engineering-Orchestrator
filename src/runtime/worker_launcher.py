"""Option B Isolated Worker Launcher executing task processes under dedicated OS user token."""

from __future__ import annotations

import asyncio
import ctypes
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from typing import Optional, List, Dict, Any

from src.policies.credentials import (
    load_protected_credential,
    wipe_buffer,
)
from src.policies.job_object import WindowsJobObject
from src.verification.engine import sanitize_environment, kill_process_tree


@dataclass
class WorkerExecutionResult:
    command: str
    exit_code: int
    stdout: str
    stderr: str
    mode: str  # "OS_ISOLATED_OPTION_B" or "IN_SESSION_OPTION_A_FALLBACK"
    duration_seconds: float
    error_message: Optional[str] = None


def get_hardened_worker_env(
    worktree_path: str,
    extra_env: dict[str, str] | None = None,
) -> dict[str, str]:
    """Constructs a strictly sanitized, minimal environment block for worker execution.

    Invariants:
    1. Only whitelisted system OS variables are preserved (SYSTEMROOT, WINDIR, COMSPEC, PATHEXT).
    2. PATH is constructed strictly from trusted system directories and Python/Git paths.
       Untrusted user AppData and current working directory are excluded.
    3. Python environment variables (PYTHONPATH, PYTHONSTARTUP, PYTHONHOME) are purged.
       PYTHONNOUSERSITE=1, PYTHONDONTWRITEBYTECODE=1, and PYTHONUNBUFFERED=1 are enforced.
    4. Git global and system configs are redirected to NUL / devnull.
       GIT_CONFIG_NOSYSTEM=1, GIT_TERMINAL_PROMPT=0, GIT_SSH_COMMAND=false are enforced.
    5. Temporary directories and cache directories are redirected to task-specific subdirectories
       within the worktree (.tmp, .cache/pip, .cache/pycache).
    6. All orchestrator secrets, authority keys, and cloud API tokens are purged.
    """
    clean_env: dict[str, str] = {}

    # 1. System core variables
    system_keys = {
        "SYSTEMROOT",
        "SYSTEMDRIVE",
        "WINDIR",
        "COMSPEC",
        "PATHEXT",
        "NUMBER_OF_PROCESSORS",
        "PROCESSOR_ARCHITECTURE",
        "OS",
    }
    for k in system_keys:
        val = os.environ.get(k)
        if val is not None:
            clean_env[k] = val

    # 2. Trusted PATH construction
    system_root = os.environ.get("SystemRoot", r"C:\Windows")
    trusted_dirs = [
        os.path.join(system_root, "System32"),
        system_root,
        os.path.join(system_root, "System32", "Wbem"),
        os.path.join(system_root, "System32", "WindowsPowerShell", "v1.0"),
    ]
    # Add directory of trusted Python interpreter
    py_dir = os.path.dirname(sys.executable)
    if py_dir and os.path.isdir(py_dir):
        trusted_dirs.append(py_dir)
        scripts_dir = os.path.join(py_dir, "Scripts")
        if os.path.isdir(scripts_dir):
            trusted_dirs.append(scripts_dir)

    # Add directory of Git executable if found
    git_bin = shutil.which("git")
    if git_bin:
        git_dir = os.path.dirname(git_bin)
        if git_dir and os.path.isdir(git_dir):
            trusted_dirs.append(git_dir)

    clean_env["PATH"] = os.pathsep.join(d for d in trusted_dirs if os.path.isdir(d))

    # 3. Python hardening
    clean_env["PYTHONNOUSERSITE"] = "1"
    clean_env["PYTHONDONTWRITEBYTECODE"] = "1"
    clean_env["PYTHONUNBUFFERED"] = "1"

    # 4. Git configuration hardening
    clean_env["GIT_CONFIG_GLOBAL"] = os.devnull
    clean_env["GIT_CONFIG_NOSYSTEM"] = "1"
    clean_env["GIT_CONFIG_SYSTEM"] = os.devnull
    clean_env["GIT_TERMINAL_PROMPT"] = "0"
    clean_env["GIT_ASKPASS"] = "echo"
    clean_env["GIT_SSH_COMMAND"] = "false"
    clean_env["GIT_ALLOW_PROTOCOL"] = "file"
    clean_env["GIT_PAGER"] = "cat"
    clean_env["GIT_EDITOR"] = "true"
    clean_env["GIT_CONFIG_PARAMETERS"] = (
        "'core.hooksPath=/dev/null' "
        "'core.fsmonitor=false' "
        "'credential.helper=' "
        "'commit.gpgsign=false'"
    )

    # 5. Task-specific TEMP and Cache redirection for supported tool ecosystem
    task_tmp = os.path.join(os.path.abspath(worktree_path), ".tmp")
    os.makedirs(task_tmp, exist_ok=True)
    clean_env["TEMP"] = task_tmp
    clean_env["TMP"] = task_tmp

    task_cache = os.path.join(os.path.abspath(worktree_path), ".cache")
    pip_cache = os.path.join(task_cache, "pip")
    pycache_dir = os.path.join(task_cache, "pycache")
    npm_cache = os.path.join(task_cache, "npm")
    yarn_cache = os.path.join(task_cache, "yarn")
    ccache_dir = os.path.join(task_cache, "ccache")
    cargo_home = os.path.join(os.path.abspath(worktree_path), ".cargo")

    os.makedirs(pip_cache, exist_ok=True)
    os.makedirs(pycache_dir, exist_ok=True)
    os.makedirs(npm_cache, exist_ok=True)
    os.makedirs(yarn_cache, exist_ok=True)
    os.makedirs(ccache_dir, exist_ok=True)
    os.makedirs(cargo_home, exist_ok=True)

    clean_env["PIP_CACHE_DIR"] = pip_cache
    clean_env["PYTHONPYCACHEPREFIX"] = pycache_dir
    clean_env["npm_config_cache"] = npm_cache
    clean_env["YARN_CACHE_FOLDER"] = yarn_cache
    clean_env["CARGO_HOME"] = cargo_home
    clean_env["CCACHE_DIR"] = ccache_dir

    # 6. Apply caller extras (if not secret)
    if extra_env:
        for k, v in extra_env.items():
            k_upper = k.upper()
            if not any(pat in k_upper for pat in ("SECRET", "TOKEN", "KEY", "PASSWORD", "CREDENTIAL", "AUTH")):
                clean_env[k] = v

    return clean_env


def resolve_and_harden_command(
    cmd_args: list[str],
    worktree_path: str,
) -> list[str]:
    """Validates and hardens interpreter command-line invocations against evasion.

    Invariants:
    1. Resolves executable canonical path to prevent Trojan binaries inside worktree.
    2. Rejects any interpreter located inside the untrusted worktree.
    3. Injects -s -E for python, python3, py.exe, and version-selected py commands.
    4. Rewrites Python script entrypoints (pytest, pip, etc.) to use trusted sys.executable with -s -E.
    """
    if not cmd_args:
        return []

    cmd_to_run = list(cmd_args)
    exe_name = cmd_to_run[0]
    base_exe = os.path.basename(exe_name).lower()
    worktree_abs = os.path.abspath(worktree_path)

    # 1. Check if executable resolves inside untrusted worktree
    resolved_path = shutil.which(exe_name) or (exe_name if os.path.isabs(exe_name) else None)
    if resolved_path:
        resolved_abs = os.path.abspath(resolved_path)
        try:
            rel = os.path.relpath(resolved_abs, worktree_abs)
            if not rel.startswith("..") and not os.path.isabs(rel):
                raise PermissionError(
                    f"Security violation: execution of untrusted executable inside worktree "
                    f"('{resolved_abs}') is strictly rejected."
                )
        except ValueError:
            pass

    # 2. Python / py.exe hardening
    is_python = (
        base_exe in ("python.exe", "python", "pythonw.exe", "python3.exe", "python3")
        or bool(re.match(r"^python\d+(\.\d+)?(\.exe)?$", base_exe))
    )
    if is_python:
        executable = sys.executable
        actual_args = list(cmd_to_run[1:])
        injected = []
        if "-s" not in actual_args:
            injected.append("-s")
        if "-E" not in actual_args:
            injected.append("-E")
        return [executable] + injected + actual_args

    if base_exe in ("py.exe", "py"):
        # Windows Python Launcher: check for version flag (e.g. -3, -3.11)
        actual_args = list(cmd_to_run[1:])
        version_flag = []
        rest_args = []
        for i, a in enumerate(actual_args):
            if a.startswith("-") and any(c.isdigit() for c in a):
                version_flag = [a]
                rest_args = actual_args[:i] + actual_args[i+1:]
                break
        else:
            rest_args = actual_args

        injected = []
        if "-s" not in rest_args:
            injected.append("-s")
        if "-E" not in rest_args:
            injected.append("-E")
        return [exe_name] + version_flag + injected + rest_args

    # 3. Git hardening: ensure hooks and background monitors are disabled
    if base_exe in ("git.exe", "git"):
        git_args = list(cmd_to_run[1:])
        has_hooks = any("core.hooksPath" in a for a in git_args)
        injected = []
        if not has_hooks:
            injected.extend(["-c", "core.hooksPath=NUL", "-c", "core.fsmonitor=false"])
        return [cmd_to_run[0]] + injected + git_args

    # 4. Known python tool wrappers (pytest, pip, mypy, flake8, black, ruff, coverage)
    known_wrappers = ("pytest", "pip", "flake8", "mypy", "black", "ruff", "coverage")
    for w in known_wrappers:
        if base_exe in (f"{w}.exe", w):
            return [sys.executable, "-s", "-E", "-m", w] + list(cmd_to_run[1:])

    return cmd_to_run


def sanitize_task_boundary(
    worker_user: str,
    worktree_path: str,
    job_object: WindowsJobObject | None = None,
) -> tuple[bool, str]:
    """Deterministically sanitizes task boundary before allowing next task execution.

    Invariants:
    1. If job_object is provided, verifies handle validity and terminates all active processes.
    2. Double-checks active process count with delay to prevent drainage races.
    3. Cleans task-specific temporary directory (.tmp).
    4. Cleans task-specific cache directory (.cache).
    5. Cleans task-specific cargo directory (.cargo) if present.
    6. Fails closed if verification fails.
    """
    try:
        # 1. Job Object process verification & deterministic drainage
        if job_object:
            if not job_object.is_supported or not job_object._handle:
                return False, "Cannot verify task boundary: Job Object handle is invalid or closed"
            try:
                # Force termination of all member processes
                job_object.terminate(exit_code=1)
                time.sleep(0.05)
                count1 = job_object.get_active_process_count()
                if count1 > 0:
                    return False, f"Residual worker processes detected in Job Object after termination ({count1} active)"
                time.sleep(0.05)
                count2 = job_object.get_active_process_count()
                if count2 > 0:
                    return False, f"Process count race detected: active processes re-emerged ({count2} active)"
            except Exception as e:
                return False, f"Error inspecting Job Object active processes: {e}"

        # 2. Clean task temporary directory
        task_tmp = os.path.join(os.path.abspath(worktree_path), ".tmp")
        if os.path.exists(task_tmp):
            try:
                shutil.rmtree(task_tmp, ignore_errors=False)
            except Exception as e:
                return False, f"Failed to clean task temporary directory '{task_tmp}': {e}"

        # 3. Clean task cache directory
        task_cache = os.path.join(os.path.abspath(worktree_path), ".cache")
        if os.path.exists(task_cache):
            try:
                shutil.rmtree(task_cache, ignore_errors=False)
            except Exception as e:
                return False, f"Failed to clean task cache directory '{task_cache}': {e}"

        # 4. Clean task cargo directory if present
        task_cargo = os.path.join(os.path.abspath(worktree_path), ".cargo")
        if os.path.exists(task_cargo):
            try:
                shutil.rmtree(task_cargo, ignore_errors=False)
            except Exception as e:
                return False, f"Failed to clean task cargo directory '{task_cargo}': {e}"

        return True, "Task boundary sanitization completed successfully"
    except Exception as e:
        return False, f"Exception during task boundary sanitization: {e}"


class IsolatedWorkerLauncher:
    """Manages task execution under the dedicated aeo-worker local OS account or Option A fallback."""

    def __init__(
        self,
        repo_root: str,
        worker_user: str = "aeo-worker",
        credential_path: str | None = None,
    ):
        self.repo_root = os.path.abspath(repo_root)
        self.worker_user = worker_user
        self.credential_path = credential_path or os.path.join(
            self.repo_root, ".git", "info", ".aeo_worker.cred"
        )
        self._is_windows = (sys.platform == "win32")

    def is_option_b_configured(self) -> bool:
        """Determines if Option B is fully provisioned on the host."""
        if not self._is_windows:
            return False

        # 1. Credential file must exist
        if not os.path.exists(self.credential_path):
            return False

        # 2. Check if worker account exists in local SAM
        try:
            res = subprocess.run(
                ["net", "user", self.worker_user],
                capture_output=True,
                text=True,
                check=False,
            )
            if res.returncode != 0:
                return False
        except Exception:
            return False

        return True

    def get_active_mode(self) -> str:
        """Returns the active isolation mode string."""
        if self.is_option_b_configured():
            return "OS_ISOLATED_OPTION_B"
        return "IN_SESSION_OPTION_A_FALLBACK"

    async def execute_command(
        self,
        cmd_args: List[str],
        worktree_path: str,
        timeout: float = 30.0,
    ) -> WorkerExecutionResult:
        """Executes a command inside the designated worktree using Option B or Option A fallback."""
        if self.is_option_b_configured():
            return await self._execute_option_b(cmd_args, worktree_path, timeout)
        else:
            return await self._execute_option_a_fallback(cmd_args, worktree_path, timeout)

    async def _execute_option_a_fallback(
        self,
        cmd_args: List[str],
        worktree_path: str,
        timeout: float,
    ) -> WorkerExecutionResult:
        """Option A fallback: executes in-session with sanitized env and Windows Job Object."""
        start_t = time.time()
        env = get_hardened_worker_env(worktree_path)
        cmd_str = " ".join(cmd_args)
        job = None
        proc = None
        try:
            cmd_hardened = resolve_and_harden_command(cmd_args, worktree_path)
            executable = cmd_hardened[0]
            actual_args = list(cmd_hardened[1:])

            proc = await asyncio.create_subprocess_exec(
                executable,
                *actual_args,
                cwd=worktree_path,
                env=env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )

            if self._is_windows and proc.pid:
                try:
                    job = WindowsJobObject(kill_on_close=True)
                    job.assign_pid(proc.pid)
                except Exception:
                    pass

            stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=timeout)
            duration = time.time() - start_t
            return WorkerExecutionResult(
                command=cmd_str,
                exit_code=proc.returncode if proc.returncode is not None else 0,
                stdout=stdout_b.decode("utf-8", errors="replace"),
                stderr=stderr_b.decode("utf-8", errors="replace"),
                mode="IN_SESSION_OPTION_A_FALLBACK",
                duration_seconds=duration,
            )
        except asyncio.TimeoutError:
            if proc and proc.pid:
                kill_process_tree(proc.pid)
            return WorkerExecutionResult(
                command=cmd_str,
                exit_code=-1,
                stdout="",
                stderr=f"Command timed out after {timeout}s",
                mode="IN_SESSION_OPTION_A_FALLBACK",
                duration_seconds=time.time() - start_t,
                error_message=f"Timeout after {timeout}s",
            )
        except Exception as e:
            if proc and proc.pid:
                kill_process_tree(proc.pid)
            return WorkerExecutionResult(
                command=cmd_str,
                exit_code=-1,
                stdout="",
                stderr=str(e),
                mode="IN_SESSION_OPTION_A_FALLBACK",
                duration_seconds=time.time() - start_t,
                error_message=str(e),
            )
        finally:
            if job:
                job.close()

    def _ensure_seclogon_service_running(self) -> tuple[bool, str]:
        """Checks if Secondary Logon (seclogon) service is running; starts on-demand if stopped."""
        if not self._is_windows:
            return False, "Not Windows platform"
        try:
            query = subprocess.run(
                ["sc.exe", "query", "seclogon"],
                capture_output=True,
                text=True,
                check=False,
            )
            if "RUNNING" in query.stdout:
                return True, "Running"

            # Service is stopped. Attempt on-demand start (standard users have SERVICE_START permission)
            start_res = subprocess.run(
                ["net", "start", "seclogon"],
                capture_output=True,
                text=True,
                check=False,
            )
            if (
                start_res.returncode == 0
                or "already been started" in start_res.stdout
                or "already been started" in start_res.stderr
            ):
                return True, "Started on demand"
            return False, f"Failed to start seclogon service: {start_res.stderr or start_res.stdout}"
        except Exception as e:
            return False, str(e)

    async def _execute_option_b(
        self,
        cmd_args: List[str],
        worktree_path: str,
        timeout: float,
    ) -> WorkerExecutionResult:
        """Option B: executes under dedicated aeo-worker local OS token via CreateProcessWithLogonW."""
        start_t = time.time()
        cmd_str = " ".join(cmd_args)

        # 0. Check that Secondary Logon (seclogon) is running before invoking CreateProcessWithLogonW
        ok_sec, sec_msg = self._ensure_seclogon_service_running()
        if not ok_sec:
            err_msg = (
                f"Option B execution error: Secondary Logon service ('seclogon') is required for "
                f"CreateProcessWithLogonW but is not running ({sec_msg})."
            )
            return WorkerExecutionResult(
                command=cmd_str,
                exit_code=-1,
                stdout="",
                stderr=err_msg,
                mode="OS_ISOLATED_OPTION_B",
                duration_seconds=time.time() - start_t,
                error_message=err_msg,
            )

        from ctypes import wintypes
        kernel32 = ctypes.windll.kernel32
        advapi32 = ctypes.windll.advapi32

        pwd_buf: bytearray | None = None
        pwd_wchar: ctypes.Array | None = None

        try:
            # 1. Decrypt credential into mutable bytearray and convert directly to wchar buffer
            # Avoids immutable Python str / bytes allocations in Python heap
            pwd_buf = load_protected_credential(self.credential_path)
            data_len = len(pwd_buf)
            if data_len == 0:
                raise ValueError("Protected credential is empty (0 bytes)")

            CP_UTF8 = 65001
            c_char_arr = (ctypes.c_char * data_len).from_buffer(pwd_buf)

            # First pass: calculate required wide-character count
            n_chars = kernel32.MultiByteToWideChar(CP_UTF8, 0, c_char_arr, data_len, None, 0)
            if n_chars <= 0:
                win_err = kernel32.GetLastError()
                raise ctypes.WinError(win_err)

            # Allocate wide-character buffer with space for null terminator
            pwd_wchar = ctypes.create_unicode_buffer(n_chars + 1)

            # Second pass: perform conversion
            converted = kernel32.MultiByteToWideChar(CP_UTF8, 0, c_char_arr, data_len, pwd_wchar, n_chars)
            if converted <= 0:
                win_err = kernel32.GetLastError()
                raise ctypes.WinError(win_err)

            # Explicitly enforce null terminator
            pwd_wchar[n_chars] = '\0'

            # 2. Setup stdout/stderr redirection files inside the worktree
            log_id = f"_task_{int(time.time() * 1000)}"
            stdout_file = os.path.join(worktree_path, f"{log_id}.out")
            stderr_file = os.path.join(worktree_path, f"{log_id}.err")

            # Build redirection shell command with hardened environment & task-specific caches
            cmd_to_run = resolve_and_harden_command(cmd_args, worktree_path)
            inner_cmd = subprocess.list2cmdline(cmd_to_run)
            task_tmp = os.path.join(os.path.abspath(worktree_path), ".tmp")
            task_cache = os.path.join(os.path.abspath(worktree_path), ".cache")
            pip_cache = os.path.join(task_cache, "pip")
            pycache_dir = os.path.join(task_cache, "pycache")
            npm_cache = os.path.join(task_cache, "npm")
            yarn_cache = os.path.join(task_cache, "yarn")
            cargo_home = os.path.join(os.path.abspath(worktree_path), ".cargo")
            ccache_dir = os.path.join(task_cache, "ccache")

            os.makedirs(task_tmp, exist_ok=True)
            os.makedirs(pip_cache, exist_ok=True)
            os.makedirs(pycache_dir, exist_ok=True)
            os.makedirs(npm_cache, exist_ok=True)
            os.makedirs(yarn_cache, exist_ok=True)
            os.makedirs(cargo_home, exist_ok=True)
            os.makedirs(ccache_dir, exist_ok=True)

            env_prefix = (
                f'set GIT_CONFIG_GLOBAL=nul&& '
                f'set GIT_CONFIG_NOSYSTEM=1&& '
                f'set GIT_CONFIG_SYSTEM=nul&& '
                f'set GIT_CONFIG_PARAMETERS=\'core.hooksPath=NUL\' \'core.fsmonitor=false\' \'credential.helper=\' \'commit.gpgsign=false\'&& '
                f'set PYTHONNOUSERSITE=1&& '
                f'set PYTHONDONTWRITEBYTECODE=1&& '
                f'set TEMP={task_tmp}&& '
                f'set TMP={task_tmp}&& '
                f'set PIP_CACHE_DIR={pip_cache}&& '
                f'set PYTHONPYCACHEPREFIX={pycache_dir}&& '
                f'set npm_config_cache={npm_cache}&& '
                f'set YARN_CACHE_FOLDER={yarn_cache}&& '
                f'set CARGO_HOME={cargo_home}&& '
                f'set CCACHE_DIR={ccache_dir}&& '
            )
            full_cmdline = f'cmd.exe /d /c "{env_prefix}{inner_cmd} > \"{stdout_file}\" 2> \"{stderr_file}\""'

            class STARTUPINFOW(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD),
                    ("lpReserved", wintypes.LPWSTR),
                    ("lpDesktop", wintypes.LPWSTR),
                    ("lpTitle", wintypes.LPWSTR),
                    ("dwX", wintypes.DWORD),
                    ("dwY", wintypes.DWORD),
                    ("dwXSize", wintypes.DWORD),
                    ("dwYSize", wintypes.DWORD),
                    ("dwXCountChars", wintypes.DWORD),
                    ("dwYCountChars", wintypes.DWORD),
                    ("dwFillAttribute", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD),
                    ("wShowWindow", wintypes.WORD),
                    ("cbReserved2", wintypes.WORD),
                    ("lpReserved2", ctypes.c_void_p),
                    ("hStdInput", wintypes.HANDLE),
                    ("hStdOutput", wintypes.HANDLE),
                    ("hStdError", wintypes.HANDLE),
                ]

            class PROCESS_INFORMATION(ctypes.Structure):
                _fields_ = [
                    ("hProcess", wintypes.HANDLE),
                    ("hThread", wintypes.HANDLE),
                    ("dwProcessId", wintypes.DWORD),
                    ("dwThreadId", wintypes.DWORD),
                ]

            si = STARTUPINFOW()
            si.cb = ctypes.sizeof(STARTUPINFOW)
            pi = PROCESS_INFORMATION()

            CREATE_NO_WINDOW = 0x08000000
            CREATE_SUSPENDED = 0x00000004
            LOGON_WITH_PROFILE = 0x00000001

            # Execute CreateProcessWithLogonW in thread to avoid blocking event loop
            def _spawn() -> tuple[bool, int]:
                success = advapi32.CreateProcessWithLogonW(
                    self.worker_user,
                    ".",
                    pwd_wchar,
                    LOGON_WITH_PROFILE,
                    None,
                    full_cmdline,
                    CREATE_NO_WINDOW | CREATE_SUSPENDED,
                    None,
                    worktree_path,
                    ctypes.byref(si),
                    ctypes.byref(pi),
                )
                err = 0 if success else kernel32.GetLastError()
                return bool(success), err

            loop = asyncio.get_running_loop()
            success, win_err = await loop.run_in_executor(None, _spawn)
        finally:
            # 3. Best-effort in-place memory wipe guaranteed in finally block
            if pwd_wchar is not None:
                wipe_buffer(pwd_wchar)
            if pwd_buf is not None:
                wipe_buffer(pwd_buf)

        if not success:
            err_msg = f"CreateProcessWithLogonW failed with WinError {win_err}: {ctypes.FormatError(win_err).strip()}"
            return WorkerExecutionResult(
                command=cmd_str,
                exit_code=-1,
                stdout="",
                stderr=err_msg,
                mode="OS_ISOLATED_OPTION_B",
                duration_seconds=time.time() - start_t,
                error_message=err_msg,
            )

        job = None
        exit_code = 0
        try:
            # 4. Attach to Windows Job Object while process is suspended
            job = WindowsJobObject(kill_on_close=True)
            job.assign_pid(pi.dwProcessId)

            # 5. Resume main thread to begin execution
            kernel32.ResumeThread(pi.hThread)

            # 6. Wait for process completion or timeout
            timeout_ms = int(timeout * 1000)
            wait_res = await loop.run_in_executor(
                None, lambda: kernel32.WaitForSingleObject(pi.hProcess, timeout_ms)
            )

            WAIT_TIMEOUT = 0x00000102
            if wait_res == WAIT_TIMEOUT:
                kernel32.TerminateProcess(pi.hProcess, 1)
                raise TimeoutError(f"Command timed out after {timeout}s")

            # 7. Collect exit code
            code = wintypes.DWORD()
            kernel32.GetExitCodeProcess(pi.hProcess, ctypes.byref(code))
            exit_code = code.value
        finally:
            kernel32.CloseHandle(pi.hThread)
            kernel32.CloseHandle(pi.hProcess)
            if job:
                job.close()

        # 8. Read captured stdout and stderr
        out_content = ""
        err_content = ""
        if os.path.exists(stdout_file):
            try:
                with open(stdout_file, "r", encoding="utf-8", errors="replace") as f:
                    out_content = f.read()
                os.remove(stdout_file)
            except Exception:
                pass

        if os.path.exists(stderr_file):
            try:
                with open(stderr_file, "r", encoding="utf-8", errors="replace") as f:
                    err_content = f.read()
                os.remove(stderr_file)
            except Exception:
                pass

        return WorkerExecutionResult(
            command=cmd_str,
            exit_code=exit_code,
            stdout=out_content,
            stderr=err_content,
            mode="OS_ISOLATED_OPTION_B",
            duration_seconds=time.time() - start_t,
        )
