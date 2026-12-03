import json
from pathlib import Path

raw_p = Path("scratch/phase8d_attempt6_raw.json")
print("Attempt 6 file exists:", raw_p.exists())
if raw_p.exists():
    data = json.loads(raw_p.read_text(encoding="utf-8"))
    print("Attempt 6 record count:", len(data))
    for i, r in enumerate(data):
        tel = r["telemetry"]
        print(f"[{i+1:02d}] {tel['task_id']} | success={tel['final_success']}")

log_p = Path(r"C:\Users\tamil\.gemini\antigravity-ide\brain\c66dc9af-4326-48d1-ae97-9e12867c704f\.system_generated\tasks\task-11603.log")
print("Log exists:", log_p.exists())
if log_p.exists():
    lines = log_p.read_text(encoding="utf-8", errors="replace").splitlines()
    print("Log lines count:", len(lines))
    print("Last 30 lines of log:")
    for l in lines[-30:]:
        print("  ", l)
