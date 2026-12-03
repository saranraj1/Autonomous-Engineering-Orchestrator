import json
from pathlib import Path

raw_path = Path("scratch/phase8d_pilot_raw.json")
if raw_path.exists():
    try:
        data = json.loads(raw_path.read_text(encoding="utf-8"))
        print(f"Total observations recorded: {len(data)} / 45")
        for i, d in enumerate(data):
            tel = d.get("telemetry", {})
            t_id = tel.get("task_id", d.get("task_spec_id", "unknown"))
            cond = tel.get("condition", d.get("condition", "unknown"))
            fp = tel.get("first_pass_success", False)
            fs = tel.get("final_success", False)
            rep = tel.get("repair_success", False)
            cost = tel.get("estimated_cost", 0.0)
            invs = tel.get("model_invocation_count", 0)
            print(f"[{i+1:02d}/45] {t_id} ({cond}): FirstPass={fp} | Repaired={rep} | Final={fs} | Invs={invs} | Cost=${cost:.5f}")
    except Exception as e:
        print("Reading json error:", e)
else:
    print("scratch/phase8d_pilot_raw.json not found yet.")
