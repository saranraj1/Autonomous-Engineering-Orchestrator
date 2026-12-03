import tempfile
import shutil
import subprocess
import sys

with tempfile.TemporaryDirectory() as td:
    shutil.copytree('scratch/phase8e_authoring/candidates/p8e-calibration-41/workspace', td, dirs_exist_ok=True)
    shutil.copytree('scratch/phase8e_authoring/candidates/p8e-calibration-41/oracle/src', td + '/src', dirs_exist_ok=True)
    res = subprocess.run([sys.executable, '-m', 'pytest', 'tests/test_acceptance.py', '-v'], cwd=td, capture_output=True, text=True)
    print("EXIT CODE:", res.returncode)
    print("STDOUT:\n", res.stdout)
    print("STDERR:\n", res.stderr)
