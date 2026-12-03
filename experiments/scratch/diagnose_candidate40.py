import tempfile
import shutil
import subprocess
import sys

with tempfile.TemporaryDirectory() as td:
    shutil.copytree('scratch/phase8e_authoring/candidates/p8e-calibration-40/workspace', td, dirs_exist_ok=True)
    shutil.copytree('scratch/phase8e_authoring/candidates/p8e-calibration-40/oracle/src', td + '/src', dirs_exist_ok=True)
    
    code = """
from src.stealing_scheduler.scheduler import WorkStealingScheduler
import time

s = WorkStealingScheduler(2)
s.start()
for i in range(10):
    s.submit(f"task_{i}", lambda: None)
time.sleep(0.2)
s.shutdown()
print("Worker 0 completed:", len(s.workers[0].get_completed()), s.workers[0].get_completed())
print("Worker 1 completed:", len(s.workers[1].get_completed()), s.workers[1].get_completed())
"""
    res = subprocess.run([sys.executable, '-c', code], cwd=td, capture_output=True, text=True)
    print("STDOUT:\n", res.stdout)
    print("STDERR:\n", res.stderr)
