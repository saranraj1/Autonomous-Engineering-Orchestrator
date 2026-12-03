import hashlib
import json
from pathlib import Path

raw_p = Path("scratch/phase8d_attempt7_raw.json")
raw_bytes = raw_p.read_bytes()
sha256 = hashlib.sha256(raw_bytes).hexdigest()
data = json.loads(raw_bytes.decode("utf-8"))

print(f"Total Observations: {len(data)}")
print(f"Dataset SHA256: {sha256}")
print("=" * 80)
print(f"{'Task ID':<15} {'Class':<32} {'Cond A':<8} {'Cond B':<8} {'Cond C':<8}")
print("-" * 80)

tasks = []
seen = set()
for d in data:
    t = d["telemetry"]["task_spec_id"]
    if t not in seen:
        tasks.append((t, d["telemetry"]["task_class"]))
        seen.add(t)

summary = {"CONDITION_A": [0, 0], "CONDITION_B": [0, 0], "CONDITION_C": [0, 0]}
total_cost = 0.0
total_tokens = 0

for t_id, t_class in tasks:
    t_records = {d["telemetry"]["condition"]: d["telemetry"] for d in data if d["telemetry"]["task_spec_id"] == t_id}
    res_a = t_records.get("CONDITION_A", {}).get("final_success", False)
    res_b = t_records.get("CONDITION_B", {}).get("final_success", False)
    res_c = t_records.get("CONDITION_C", {}).get("final_success", False)
    
    summary["CONDITION_A"][0] += int(res_a)
    summary["CONDITION_A"][1] += 1
    summary["CONDITION_B"][0] += int(res_b)
    summary["CONDITION_B"][1] += 1
    summary["CONDITION_C"][0] += int(res_c)
    summary["CONDITION_C"][1] += 1

    str_a = "PASS" if res_a else "FAIL"
    str_b = "PASS" if res_b else "FAIL"
    str_c = "PASS" if res_c else "FAIL"
    print(f"{t_id:<15} {t_class[:30]:<32} {str_a:<8} {str_b:<8} {str_c:<8}")

for d in data:
    total_cost += d["telemetry"]["estimated_cost"]
    total_tokens += d["telemetry"]["total_input_tokens"] + d["telemetry"]["total_output_tokens"]

print("=" * 80)
print("CONDITION SUMMARY:")
for cond, (passes, total) in summary.items():
    rate = (passes / total) * 100 if total > 0 else 0
    print(f"  {cond}: {passes}/{total} ({rate:.1f}%)")
print(f"Total Cumulative Cost: ${total_cost:.5f}")
print(f"Total Tokens: {total_tokens}")
print(f"Max Cost in single run: ${max(d['telemetry']['estimated_cost'] for d in data):.5f}")
print(f"Max Tokens in single run: {max(d['telemetry']['total_input_tokens'] + d['telemetry']['total_output_tokens'] for d in data)}")
print("=" * 80)
