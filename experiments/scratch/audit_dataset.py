import json
from pathlib import Path

raw_path = Path("scratch/phase8d_corrected_raw.json")
data = json.loads(raw_path.read_text(encoding="utf-8"))

print(f"Loaded {len(data)} observations from {raw_path}")

for i in range(len(data)):
    r = data[i]
    tel = r["telemetry"]
    task_id = tel["task_id"]
    cond = tel["condition"]
    invs = tel.get("invocations", [])
    
    print(f"\n[{i+1:02d}] {task_id} ({cond})")
    print(f"  first_pass={tel['first_pass_success']}, repair_att={tel['repair_attempted']}, repair_succ={tel['repair_success']}, final={tel['final_success']}")
    print(f"  failure_class={tel['failure_class']}, failure_taxonomy={tel['failure_taxonomy']}, budget_ex={tel['budget_exhausted']}")
    
    # Inspect invocations
    for j, inv in enumerate(invs):
        role = inv.get("role")
        out_tok = inv.get("output_tokens")
        resp = inv.get("response_raw", "")
        snip = resp[:120].replace("\n", "\\n") if resp else ""
        print(f"    Inv {j+1}: role={role}, out_tokens={out_tok}, snip={snip}...")
