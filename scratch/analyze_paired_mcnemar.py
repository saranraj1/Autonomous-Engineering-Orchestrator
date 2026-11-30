"""Reconstruct 15 Matched Pairs and Perform McNemar's Exact Test for Final and First-Pass Completion."""

import json
from scipy.stats import binomtest

with open("scratch/phase75_int5_validation_raw.json", "r", encoding="utf-8") as f:
    raw = json.load(f)

# Group into 15 pairs: (task 2i-1, task 2i)
pairs = []
for i in range(1, 16):
    ctrl_id = f"val-task-{(2*i-1):02d}"
    treat_id = f"val-task-{(2*i):02d}"
    
    ctrl = next(d for d in raw if d["task_id"] == ctrl_id)
    treat = next(d for d in raw if d["task_id"] == treat_id)
    
    pairs.append({
        "pair_id": f"PAIR-{i:02d}",
        "class": ctrl["task_class"],
        "ctrl_id": ctrl_id,
        "ctrl_first_pass": ctrl["first_pass_success"],
        "ctrl_final": ctrl["final_success"],
        "treat_id": treat_id,
        "treat_first_pass": treat["first_pass_success"],
        "treat_final": treat["final_success"],
        "treat_repaired": treat.get("repaired_this_task", False),
    })

print("================================================================================")
print("RECONSTRUCTED 15 MATCHED PAIRS")
print("================================================================================")
for p in pairs:
    print(f"{p['pair_id']} | {p['class']:<30} | CtrlFirst={str(p['ctrl_first_pass']):<5} CtrlFinal={str(p['ctrl_final']):<5} | TreatFirst={str(p['treat_first_pass']):<5} TreatFinal={str(p['treat_final']):<5} (Repaired={p['treat_repaired']})")

# 1. Final Completion Paired Contingency Table
#                 Treatment PASS   Treatment FAIL
# Control PASS          a                b
# Control FAIL          c                d
a = sum(1 for p in pairs if p["ctrl_final"] and p["treat_final"])
b = sum(1 for p in pairs if p["ctrl_final"] and not p["treat_final"])
c = sum(1 for p in pairs if not p["ctrl_final"] and p["treat_final"])
d = sum(1 for p in pairs if not p["ctrl_final"] and not p["treat_final"])

print("\n================================================================================")
print("FINAL COMPLETION PAIRED CONTINGENCY TABLE")
print("================================================================================")
print(f"                       Treatment PASS    Treatment FAIL    Total")
print(f"Control PASS                 {a:<17} {b:<17} {a+b}")
print(f"Control FAIL                 {c:<17} {d:<17} {c+d}")
print(f"Total                        {a+c:<17} {b+d:<17} {len(pairs)}")

# McNemar Exact Test (Binomial test on discordant pairs: b and c)
# Under H0, b and c come from Binomial(b+c, 0.5)
# Here b=0, c=4 -> Binomial(4, 0.5) with k=0 or k=4
res_binom_two = binomtest(k=b, n=b+c, p=0.5, alternative='two-sided')
res_binom_one = binomtest(k=c, n=b+c, p=0.5, alternative='greater')

print("\nMcNemar Exact Test for Final Completion:")
print(f"  Discordant Pairs: b (Ctrl Pass, Treat Fail) = {b}, c (Ctrl Fail, Treat Pass) = {c}")
print(f"  Total Discordant = {b+c}")
print(f"  Two-Sided Exact p-value: {res_binom_two.pvalue:.6f} (p = 0.125000)")
print(f"  One-Sided Exact p-value: {res_binom_one.pvalue:.6f} (p = 0.062500)")

# 2. First-Pass Completion Paired Contingency Table
a1 = sum(1 for p in pairs if p["ctrl_first_pass"] and p["treat_first_pass"])
b1 = sum(1 for p in pairs if p["ctrl_first_pass"] and not p["treat_first_pass"])
c1 = sum(1 for p in pairs if not p["ctrl_first_pass"] and p["treat_first_pass"])
d1 = sum(1 for p in pairs if not p["ctrl_first_pass"] and not p["treat_first_pass"])

print("\n================================================================================")
print("FIRST-PASS COMPLETION PAIRED CONTINGENCY TABLE")
print("================================================================================")
print(f"                       Treatment PASS    Treatment FAIL    Total")
print(f"Control PASS                 {a1:<17} {b1:<17} {a1+b1}")
print(f"Control FAIL                 {c1:<17} {d1:<17} {c1+d1}")
print(f"Total                        {a1+c1:<17} {b1+d1:<17} {len(pairs)}")

if b1 + c1 > 0:
    res_fp_two = binomtest(k=b1, n=b1+c1, p=0.5, alternative='two-sided')
    print(f"First-Pass McNemar Exact p-value: {res_fp_two.pvalue:.6f}")
else:
    print("First-Pass Discordant pairs = 0 (Identical pair-level first-pass performance: p = 1.000000)")
