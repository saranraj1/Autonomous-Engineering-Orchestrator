import ctypes
from ctypes import wintypes
import sys

kernel32 = ctypes.windll.kernel32
h_job = kernel32.CreateJobObjectW(None, None)
print('Job handle:', bool(h_job))

class STARTUPINFOW(ctypes.Structure):
    _fields_ = [
        ('cb', wintypes.DWORD),
        ('lpReserved', wintypes.LPWSTR),
        ('lpDesktop', wintypes.LPWSTR),
        ('lpTitle', wintypes.LPWSTR),
        ('dwX', wintypes.DWORD),
        ('dwY', wintypes.DWORD),
        ('dwXSize', wintypes.DWORD),
        ('dwYSize', wintypes.DWORD),
        ('dwXCountChars', wintypes.DWORD),
        ('dwYCountChars', wintypes.DWORD),
        ('dwFillAttribute', wintypes.DWORD),
        ('dwFlags', wintypes.DWORD),
        ('wShowWindow', wintypes.WORD),
        ('cbReserved2', wintypes.WORD),
        ('lpReserved2', ctypes.c_void_p),
        ('hStdInput', wintypes.HANDLE),
        ('hStdOutput', wintypes.HANDLE),
        ('hStdError', wintypes.HANDLE),
    ]

class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [
        ('hProcess', wintypes.HANDLE),
        ('hThread', wintypes.HANDLE),
        ('dwProcessId', wintypes.DWORD),
        ('dwThreadId', wintypes.DWORD),
    ]

si = STARTUPINFOW()
si.cb = ctypes.sizeof(STARTUPINFOW)
pi = PROCESS_INFORMATION()

CREATE_SUSPENDED = 0x00000004
CREATE_NO_WINDOW = 0x08000000

cmd = f'"{sys.executable}" -c "import time; time.sleep(0.2)"'
res = kernel32.CreateProcessW(None, cmd, None, None, False, CREATE_SUSPENDED | CREATE_NO_WINDOW, None, None, ctypes.byref(si), ctypes.byref(pi))
print('CreateProcessW:', bool(res))

assign_res = kernel32.AssignProcessToJobObject(h_job, pi.hProcess)
print('AssignProcessToJobObject:', bool(assign_res))

is_in_job = wintypes.BOOL()
kernel32.IsProcessInJob(pi.hProcess, h_job, ctypes.byref(is_in_job))
print('IsProcessInJob before ResumeThread:', bool(is_in_job.value))

resume_res = kernel32.ResumeThread(pi.hThread)
print('ResumeThread count:', resume_res)

kernel32.WaitForSingleObject(pi.hProcess, 2000)
code = wintypes.DWORD()
kernel32.GetExitCodeProcess(pi.hProcess, ctypes.byref(code))
print('Exit code:', code.value)

kernel32.CloseHandle(pi.hThread)
kernel32.CloseHandle(pi.hProcess)
kernel32.CloseHandle(h_job)
