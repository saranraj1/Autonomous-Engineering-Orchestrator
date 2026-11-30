from pathlib import Path

files = [
    'src/bridge/messages.py',
    'src/bridge/transport.py',
    'src/runtime/ipc_client.py',
    'src/runtime/worker_process.py',
    'tests/test_stage0_6_23_worker_bridge.py',
    'scratch/demonstrate_stage_0_6_23_worker_bridge.py',
    'src/bridge/__init__.py',
    'src/tasks/lifecycle.py',
    'src/orchestration/control_plane.py',
    'src/reporting/morning_report.py'
]

print(f"{'File':<52} | {'Lines':>6} | {'Bytes':>8}")
print("-" * 52 + "-+-" + "-" * 6 + "-+-" + "-" * 8)
tot_l = 0
tot_b = 0
for f in files:
    p = Path(f)
    lines = len(p.read_text(encoding='utf-8').splitlines())
    bytes_ = p.stat().st_size
    tot_l += lines
    tot_b += bytes_
    print(f"{f:<52} | {lines:>6} | {bytes_:>8}")
print("-" * 52 + "-+-" + "-" * 6 + "-+-" + "-" * 8)
print(f"{'Total':<52} | {tot_l:>6} | {tot_b:>8}")
