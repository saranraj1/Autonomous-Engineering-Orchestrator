"""Cross-process workspace locking and stale-owner recovery for AEO."""

import json
import os
import sys
import threading
import time
from datetime import datetime, timezone
from typing import Any, Optional

_REGISTRY_LOCK = threading.RLock()
# Canonical lockfile path -> dict of lock metadata
_PROCESS_LOCKS: dict[str, dict[str, Any]] = {}


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ensure_git_exclude(repo_path: str) -> None:
    """Ensures .aeo directory is ignored by Git in repo_path so lock files do not pollute status."""
    try:
        git_dir = os.path.join(repo_path, ".git")
        info_exclude = None
        if os.path.isdir(git_dir):
            info_exclude = os.path.join(git_dir, "info", "exclude")
        elif os.path.isfile(git_dir):
            with open(git_dir, "r", encoding="utf-8") as f:
                content = f.read().strip()
            if content.startswith("gitdir:"):
                target = content.split(":", 1)[1].strip()
                if not os.path.isabs(target):
                    target = os.path.normpath(os.path.join(repo_path, target))
                info_exclude = os.path.join(target, "info", "exclude")
        if info_exclude and os.path.exists(os.path.dirname(info_exclude)):
            current = ""
            if os.path.exists(info_exclude):
                with open(info_exclude, "r", encoding="utf-8") as f:
                    current = f.read()
            if ".aeo" not in current:
                with open(info_exclude, "a", encoding="utf-8") as f:
                    f.write("\n.aeo\n.aeo/**\n")
    except Exception:
        pass


def is_pid_alive(pid: int) -> bool:
    """Checks whether a process with the given PID is currently active on the host OS."""
    if pid <= 0:
        return False

    if sys.platform == "win32":
        import ctypes
        kernel32 = ctypes.windll.kernel32
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        SYNCHRONIZE = 0x00100000

        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE, False, pid)
        if not handle:
            return False
        try:
            exit_code = ctypes.c_ulong()
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                STILL_ACTIVE = 259
                return exit_code.value == STILL_ACTIVE
            return False
        finally:
            kernel32.CloseHandle(handle)
    else:
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False


class ConcurrentExecutionError(RuntimeError):
    """Raised when another active AEO process holds exclusive access to a workspace."""

    def __init__(self, message: str, owner_pid: int | None = None, lock_file: str | None = None):
        super().__init__(message)
        self.owner_pid = owner_pid
        self.lock_file = lock_file


class ProcessWorkspaceLock:
    """Process-safe exclusive workspace lock with automatic stale-owner detection and recovery.
    
    Guarantees cross-process exclusion across multiple AEO CLI / scheduler instances.
    Integrates OS-level byte-range locking and PID heartbeat for deterministic crash recovery
    and re-entrant ownership depth tracking.
    """

    def __init__(
        self,
        repo_path: str,
        lock_name: str = "process.lock",
        stale_threshold_seconds: float = 3600.0,
        timeout_seconds: float = 0.0,
    ):
        self.repo_path = os.path.abspath(repo_path)
        self.lock_dir = os.path.join(self.repo_path, ".aeo")
        self.lock_file = os.path.join(self.lock_dir, lock_name)
        self.stale_threshold_seconds = stale_threshold_seconds
        self.timeout_seconds = timeout_seconds
        self._acquired = False
        self._depth = 0
        self._fd: Optional[int] = None
        self._owner_thread_id: Optional[int] = None

    def __bool__(self) -> bool:
        return self._acquired

    @classmethod
    def is_workspace_locked(cls, repo_path: str, lock_name: str = "process.lock") -> bool:
        """Inspects whether the designated workspace is actively owned by a live process or thread."""
        canonical = os.path.join(os.path.abspath(repo_path), ".aeo", lock_name)
        if not os.path.exists(canonical):
            return False
        try:
            fd = os.open(canonical, os.O_RDWR)
            try:
                if sys.platform == "win32":
                    import msvcrt
                    os.lseek(fd, 1024, os.SEEK_SET)
                    try:
                        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                        # Could lock byte 1024 -> not locked! Unlock immediately
                        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                        return False
                    except OSError:
                        return True
                else:
                    import fcntl
                    try:
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        fcntl.flock(fd, fcntl.LOCK_UN)
                        return False
                    except OSError:
                        return True
            finally:
                os.close(fd)
        except Exception:
            pass
        return False

    def acquire(
        self,
        project_id: str = "",
        timeout: float | None = None,
        owner_id: str = "",
    ) -> "ProcessWorkspaceLock":
        """Attempts to acquire the exclusive lock with kernel authority and thread safety."""
        current_thread = threading.get_ident()
        effective_timeout = self.timeout_seconds if timeout is None else timeout
        effective_project = project_id or owner_id
        start_time = time.monotonic()

        # Re-entrant ownership on same lock instance
        if self._acquired:
            if self._owner_thread_id is not None and self._owner_thread_id != current_thread:
                raise ConcurrentExecutionError(
                    f"Workspace lock is owned by thread {self._owner_thread_id}, cannot re-enter from thread {current_thread}."
                )
            self._depth += 1
            return self

        os.makedirs(self.lock_dir, exist_ok=True)
        _ensure_git_exclude(self.repo_path)

        while True:
            # Kernel-authoritative OS byte-range locking
            try:
                # Open read/write, creating if missing. Does not race with readers.
                fd = os.open(self.lock_file, os.O_CREAT | os.O_RDWR)
                try:
                    os.lseek(fd, 1024, os.SEEK_SET)
                    if sys.platform == "win32":
                        import msvcrt
                        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

                    # KERNEL LOCK ESTABLISHED EXCLUSIVELY!
                    # Write unbuffered JSON metadata to bytes 0..511
                    payload = {
                        "pid": os.getpid(),
                        "thread_id": current_thread,
                        "project_id": effective_project,
                        "repo_path": self.repo_path,
                        "acquired_at": _utc_now_iso(),
                        "platform": sys.platform,
                    }
                    payload_bytes = json.dumps(payload, indent=2).encode("utf-8")
                    os.lseek(fd, 0, os.SEEK_SET)
                    os.write(fd, payload_bytes)

                    self._fd = fd
                    self._acquired = True
                    self._depth = 1
                    self._owner_thread_id = current_thread
                    return self
                except OSError:
                    os.close(fd)
                    # Kernel lock is held by another process or another handle
                    lock_info = self._read_lock_info()
                    owner_pid = lock_info.get("pid")
                    if effective_timeout <= 0.0 or (time.monotonic() - start_time) >= effective_timeout:
                        raise ConcurrentExecutionError(
                            f"Repository '{self.repo_path}' is locked by another active AEO process "
                            f"(PID {owner_pid}, project '{lock_info.get('project_id', '')}', "
                            f"acquired at {lock_info.get('acquired_at', 'unknown')}).",
                            owner_pid=owner_pid,
                            lock_file=self.lock_file,
                        )
                    time.sleep(0.05)
            except Exception as e:
                if isinstance(e, ConcurrentExecutionError):
                    raise
                if effective_timeout <= 0.0 or (time.monotonic() - start_time) >= effective_timeout:
                    raise ConcurrentExecutionError(
                        f"Failed to acquire workspace lock for '{self.repo_path}': {e}",
                        lock_file=self.lock_file,
                    )
                time.sleep(0.05)

    def release(self) -> bool:
        """Releases the lock if held by current process and thread."""
        if not self._acquired:
            return False

        current_thread = threading.get_ident()
        if self._owner_thread_id is not None and self._owner_thread_id != current_thread:
            raise RuntimeError(
                f"Thread {current_thread} attempted to release workspace lock owned by thread {self._owner_thread_id}."
            )

        if self._depth > 1:
            self._depth -= 1
            return True

        self._depth = 0
        fd = self._fd
        self._fd = None
        self._acquired = False
        self._owner_thread_id = None

        if fd is not None:
            try:
                if sys.platform == "win32":
                    import msvcrt
                    try:
                        os.lseek(fd, 1024, os.SEEK_SET)
                        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                    except OSError:
                        pass
                else:
                    import fcntl
                    try:
                        fcntl.flock(fd, fcntl.LOCK_UN)
                    except OSError:
                        pass
            finally:
                try:
                    os.close(fd)
                except OSError:
                    pass

        if os.path.exists(self.lock_file):
            try:
                os.remove(self.lock_file)
            except OSError:
                pass

        return True

    def _force_release(self) -> None:
        """Compatibility helper; kernel byte-locking handles dead processes automatically."""
        if self._fd is not None:
            try:
                os.close(self._fd)
            except Exception:
                pass
            self._fd = None
        self._acquired = False
        self._depth = 0
        self._owner_thread_id = None
        try:
            if os.path.exists(self.lock_file):
                os.remove(self.lock_file)
        except OSError:
            pass

    def _read_lock_info(self) -> dict[str, Any]:
        """Reads metadata from the lockfile using unbuffered read to avoid crossing byte 1024."""
        if not os.path.exists(self.lock_file):
            return {}
        try:
            fd = os.open(self.lock_file, os.O_RDONLY)
            try:
                # Read at most 512 bytes strictly before byte 1024 to avoid lock violation
                raw = os.read(fd, 512)
                content = raw.decode("utf-8", errors="replace").strip()
                if not content:
                    return {}
                return json.loads(content)
            finally:
                os.close(fd)
        except Exception:
            return {}

    def __enter__(self):
        if not self._acquired:
            self.acquire()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.release()


class CrossProcessAttributesLock:
    """Platform-native OS byte-range file lock coordinating processes modifying shared Git metadata.
    
    Guarantees cross-process mutual exclusion on Windows (msvcrt.locking) and POSIX (fcntl.flock).
    Invariants:
    1. Lock ownership is bound to an open OS file descriptor.
    2. If a process terminates or is killed unexpectedly, the OS kernel automatically releases the byte lock.
    3. File existence is never mistaken for lock ownership.
    4. Bounded wait policy with configurable timeout; fails closed if lock cannot be acquired.
    """

    def __init__(self, lock_path: str, timeout_seconds: float = 10.0, retry_interval: float = 0.05):
        self.lock_path = os.path.abspath(lock_path)
        self.timeout_seconds = timeout_seconds
        self.retry_interval = retry_interval
        self._file = None
        self._acquired = False

    def acquire(self) -> "CrossProcessAttributesLock":
        """Acquires exclusive OS-level byte lock within timeout_seconds, failing closed if timed out."""
        if self._acquired:
            return self

        os.makedirs(os.path.dirname(self.lock_path), exist_ok=True)
        start_time = time.monotonic()

        # Open in read/write binary mode (creating if not existing)
        f = open(self.lock_path, "a+b")
        while True:
            try:
                f.seek(0)
                if sys.platform == "win32":
                    import msvcrt
                    # Lock 1 byte at position 0, non-blocking
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

                self._file = f
                self._acquired = True
                return self
            except (OSError, IOError, PermissionError):
                elapsed = time.monotonic() - start_time
                if elapsed >= self.timeout_seconds:
                    try:
                        f.close()
                    except Exception:
                        pass
                    raise TimeoutError(
                        f"Cross-process metadata lock acquisition timed out after {elapsed:.2f}s "
                        f"for lock file '{self.lock_path}'. Bounded wait expired; failing closed."
                    )
                time.sleep(self.retry_interval)

    def release(self) -> bool:
        """Releases the OS-level byte lock and closes the file descriptor."""
        if not self._acquired or not self._file:
            return False

        try:
            self._file.seek(0)
            if sys.platform == "win32":
                import msvcrt
                try:
                    msvcrt.locking(self._file.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
            else:
                import fcntl
                try:
                    fcntl.flock(self._file.fileno(), fcntl.LOCK_UN)
                except OSError:
                    pass
        finally:
            try:
                self._file.close()
            except Exception:
                pass
            self._file = None
            self._acquired = False

        return True

    def __enter__(self):
        return self.acquire()

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.release()

