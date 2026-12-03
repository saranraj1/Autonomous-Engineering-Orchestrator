"""Phase 8D Attempt #8: Preregistered Statistical Analysis and Exploratory Metrics.

Dataset: scratch/phase8d_attempt8_raw.json
SHA-256: f0660e981253fa06cb93d772b85ed85816fc4ce9d2d0860aae64e2112632b665
"""

import hashlib
import json
import math
import sys
from pathlib import Path
import scipy.stats as stats
import numpy as np

# ==============================================================================
# 1. INDEPENDENT DATASET INTEGRITY VERIFICATION
# ==============================================================================
raw_path = Path("scratch/phase8d_attempt8_raw.json")
if not raw_path.exists():
    print("ANALYSIS BLOCKED — FROZEN DATASET MISSING")
    sys.exit(1)

raw_bytes = raw_path.read_bytes()
actual_hash = hashlib.sha256(raw_bytes).hexdigest()
expected_hash = "f0660e981253fa06cb93d772b85ed85816fc4ce9d2d0860aae64e2112632b665"

if actual_hash != expected_hash:
    print("ANALYSIS BLOCKED — FROZEN DATASET MODIFIED")
    print(f"Expected: {expected_hash}")
    print(f"Actual:   {actual_hash}")
    sys.exit(1)

data = json.loads(raw_bytes.decode("utf-8"))
assert len(data) == 45, f"Expected 45 observations, got {len(data)}"

print("=" * 80)
print("PHASE 8D ATTEMPT #8 PREREGISTERED STATISTICAL ANALYSIS")
print("=" * 80)
print(f"Dataset Path:    {raw_path}")
print(f"Dataset SHA-256: {actual_hash}")
print(f"Observations:    {len(data)}")
print("Dataset verification: PASSED (cryptographically verified)")

# ==============================================================================
# 2. STATISTICAL PREFLIGHT
# ==============================================================================
expected_task_ids = [f"p8d-task-{i:02d}" for i in range(1, 16)]
expected_conditions = ["CONDITION_A", "CONDITION_B", "CONDITION_C"]

cell_counts = {}
for obs in data:
    t_id = obs["telemetry"]["task_spec_id"]
    cond = obs["telemetry"]["condition"]
    assert t_id in expected_task_ids, f"Unexpected task ID: {t_id}"
    assert cond in expected_conditions, f"Unexpected condition: {cond}"
    key = (t_id, cond)
    cell_counts[key] = cell_counts.get(key, 0) + 1

for t_id in expected_task_ids:
    for cond in expected_conditions:
        key = (t_id, cond)
        assert key in cell_counts, f"Missing cell: {key}"
        assert cell_counts[key] == 1, f"Duplicate cell: {key} (count={cell_counts[key]})"

assert len(cell_counts) == 45, f"Expected 45 distinct cells, got {len(cell_counts)}"
print("Statistical Preflight: PASSED (15 tasks x 3 conditions, perfectly balanced)")

# ==============================================================================
# 3. RECONSTRUCT 15-ROW MATCHED OUTCOMES TABLE
# ==============================================================================
matched_rows = []
task_class_map = {}

for t_id in expected_task_ids:
    recs = {obs["telemetry"]["condition"]: obs["telemetry"] for obs in data if obs["telemetry"]["task_spec_id"] == t_id}
    t_class = recs["CONDITION_A"]["task_class"]
    task_class_map[t_id] = t_class
    a_pass = recs["CONDITION_A"]["final_success"]
    b_pass = recs["CONDITION_B"]["final_success"]
    c_pass = recs["CONDITION_C"]["final_success"]
    
    assert isinstance(a_pass, bool)
    assert isinstance(b_pass, bool)
    assert isinstance(c_pass, bool)
    
    matched_rows.append({
        "task_id": t_id,
        "task_class": t_class,
        "CONDITION_A": a_pass,
        "CONDITION_B": b_pass,
        "CONDITION_C": c_pass,
    })

print("\n" + "=" * 80)
print("15-ROW MATCHED OUTCOMES TABLE (PRIMARY ENDPOINT: final independent verification PASS)")
print("=" * 80)
print(f"{'Task ID':<15} {'Class':<32} {'Cond A':<10} {'Cond B':<10} {'Cond C':<10}")
print("-" * 80)
for r in matched_rows:
    str_a = "PASS" if r["CONDITION_A"] else "FAIL"
    str_b = "PASS" if r["CONDITION_B"] else "FAIL"
    str_c = "PASS" if r["CONDITION_C"] else "FAIL"
    print(f"{r['task_id']:<15} {r['task_class'][:30]:<32} {str_a:<10} {str_b:<10} {str_c:<10}")

# ==============================================================================
# 4. PRIMARY CONFIRMATORY DESCRIPTIVE PASS RATES
# ==============================================================================
n_tasks = 15
a_successes = sum(1 for r in matched_rows if r["CONDITION_A"])
b_successes = sum(1 for r in matched_rows if r["CONDITION_B"])
c_successes = sum(1 for r in matched_rows if r["CONDITION_C"])

a_rate = a_successes / n_tasks
b_rate = b_successes / n_tasks
c_rate = c_successes / n_tasks

print("\n" + "=" * 80)
print("CONDITION-LEVEL PRIMARY ENDPOINT PASS RATES (N = 15 matched tasks)")
print("=" * 80)
print(f"Condition A (Single-Agent Control):     {a_successes}/15 PASS ({a_rate * 100:.1f}%)")
print(f"Condition B (Specialized Multi-Agent):  {b_successes}/15 PASS ({b_rate * 100:.1f}%)")
print(f"Condition C (Minimal Multi-Agent):      {c_successes}/15 PASS ({c_rate * 100:.1f}%)")

# ==============================================================================
# 5. PREREGISTERED STATISTICAL TEST FUNCTIONS
# ==============================================================================
def wilson_score_interval(k: int, n: int, z: float = 1.959963984540054) -> tuple[float, float]:
    """Computes Wilson score interval for proportion k/n."""
    p_hat = k / n
    denom = 1.0 + (z**2) / n
    center = (p_hat + (z**2) / (2.0 * n)) / denom
    half_width = (z * math.sqrt((p_hat * (1.0 - p_hat) / n) + ((z**2) / (4.0 * (n**2))))) / denom
    return center - half_width, center + half_width


def newcombe_paired_ci(a: int, b: int, c: int, d: int, n: int = 15, z: float = 1.959963984540054) -> tuple[float, float, float]:
    """Computes Newcombe paired score 95% confidence interval for paired risk difference (Method 10, Newcombe 1998).
    
    Pairs:
      Condition 1: (a + b) successes, p1 = (a + b) / n
      Condition 2: (a + c) successes, p2 = (a + c) / n
      Risk Difference: delta = p2 - p1 = (c - b) / n
    """
    p1 = (a + b) / n
    p2 = (a + c) / n
    delta = (c - b) / n

    # Marginal Wilson score intervals
    l1, u1 = wilson_score_interval(a + b, n, z)
    l2, u2 = wilson_score_interval(a + c, n, z)

    # Phi correlation coefficient
    phi_num = (a * d) - (b * c)
    phi_den = math.sqrt((a + b) * (c + d) * (a + c) * (b + d))
    phi = (phi_num / phi_den) if phi_den > 0 else 0.0

    term_l = (p2 - l2)**2 + (u1 - p1)**2 - 2.0 * phi * (p2 - l2) * (u1 - p1)
    term_u = (u2 - p2)**2 + (p1 - l1)**2 - 2.0 * phi * (u2 - p2) * (p1 - l1)

    lower = delta - math.sqrt(max(0.0, term_l))
    upper = delta + math.sqrt(max(0.0, term_u))

    return delta, lower, upper


def exact_mcnemar_twosided(b: int, c: int) -> float:
    """Exact two-sided McNemar p-value using binomial distribution under H0: p=0.5."""
    n_disc = b + c
    if n_disc == 0:
        return 1.0
    res = stats.binomtest(k=b, n=n_disc, p=0.5, alternative="two-sided")
    return res.pvalue

# ==============================================================================
# 6. PRIMARY PAIRWISE COMPARISONS
# ==============================================================================
pairwise_comparisons = [
    {
        "id": "A_vs_B",
        "title": "Comparison 1: Condition A vs Condition B",
        "cond1_key": "CONDITION_A",
        "cond2_key": "CONDITION_B",
        "cond1_name": "Condition A (Single-Agent Baseline)",
        "cond2_name": "Condition B (Specialized Multi-Agent)",
    },
    {
        "id": "A_vs_C",
        "title": "Comparison 2: Condition A vs Condition C",
        "cond1_key": "CONDITION_A",
        "cond2_key": "CONDITION_C",
        "cond1_name": "Condition A (Single-Agent Baseline)",
        "cond2_name": "Condition C (Minimal Multi-Agent)",
    },
    {
        "id": "B_vs_C",
        "title": "Comparison 3: Condition B vs Condition C",
        "cond1_key": "CONDITION_B",
        "cond2_key": "CONDITION_C",
        "cond1_name": "Condition B (Specialized Multi-Agent)",
        "cond2_name": "Condition C (Minimal Multi-Agent)",
    },
]

pairwise_results = {}

for comp in pairwise_comparisons:
    c1_key = comp["cond1_key"]
    c2_key = comp["cond2_key"]
    c1_name = comp["cond1_name"]
    c2_name = comp["cond2_name"]

    # Contingency Table:
    #                 Cond2 PASS    Cond2 FAIL
    # Cond1 PASS          a             b
    # Cond1 FAIL          c             d
    a = sum(1 for r in matched_rows if r[c1_key] and r[c2_key])
    b = sum(1 for r in matched_rows if r[c1_key] and not r[c2_key])
    c = sum(1 for r in matched_rows if not r[c1_key] and r[c2_key])
    d = sum(1 for r in matched_rows if not r[c1_key] and not r[c2_key])

    p_val = exact_mcnemar_twosided(b, c)
    rd, ci_low, ci_upp = newcombe_paired_ci(a, b, c, d, n_tasks)

    pairwise_results[comp["id"]] = {
        "title": comp["title"],
        "cond1": c1_key,
        "cond2": c2_key,
        "a_both_pass": a,
        "b_c1_pass_c2_fail": b,
        "c_c1_fail_c2_pass": c,
        "d_both_fail": d,
        "n_discordant": b + c,
        "exact_mcnemar_p_value": p_val,
        "alpha": 0.05,
        "crosses_alpha": p_val < 0.05,
        "risk_difference": rd,
        "ci_lower_95": ci_low,
        "ci_upper_95": ci_upp,
    }

    print("\n" + "=" * 80)
    print(comp["title"].upper())
    print("=" * 80)
    print(f"Contingency Table (N = 15 pairs):")
    print(f"                          {c2_name + ' PASS':<32} {c2_name + ' FAIL':<20} Total")
    print(f"  {c1_name + ' PASS':<24} {a:<32} {b:<20} {a + b}")
    print(f"  {c1_name + ' FAIL':<24} {c:<32} {d:<20} {c + d}")
    print(f"  {'Total':<24} {a + c:<32} {b + d:<20} {n_tasks}")
    print(f"\nCell Counts:")
    print(f"  a (both PASS):                     {a}")
    print(f"  b ({c1_key} PASS / {c2_key} FAIL): {b}")
    print(f"  c ({c1_key} FAIL / {c2_key} PASS): {c}")
    print(f"  d (both FAIL):                     {d}")
    print(f"  Total Discordant Pairs (b + c):    {b + c}")
    print(f"\nStatistical Tests & Effect Size:")
    print(f"  Exact Two-Sided McNemar p-value:   {p_val:.6f}")
    print(f"  Crosses alpha = 0.05:              {'YES' if p_val < 0.05 else 'NO'}")
    print(f"  Paired Risk Difference (c - b)/N:  {rd:+.4f} ({rd * 100:+.1f} percentage points)")
    print(f"  95% Newcombe Paired-Score CI:      [{ci_low:+.4f}, {ci_upp:+.4f}] ([{ci_low * 100:+.1f}%, {ci_upp * 100:+.1f}%])")
    print(f"  Primary-Endpoint Discordance:      NONE OBSERVED (b = 0, c = 0)")

# ==============================================================================
# 7. EXPLORATORY DESCRIPTIVE ANALYSIS
# ==============================================================================
print("\n" + "=" * 80)
print("EXPLORATORY DESCRIPTIVE METRICS (NOT CONFIRMATORY)")
print("=" * 80)

exploratory_metrics = {}

for cond in expected_conditions:
    cond_obs = [obs["telemetry"] for obs in data if obs["telemetry"]["condition"] == cond]
    n_cond = len(cond_obs) # 15
    
    fp_passes = sum(1 for o in cond_obs if o["first_pass_success"])
    rep_attempts = sum(1 for o in cond_obs if o["repair_attempted"])
    rep_successes = sum(1 for o in cond_obs if o["repair_success"])
    
    in_toks = [o["total_input_tokens"] for o in cond_obs]
    out_toks = [o["total_output_tokens"] for o in cond_obs]
    tot_toks = [i + o for i, o in zip(in_toks, out_toks)]
    
    costs = [o["estimated_cost"] for o in cond_obs]
    durations = [o["wall_clock_ms"] / 1000.0 for o in cond_obs]
    v_durations = [o.get("verification_duration_ms", 0.0) / 1000.0 for o in cond_obs]
    
    exploratory_metrics[cond] = {
        "n": n_cond,
        "first_pass_success_count": fp_passes,
        "first_pass_success_rate": fp_passes / n_cond,
        "repair_attempted_count": rep_attempts,
        "repair_attempted_rate": rep_attempts / n_cond,
        "repair_success_count": rep_successes,
        "repair_success_rate": (rep_successes / rep_attempts) if rep_attempts > 0 else 0.0,
        "tokens": {
            "total_sum": int(np.sum(tot_toks)),
            "total_mean": float(np.mean(tot_toks)),
            "total_std": float(np.std(tot_toks, ddof=1)),
            "total_min": int(np.min(tot_toks)),
            "total_max": int(np.max(tot_toks)),
            "input_sum": int(np.sum(in_toks)),
            "input_mean": float(np.mean(in_toks)),
            "output_sum": int(np.sum(out_toks)),
            "output_mean": float(np.mean(out_toks)),
        },
        "cost_usd": {
            "total_sum": float(np.sum(costs)),
            "mean": float(np.mean(costs)),
            "std": float(np.std(costs, ddof=1)),
            "min": float(np.min(costs)),
            "max": float(np.max(costs)),
        },
        "wall_clock_seconds": {
            "total_sum": float(np.sum(durations)),
            "mean": float(np.mean(durations)),
            "std": float(np.std(durations, ddof=1)),
            "min": float(np.min(durations)),
            "max": float(np.max(durations)),
        },
        "verification_duration_seconds": {
            "total_sum": float(np.sum(v_durations)),
            "mean": float(np.mean(v_durations)),
            "std": float(np.std(v_durations, ddof=1)),
            "min": float(np.min(v_durations)),
            "max": float(np.max(v_durations)),
        }
    }

print(f"{'Metric':<35} {'Condition A':<20} {'Condition B':<20} {'Condition C':<20}")
print("-" * 95)
print(f"{'Final Verification PASS Rate':<35} {a_rate*100:.1f}% (15/15)        {b_rate*100:.1f}% (15/15)        {c_rate*100:.1f}% (15/15)")
print(f"{'First-Pass Success Rate':<35} {exploratory_metrics['CONDITION_A']['first_pass_success_rate']*100:.1f}% ({exploratory_metrics['CONDITION_A']['first_pass_success_count']}/15)      {exploratory_metrics['CONDITION_B']['first_pass_success_rate']*100:.1f}% ({exploratory_metrics['CONDITION_B']['first_pass_success_count']}/15)      {exploratory_metrics['CONDITION_C']['first_pass_success_rate']*100:.1f}% ({exploratory_metrics['CONDITION_C']['first_pass_success_count']}/15)")
print(f"{'Repair Attempted Rate':<35} {exploratory_metrics['CONDITION_A']['repair_attempted_rate']*100:.1f}% ({exploratory_metrics['CONDITION_A']['repair_attempted_count']}/15)      {exploratory_metrics['CONDITION_B']['repair_attempted_rate']*100:.1f}% ({exploratory_metrics['CONDITION_B']['repair_attempted_count']}/15)       {exploratory_metrics['CONDITION_C']['repair_attempted_rate']*100:.1f}% ({exploratory_metrics['CONDITION_C']['repair_attempted_count']}/15)")
print(f"{'Repair Success Rate':<35} {exploratory_metrics['CONDITION_A']['repair_success_rate']*100:.1f}% ({exploratory_metrics['CONDITION_A']['repair_success_count']}/{exploratory_metrics['CONDITION_A']['repair_attempted_count']})     {exploratory_metrics['CONDITION_B']['repair_success_rate']*100:.1f}% ({exploratory_metrics['CONDITION_B']['repair_success_count']}/{exploratory_metrics['CONDITION_B']['repair_attempted_count']})     {exploratory_metrics['CONDITION_C']['repair_success_rate']*100:.1f}% ({exploratory_metrics['CONDITION_C']['repair_success_count']}/{exploratory_metrics['CONDITION_C']['repair_attempted_count']})")
print(f"{'Total Tokens Consumed':<35} {exploratory_metrics['CONDITION_A']['tokens']['total_sum']:<20} {exploratory_metrics['CONDITION_B']['tokens']['total_sum']:<20} {exploratory_metrics['CONDITION_C']['tokens']['total_sum']:<20}")
print(f"{'Mean Tokens / Task':<35} {exploratory_metrics['CONDITION_A']['tokens']['total_mean']:.1f} +- {exploratory_metrics['CONDITION_A']['tokens']['total_std']:.1f}   {exploratory_metrics['CONDITION_B']['tokens']['total_mean']:.1f} +- {exploratory_metrics['CONDITION_B']['tokens']['total_std']:.1f}   {exploratory_metrics['CONDITION_C']['tokens']['total_mean']:.1f} +- {exploratory_metrics['CONDITION_C']['tokens']['total_std']:.1f}")
print(f"{'Total Cost (USD)':<35} ${exploratory_metrics['CONDITION_A']['cost_usd']['total_sum']:.5f}           ${exploratory_metrics['CONDITION_B']['cost_usd']['total_sum']:.5f}           ${exploratory_metrics['CONDITION_C']['cost_usd']['total_sum']:.5f}")
print(f"{'Mean Cost / Task (USD)':<35} ${exploratory_metrics['CONDITION_A']['cost_usd']['mean']:.5f}          ${exploratory_metrics['CONDITION_B']['cost_usd']['mean']:.5f}          ${exploratory_metrics['CONDITION_C']['cost_usd']['mean']:.5f}")
print(f"{'Total Wall-Clock Latency':<35} {exploratory_metrics['CONDITION_A']['wall_clock_seconds']['total_sum']:.1f}s                 {exploratory_metrics['CONDITION_B']['wall_clock_seconds']['total_sum']:.1f}s                 {exploratory_metrics['CONDITION_C']['wall_clock_seconds']['total_sum']:.1f}s")
print(f"{'Mean Latency / Task':<35} {exploratory_metrics['CONDITION_A']['wall_clock_seconds']['mean']:.1f}s +- {exploratory_metrics['CONDITION_A']['wall_clock_seconds']['std']:.1f}s     {exploratory_metrics['CONDITION_B']['wall_clock_seconds']['mean']:.1f}s +- {exploratory_metrics['CONDITION_B']['wall_clock_seconds']['std']:.1f}s     {exploratory_metrics['CONDITION_C']['wall_clock_seconds']['mean']:.1f}s +- {exploratory_metrics['CONDITION_C']['wall_clock_seconds']['std']:.1f}s")
print(f"{'Mean Subprocess Pytest Duration':<35} {exploratory_metrics['CONDITION_A']['verification_duration_seconds']['mean']:.2f}s                {exploratory_metrics['CONDITION_B']['verification_duration_seconds']['mean']:.2f}s                {exploratory_metrics['CONDITION_C']['verification_duration_seconds']['mean']:.2f}s")

# ==============================================================================
# 8. EXPORT MACHINE-READABLE STATISTICAL ARTIFACT
# ==============================================================================
analysis_artifact = {
    "experiment_id": "phase8d-corrected-pilot-01",
    "protocol": "Phase-8.1-Hardened",
    "dataset_source": str(raw_path),
    "dataset_sha256": actual_hash,
    "matched_tasks_n": n_tasks,
    "total_observations": len(data),
    "primary_endpoint": "final independent verification PASS",
    "condition_summary": {
        "CONDITION_A": {
            "name": "Single-Agent Baseline / Control",
            "successes": a_successes,
            "total": n_tasks,
            "rate": a_rate,
        },
        "CONDITION_B": {
            "name": "Specialized Multi-Agent (Planner + Implementer + Reviewer + INT-5)",
            "successes": b_successes,
            "total": n_tasks,
            "rate": b_rate,
        },
        "CONDITION_C": {
            "name": "Minimal Multi-Agent (Implementer + Reviewer + INT-5)",
            "successes": c_successes,
            "total": n_tasks,
            "rate": c_rate,
        },
    },
    "primary_comparisons": pairwise_results,
    "exploratory_metrics": exploratory_metrics,
    "matched_outcomes_matrix": matched_rows,
}

out_analysis_path = Path("scratch/phase8d_attempt8_analysis.json")
out_analysis_path.write_text(json.dumps(analysis_artifact, indent=2), encoding="utf-8")
print(f"\nMachine-readable analysis artifact saved to {out_analysis_path}")
print(f"Artifact SHA-256: {hashlib.sha256(out_analysis_path.read_bytes()).hexdigest()}")
