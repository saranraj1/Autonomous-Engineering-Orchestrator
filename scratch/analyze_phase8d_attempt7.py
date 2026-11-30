"""Phase 8E: Formal Preregistered Statistical Analysis of Phase 8D Corrected Pilot (Attempt #7)."""

import hashlib
import json
import math
from pathlib import Path
import scipy.stats as stats

# ==============================================================================
# 1. VERIFY DATASET INTEGRITY
# ==============================================================================
raw_path = Path("scratch/phase8d_attempt7_raw.json")
assert raw_path.exists(), "Dataset file does not exist!"

raw_bytes = raw_path.read_bytes()
actual_hash = hashlib.sha256(raw_bytes).hexdigest()
expected_hash = "c4ff132628bf05a315fde4b94cfe90c6899799adb54d906d46ece9e36a2dffc2"
assert actual_hash == expected_hash, f"Hash mismatch: expected {expected_hash}, got {actual_hash}"

data = json.loads(raw_bytes.decode("utf-8"))
assert len(data) == 45, f"Expected 45 observations, got {len(data)}"

print("DATASET INTEGRITY VERIFIED:")
print(f"  File: {raw_path}")
print(f"  SHA-256: {actual_hash}")
print(f"  Observations: {len(data)}")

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

assert len(cell_counts) == 45, f"Expected 45 distinct (task, condition) cells, got {len(cell_counts)}"
print("\nSTATISTICAL PREFLIGHT PASSED: Exactly 15 matched tasks x 3 conditions, 0 missing, 0 duplicate.")

# ==============================================================================
# 3. RECONSTRUCT 15-ROW MATCHED OUTCOMES
# ==============================================================================
matched_rows = []
for t_id in expected_task_ids:
    recs = {obs["telemetry"]["condition"]: obs["telemetry"] for obs in data if obs["telemetry"]["task_spec_id"] == t_id}
    t_class = recs["CONDITION_A"]["task_class"]
    a_pass = recs["CONDITION_A"]["final_success"]
    b_pass = recs["CONDITION_B"]["final_success"]
    c_pass = recs["CONDITION_C"]["final_success"]
    
    # Invariant: final_success is strictly boolean
    assert isinstance(a_pass, bool)
    assert isinstance(b_pass, bool)
    assert isinstance(c_pass, bool)
    
    matched_rows.append({
        "task_id": t_id,
        "task_class": t_class,
        "A": a_pass,
        "B": b_pass,
        "C": c_pass,
    })

print("\n" + "=" * 80)
print("15-ROW MATCHED OUTCOMES TABLE (PRIMARY ENDPOINT: final_success)")
print("=" * 80)
print(f"{'Task ID':<15} {'Classification':<35} {'Cond A':<10} {'Cond B':<10} {'Cond C':<10}")
print("-" * 80)
for r in matched_rows:
    str_a = "PASS" if r["A"] else "FAIL"
    str_b = "PASS" if r["B"] else "FAIL"
    str_c = "PASS" if r["C"] else "FAIL"
    print(f"{r['task_id']:<15} {r['task_class'][:33]:<35} {str_a:<10} {str_b:<10} {str_c:<10}")

# ==============================================================================
# 4. DESCRIPTIVE RESULTS
# ==============================================================================
n_tasks = len(matched_rows) # 15
a_successes = sum(1 for r in matched_rows if r["A"])
b_successes = sum(1 for r in matched_rows if r["B"])
c_successes = sum(1 for r in matched_rows if r["C"])

a_failures = n_tasks - a_successes
b_failures = n_tasks - b_successes
c_failures = n_tasks - c_successes

a_rate = a_successes / n_tasks
b_rate = b_successes / n_tasks
c_rate = c_successes / n_tasks

print("\n" + "=" * 80)
print("DESCRIPTIVE RESULTS SUMMARY (N = 15)")
print("=" * 80)
print(f"Condition A (Single-Agent Control):     {a_successes}/15 PASS, {a_failures}/15 FAIL ({a_rate * 100:.1f}%)")
print(f"Condition B (Specialized Multi-Agent):  {b_successes}/15 PASS, {b_failures}/15 FAIL ({b_rate * 100:.1f}%)")
print(f"Condition C (Minimal Multi-Agent):      {c_successes}/15 PASS, {c_failures}/15 FAIL ({c_rate * 100:.1f}%)")

# ==============================================================================
# 5. PAIRWISE COMPARISONS & STATISTICAL TESTS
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

    # Newcombe lower and upper limits
    # L = delta - sqrt((p2 - l2)^2 + (u1 - p1)^2 - 2*phi*(p2 - l2)*(u1 - p1))
    # U = delta + sqrt((u2 - p2)^2 + (p1 - l1)^2 - 2*phi*(u2 - p2)*(p1 - l1))
    term_l = (p2 - l2)**2 + (u1 - p1)**2 - 2.0 * phi * (p2 - l2) * (u1 - p1)
    term_u = (u2 - p2)**2 + (p1 - l1)**2 - 2.0 * phi * (u2 - p2) * (p1 - l1)

    lower = delta - math.sqrt(max(0.0, term_l))
    upper = delta + math.sqrt(max(0.0, term_u))

    return delta, lower, upper


def exact_mcnemar_twosided(b: int, c: int) -> float:
    """Exact two-sided McNemar p-value using the binomial distribution under H0: p=0.5."""
    n_disc = b + c
    if n_disc == 0:
        return 1.0
    res = stats.binomtest(k=b, n=n_disc, p=0.5, alternative="two-sided")
    return res.pvalue


pairwise_defs = [
    ("Comparison 1: Condition A vs Condition B", "A", "B", "Single-Agent Control", "Specialized Multi-Agent"),
    ("Comparison 2: Condition A vs Condition C", "A", "C", "Single-Agent Control", "Minimal Multi-Agent"),
    ("Comparison 3: Condition B vs Condition C", "B", "C", "Specialized Multi-Agent", "Minimal Multi-Agent"),
]

for title, c1_key, c2_key, c1_name, c2_name in pairwise_defs:
    print("\n" + "=" * 80)
    print(title.upper())
    print("=" * 80)

    # Contingency Table:
    #                 Cond2 PASS    Cond2 FAIL
    # Cond1 PASS          a             b
    # Cond1 FAIL          c             d
    a = sum(1 for r in matched_rows if r[c1_key] and r[c2_key])
    b = sum(1 for r in matched_rows if r[c1_key] and not r[c2_key])
    c = sum(1 for r in matched_rows if not r[c1_key] and r[c2_key])
    d = sum(1 for r in matched_rows if not r[c1_key] and not r[c2_key])

    print(f"Contingency Table (N = 15 pairs):")
    print(f"                          {c2_name + ' PASS':<26} {c2_name + ' FAIL':<26} Total")
    print(f"  {c1_name + ' PASS':<24} {a:<26} {b:<26} {a + b}")
    print(f"  {c1_name + ' FAIL':<24} {c:<26} {d:<26} {c + d}")
    print(f"  {'Total':<24} {a + c:<26} {b + d:<26} {n_tasks}")

    print(f"\nConcordant / Discordant Breakdown:")
    print(f"  Concordant PASS/PASS:            {a}")
    print(f"  Concordant FAIL/FAIL:            {d}")
    print(f"  Discordant ({c1_key}-pass/{c2_key}-fail, b):    {b}")
    print(f"  Discordant ({c1_key}-fail/{c2_key}-pass, c):    {c}")
    print(f"  Total Discordant Pairs (b + c):  {b + c}")

    # McNemar exact test
    p_val = exact_mcnemar_twosided(b, c)
    crosses_alpha = p_val < 0.05
    decision_str = "REJECT NULL HYPOTHESIS" if crosses_alpha else "FAIL TO REJECT NULL HYPOTHESIS"

    print(f"\nPreregistered Primary Test: Two-Sided Exact McNemar (alpha = 0.05)")
    print(f"  Exact two-sided p-value: {p_val:.6f}")
    print(f"  Crosses alpha = 0.05?    {'YES' if crosses_alpha else 'NO'}")
    print(f"  Statistical Decision:    {decision_str} (alpha = 0.05)")

    # Effect size: paired risk difference
    rd_2_minus_1, ci_low_2_1, ci_upp_2_1 = newcombe_paired_ci(a, b, c, d, n_tasks)
    rd_1_minus_2, ci_low_1_2, ci_upp_1_2 = -rd_2_minus_1, -ci_upp_2_1, -ci_low_2_1

    print(f"\nEffect Size & Confidence Intervals:")
    print(f"  Sign convention: Risk Difference RD({c2_key} - {c1_key}) = ({c2_key}_pass - {c1_key}_pass) / 15 = (c - b) / 15:")
    print(f"    Point estimate: {rd_2_minus_1:+.4f} ({rd_2_minus_1 * 100:+.1f} percentage points)")
    print(f"    Newcombe 95% Paired Score CI: [{ci_low_2_1:+.4f}, {ci_upp_2_1:+.4f}] ([{ci_low_2_1 * 100:+.1f}%, {ci_upp_2_1 * 100:+.1f}%])")
    print(f"  Inverse sign convention: RD({c1_key} - {c2_key}) = (b - c) / 15:")
    print(f"    Point estimate: {rd_1_minus_2:+.4f} ({rd_1_minus_2 * 100:+.1f} percentage points)")
    print(f"    Newcombe 95% Paired Score CI: [{ci_low_1_2:+.4f}, {ci_upp_1_2:+.4f}] ([{ci_low_1_2 * 100:+.1f}%, {ci_upp_1_2 * 100:+.1f}%])")

print("\n" + "=" * 80)
print("ANALYSIS COMPLETED SUCCESSFULLY")
print("=" * 80)
