import json
import hashlib
from pathlib import Path

raw_path = Path("scratch/phase8d_corrected_raw.json")
data = json.loads(raw_path.read_text(encoding="utf-8"))
raw_bytes = raw_path.read_bytes()
sha256 = hashlib.sha256(raw_bytes).hexdigest()

print("Total observations:", len(data))
print("Dataset SHA256:", sha256)

tasks = set()
conditions = set()
cells = set()
infra_failures = 0
task_failures = 0
budget_exhaustions = 0
security_violations = 0
passes = 0
matrix = {}

required_telemetry_fields = [
    "experiment_id",
    "task_id",
    "task_spec_id",
    "condition",
    "task_class",
    "first_pass_success",
    "final_success",
    "failure_class",
    "failure_taxonomy",
    "infrastructure_failure",
    "abort_reason",
    "experimental_failure_tag",
    "repair_attempted",
    "repair_success",
    "human_intervention",
    "security_violation",
    "budget_exhausted",
    "wall_clock_ms",
    "model_invocation_count",
    "total_input_tokens",
    "total_output_tokens",
    "estimated_cost",
    "cost_provenance",
    "token_provenance",
    "latency_provenance",
    "verification_duration_ms",
    "communication_count",
    "reviewer_verdict",
    "planner_present",
    "invocations",
    "ledger_entries",
]

missing_fields_count = 0

for r in data:
    tel = r.get("telemetry", {})
    for field in required_telemetry_fields:
        if field not in tel:
            print(f"Missing field {field} in {r.get('task_id')}")
            missing_fields_count += 1

    t_id = tel.get("task_spec_id")
    cond = tel.get("condition")
    tasks.add(t_id)
    conditions.add(cond)
    cell = (t_id, cond)
    if cell in cells:
        print("DUPLICATE CELL:", cell)
    cells.add(cell)

    if t_id not in matrix:
        matrix[t_id] = {}

    success = tel.get("final_success", False)
    matrix[t_id][cond] = "PASS" if success else "FAIL"

    if success:
        passes += 1
    else:
        task_failures += 1

    if tel.get("infrastructure_failure", False) or r.get("status") == "ABORTED_PROVIDER_FAILURE":
        infra_failures += 1
    if tel.get("budget_exhausted", False):
        budget_exhaustions += 1
    if tel.get("security_violation", False):
        security_violations += 1

print("Unique tasks:", len(tasks))
print("Unique conditions:", sorted(list(conditions)))
print("Unique cells:", len(cells))
print("Missing required fields count:", missing_fields_count)
print("Passes:", passes)
print("Task failures:", task_failures)
print("Infrastructure failures:", infra_failures)
print("Budget exhaustions:", budget_exhaustions)
print("Security violations:", security_violations)

print("\nCompletion Matrix:")
for t in sorted(matrix.keys()):
    row_str = " | ".join([f"{c}: {matrix[t].get(c, 'MISSING')}" for c in sorted(conditions)])
    print(f"{t}: {row_str}")

# Check breakdown by condition
print("\nMetrics by Condition:")
for c in sorted(conditions):
    cond_runs = [r for r in data if r["telemetry"]["condition"] == c]
    c_passes = sum(1 for r in cond_runs if r["telemetry"]["final_success"])
    c_fails = sum(1 for r in cond_runs if not r["telemetry"]["final_success"])
    c_budget = sum(1 for r in cond_runs if r["telemetry"]["budget_exhausted"])
    c_tokens = sum(r["telemetry"]["total_input_tokens"] + r["telemetry"]["total_output_tokens"] for r in cond_runs)
    c_cost = sum(r["telemetry"]["estimated_cost"] for r in cond_runs)
    c_time = sum(r["telemetry"]["wall_clock_ms"] / 1000.0 for r in cond_runs)
    print(f"  {c}: N={len(cond_runs)} | Passes={c_passes} | Fails={c_fails} | BudgetExhausted={c_budget} | Tokens={c_tokens} | Cost=${c_cost:.4f} | WallClock={c_time:.1f}s")

# Also verify forensic files are still intact
forensic_files = {
    "scratch/phase8d_pilot_raw.json": "decc14ddfe51f6205b6c036b2d6b00b993ef7fa0f1f109c268d6820070c373c0",
    "scratch/phase8d_partial_21_forensic_raw.json": "0c565781cc4d346d464b2fe27766dbfc1b4784767a17be5ab52d6ec3cd017fc2",
    "scratch/phase8d_partial_17_forensic_raw.json": "58fac15d53112ccb8203d124160816adb4e4862792094cb3b5ed1979f21dedf4",
}

print("\nForensic Checksums:")
for path_str, exp_hash in forensic_files.items():
    p = Path(path_str)
    act_hash = hashlib.sha256(p.read_bytes()).hexdigest()
    match = act_hash == exp_hash
    print(f"  {path_str}: {'MATCH' if match else 'MISMATCH'} ({act_hash})")
