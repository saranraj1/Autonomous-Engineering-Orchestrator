"""Cross-platform process containment and Windows Job Object resource enforcement."""

from __future__ import annotations

import os
import sys
from typing import Any, Optional


class WindowsJobObject:
    """Manages a Win32 Job Object for kernel-enforced child process tree containment."""

    def __init__(
        self,
        name: str | None = None,
        kill_on_close: bool = True,
        max_memory_bytes: int | None = None,
        active_process_limit: int | None = None,
    ):
        self.name = name
        self.kill_on_close = kill_on_close
        self.max_memory_bytes = max_memory_bytes
        self.active_process_limit = active_process_limit
        self._handle = None
        self._is_windows = (sys.platform == "win32")
        if self._is_windows:
            self._init_job()

    @property
    def is_supported(self) -> bool:
        """Indicates whether Win32 Job Objects are supported and initialized on this host."""
        return bool(self._is_windows and self._handle is not None)

    def _init_job(self) -> None:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.windll.kernel32
        h_job = kernel32.CreateJobObjectW(None, self.name)
        if not h_job:
            return

        self._handle = h_job

        if self.kill_on_close or self.max_memory_bytes or self.active_process_limit:
            class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
                _fields_ = [
                    ("PerProcessUserTimeLimit", ctypes.c_int64),
                    ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t),
                    ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD),
                ]

            class IO_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ("ReadOperationCount", ctypes.c_uint64),
                    ("WriteOperationCount", ctypes.c_uint64),
                    ("OtherOperationCount", ctypes.c_uint64),
                    ("ReadTransferCount", ctypes.c_uint64),
                    ("WriteTransferCount", ctypes.c_uint64),
                    ("OtherTransferCount", ctypes.c_uint64),
                ]

            class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
                _fields_ = [
                    ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
                    ("IoInfo", IO_COUNTERS),
                    ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryLimit", ctypes.c_size_t),
                    ("PeakJobMemoryLimit", ctypes.c_size_t),
                ]

            info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
            flags = 0x0400  # JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION (terminates immediately on crash)
            if self.kill_on_close:
                flags |= 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if self.max_memory_bytes:
                flags |= 0x0200  # JOB_OBJECT_LIMIT_JOB_MEMORY
                info.JobMemoryLimit = ctypes.c_size_t(self.max_memory_bytes)
            if self.active_process_limit:
                flags |= 0x0008  # JOB_OBJECT_LIMIT_ACTIVE_PROCESS
                info.BasicLimitInformation.ActiveProcessLimit = wintypes.DWORD(self.active_process_limit)

            info.BasicLimitInformation.LimitFlags = flags
            kernel32.SetInformationJobObject(
                h_job,
                9,  # JobObjectExtendedLimitInformation
                ctypes.byref(info),
                ctypes.sizeof(info),
            )

    def assign_pid(self, pid: int) -> bool:
        """Assigns an active process PID to this Job Object."""
        if not self._is_windows or not self._handle or pid <= 0:
            return False

        import ctypes
        kernel32 = ctypes.windll.kernel32
        PROCESS_SET_QUOTA = 0x0100
        PROCESS_TERMINATE = 0x0001

        h_proc = kernel32.OpenProcess(PROCESS_SET_QUOTA | PROCESS_TERMINATE, False, pid)
        if not h_proc:
            return False
        try:
            res = kernel32.AssignProcessToJobObject(self._handle, h_proc)
            return bool(res)
        finally:
            kernel32.CloseHandle(h_proc)

    def assign_handle(self, h_proc: int) -> bool:
        """Assigns an active or suspended process handle directly to this Job Object."""
        if not self._is_windows or not self._handle or not h_proc:
            return False
        import ctypes
        kernel32 = ctypes.windll.kernel32
        res = kernel32.AssignProcessToJobObject(self._handle, h_proc)
        return bool(res)

    def is_process_in_job(self, h_proc_or_pid: int, is_handle: bool = True) -> bool:
        """Verifies whether a process handle or PID is currently a member of this Job Object."""
        if not self._is_windows or not self._handle or not h_proc_or_pid:
            return False
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.windll.kernel32
        h_proc = h_proc_or_pid
        should_close = False
        if not is_handle:
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            h_proc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, h_proc_or_pid)
            if not h_proc:
                return False
            should_close = True
        try:
            in_job = wintypes.BOOL()
            res = kernel32.IsProcessInJob(h_proc, self._handle, ctypes.byref(in_job))
            return bool(res and in_job.value)
        finally:
            if should_close and h_proc:
                kernel32.CloseHandle(h_proc)

    def resume_process(self, h_proc: int) -> bool:
        """Resumes a suspended process via ntdll.NtResumeProcess."""
        if not self._is_windows or not h_proc:
            return False
        import ctypes
        ntdll = ctypes.windll.ntdll
        status = ntdll.NtResumeProcess(h_proc)
        return status == 0

    def terminate_all(self, exit_code: int = 1) -> bool:
        """Immediately terminates all member processes within this Job Object."""
        if not self._is_windows or not self._handle:
            return False
        import ctypes
        kernel32 = ctypes.windll.kernel32
        res = kernel32.TerminateJobObject(self._handle, exit_code)
        return bool(res)

    def query_accounting_info(self) -> dict[str, Any]:
        """Queries Win32 Job Object accounting, process count, and memory metrics."""
        if not self._is_windows or not self._handle:
            raise RuntimeError("Job Object handle is invalid or closed")

        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.windll.kernel32

        class JOBOBJECT_BASIC_ACCOUNTING_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("TotalUserTime", ctypes.c_int64),
                ("TotalKernelTime", ctypes.c_int64),
                ("ThisPeriodTotalUserTime", ctypes.c_int64),
                ("ThisPeriodTotalKernelTime", ctypes.c_int64),
                ("TotalPageFaultCount", wintypes.DWORD),
                ("TotalProcesses", wintypes.DWORD),
                ("ActiveProcesses", wintypes.DWORD),
                ("TotalTerminatedProcesses", wintypes.DWORD),
            ]

        class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_int64),
                ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class IO_COUNTERS(ctypes.Structure):
            _fields_ = [
                ("ReadOperationCount", ctypes.c_uint64),
                ("WriteOperationCount", ctypes.c_uint64),
                ("OtherOperationCount", ctypes.c_uint64),
                ("ReadTransferCount", ctypes.c_uint64),
                ("WriteTransferCount", ctypes.c_uint64),
                ("OtherTransferCount", ctypes.c_uint64),
            ]

        class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
                ("IoInfo", IO_COUNTERS),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryLimit", ctypes.c_size_t),
                ("PeakJobMemoryLimit", ctypes.c_size_t),
            ]

        acct = JOBOBJECT_BASIC_ACCOUNTING_INFORMATION()
        ext = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()

        res_acct = kernel32.QueryInformationJobObject(
            self._handle,
            1,  # JobObjectBasicAccountingInformation
            ctypes.byref(acct),
            ctypes.sizeof(acct),
            None,
        )

        res_ext = kernel32.QueryInformationJobObject(
            self._handle,
            9,  # JobObjectExtendedLimitInformation
            ctypes.byref(ext),
            ctypes.sizeof(ext),
            None,
        )

        metrics: dict[str, Any] = {}
        if res_acct:
            metrics["active_processes"] = acct.ActiveProcesses
            metrics["total_processes"] = acct.TotalProcesses
            metrics["total_terminated_processes"] = acct.TotalTerminatedProcesses
            # 100-nanosecond units to milliseconds
            metrics["total_user_time_ms"] = acct.TotalUserTime / 10000.0
            metrics["total_kernel_time_ms"] = acct.TotalKernelTime / 10000.0

        if res_ext:
            metrics["peak_process_memory_bytes"] = ext.PeakProcessMemoryLimit
            metrics["peak_job_memory_bytes"] = ext.PeakJobMemoryLimit

        return metrics

    def get_active_process_count(self) -> int:
        """Returns the number of processes currently active in this Job Object."""
        if not self._is_windows or not self._handle:
            raise RuntimeError("Job Object handle is invalid or closed")
        info = self.query_accounting_info()
        if "active_processes" not in info:
            raise RuntimeError("Failed to query active process count from Job Object")
        return int(info["active_processes"])

    def terminate(self, exit_code: int = 1) -> bool:
        """Alias for terminate_all to terminate all processes in this Job Object."""
        return self.terminate_all(exit_code=exit_code)

    def close(self) -> None:
        """Closes the job object handle. If kill_on_close is set, all member processes terminate."""
        if self._handle:
            import ctypes
            ctypes.windll.kernel32.CloseHandle(self._handle)
            self._handle = None

    def __enter__(self) -> "WindowsJobObject":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()
