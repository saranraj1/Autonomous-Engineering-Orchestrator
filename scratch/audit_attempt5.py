import json
import hashlib
from pathlib import Path

raw_p = Path("scratch/phase8d_corrected_raw.json")
data = json.loads(raw_p.read_text(encoding="utf-8"))

print(f"=== Attempt #5 Dataset Audit ({len(data)} completed observations) ===")
matrix = {}
passes_by_cond = {"CONDITION_A": 0, "CONDITION_B": 0, "CONDITION_C": 0}
fails_by_cond = {"CONDITION_A": 0, "CONDITION_B": 0, "CONDITION_C": 0}
budget_ex_count = 0
taxonomies = {}
failure_classes = {}

for r in data:
    tel = r["telemetry"]
    t_id = tel["task_spec_id"]
    cond = tel["condition"]
    success = tel["final_success"]
    f_class = tel.get("failure_class")
    f_tax = tel.get("failure_taxonomy")
    budget_ex = tel.get("budget_exhausted", False)

    if t_id not in matrix:
        matrix[t_id] = {}
    matrix[t_id][cond] = "PASS" if success else "FAIL"

    if success:
        passes_by_cond[cond] += 1
    else:
        fails_by_cond[cond] += 1

    if budget_ex:
        budget_ex_count += 1

    tax = f_tax or "NONE"
    taxonomies[tax] = taxonomies.get(tax, 0) + 1
    
    if f_class:
        failure_classes[f_class] = failure_classes.get(f_class, 0) + 1

print("\nPasses by condition:", passes_by_cond)
print("Fails by condition:", fails_by_cond)
print("Total passes:", sum(passes_by_cond.values()))
print("Total fails:", sum(fails_by_cond.values()))
print("Budget exhaustions:", budget_ex_count)
print("Failure taxonomies:", taxonomies)
print("Failure classes:", failure_classes)

print("\nCompletion Matrix (Tasks 1 to 15):")
conditions = ["CONDITION_A", "CONDITION_B", "CONDITION_C"]
for t_num in range(1, 16):
    t_id = f"p8d-task-{t_num:02d}"
    t_data = matrix.get(t_id, {})
    row_parts = []
    for c in conditions:
        val = t_data.get(c, "NOT EXECUTED")
        row_parts.append(f"{c}: {val}")
    print(f"{t_id}: {' | '.join(row_parts)}")

# Verify all 4 prior forensic datasets
forensic_manifest = {
    "scratch/phase8d_pilot_raw.json": ("decc14ddfe51f6205b6c036b2d6b00b993ef7fa0f1f109c268d6820070c373c0", 45),
    "scratch/phase8d_partial_21_forensic_raw.json": ("0c565781cc4d346d464b2fe27766dbfc1b4784767a17be5ab52d6ec3cd017fc2", 21),
    "scratch/phase8d_partial_17_forensic_raw.json": ("58fac15d53112ccb8203d124160816adb4e4862792094cb3b5ed1979f21dedf4", 17),
    "scratch/phase8d_attempt4_forensic_raw.json": ("dfba8f52c167212bd9c4c6dd841e15f7d282ab440d13cf96d0379279ed9c1f57", 45),
    "scratch/phase8d_partial_37_forensic_raw.json": ("ee43c26b762f0f0a223f0492d9c2de022fb8945e057f43bb7aab798ee9a25efa", 37),
}

print("\nForensic Manifest Verification:")
for path_str, (exp_hash, exp_count) in forensic_manifest.items():
    p = Path(path_str)
    act_hash = hashlib.sha256(p.read_bytes()).hexdigest()
    act_count = len(json.loads(p.read_text(encoding="utf-8")))
    assert act_hash == exp_hash
    assert act_count == exp_count
    print(f"  {path_str:45s}: MATCH ({act_hash}) | N={act_count}")
