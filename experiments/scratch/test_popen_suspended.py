import ctypes
from ctypes import wintypes
import subprocess
import sys

kernel32 = ctypes.windll.kernel32
h_job = kernel32.CreateJobObjectW(None, None)

CREATE_SUSPENDED = 0x00000004
proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(0.1); print('hello from child')"],
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        creationflags=CREATE_SUSPENDED)

print("proc.pid:", proc.pid)
# proc._handle is the process handle in Python subprocess!
h_proc = proc._handle
print("proc._handle:", h_proc)

assign_res = kernel32.AssignProcessToJobObject(h_job, h_proc)
print("AssignProcessToJobObject:", bool(assign_res))

is_in_job = wintypes.BOOL()
kernel32.IsProcessInJob(h_proc, h_job, ctypes.byref(is_in_job))
print("IsProcessInJob before resume:", bool(is_in_job.value))

# Resume the process! How? We can resume via NtResumeProcess in ntdll or OpenThread!
ntdll = ctypes.windll.ntdll
nt_res = ntdll.NtResumeProcess(h_proc)
print("NtResumeProcess:", nt_res)

out, err = proc.communicate(timeout=2.0)
print("out:", out.decode().strip())
print("returncode:", proc.returncode)

kernel32.CloseHandle(h_job)
