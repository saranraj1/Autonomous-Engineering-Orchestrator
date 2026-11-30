"""Check initial test status per suite with strict timeout and flush."""

import os
import json
import subprocess

q1 = json.load(open("scratch/phase8e_authoring/reports/qualification_report.json"))["candidates"]
q2 = json.load(open("scratch/phase8e_authoring/reports/batch2_qualification_report.json"))["candidates"]
all_q = {**q1, **q2}

for cid in sorted(all_q.keys()):
    c_dir = os.path.join("scratch/phase8e_authoring/candidates", cid)
    ws = os.path.join(c_dir, "workspace")
    
    # Run acceptance
    try:
        res_acc = subprocess.run(
            ["python", "-m", "pytest", "tests/test_acceptance.py"],
            cwd=ws,
            capture_output=True,
            text=True,
            timeout=10,
        )
        acc_code = res_acc.returncode
    except subprocess.TimeoutExpired:
        acc_code = "TIMEOUT"

    # Run invariants
    try:
        res_inv = subprocess.run(
            ["python", "-m", "pytest", "tests/test_invariants.py"],
            cwd=ws,
            capture_output=True,
            text=True,
            timeout=10,
        )
        inv_code = res_inv.returncode
    except subprocess.TimeoutExpired:
        inv_code = "TIMEOUT"

    print(f"{cid}: Acc={acc_code}, Inv={inv_code}", flush=True)
