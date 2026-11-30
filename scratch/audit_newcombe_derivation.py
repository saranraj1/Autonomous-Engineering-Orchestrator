"""Auditing exact mathematical derivation of Newcombe Paired Score Method (1998)."""

import json
import math
import scipy.stats as stats

with open("scratch/phase75_int5_validation_raw.json", "r") as f:
    raw = json.load(f)

# Reconstruct the 15 matched pairs
# Control: task 2i-1 (val-task-01, 03, 05, ..., 29)
# Treatment: task 2i (val-task-02, 04, 06, ..., 30)
pairs = []
for i in range(1, 16):
    c_task = next(d for d in raw if d["task_id"] == f"val-task-{(2*i-1):02d}")
    t_task = next(d for d in raw if d["task_id"] == f"val-task-{(2*i):02d}")
    pairs.append((c_task, t_task))

# Cell counts
a = sum(1 for c, t in pairs if c["final_success"] and t["final_success"])     # Both pass
b = sum(1 for c, t in pairs if c["final_success"] and not t["final_success"]) # Ctrl pass, Treat fail
c = sum(1 for c, t in pairs if not c["final_success"] and t["final_success"]) # Ctrl fail, Treat pass
d = sum(1 for c, t in pairs if not c["final_success"] and not t["final_success"]) # Both fail

n = len(pairs)
print(f"Matched pairs: {n}")
print(f"Cell counts: a={a}, b={b}, c={c}, d={d}")
assert a == 11 and b == 0 and c == 3 and d == 1 and n == 15

# Proportions
p1 = (a + c) / n  # Treatment proportion = 14/15 = 0.933333
p2 = (a + b) / n  # Control proportion = 11/15 = 0.733333
delta = p1 - p2   # Difference = 3/15 = 0.200000

print(f"p1 (Treatment): {p1:.6f} ({a+c}/{n})")
print(f"p2 (Control): {p2:.6f} ({a+b}/{n})")
print(f"Delta: {delta:.6f} (+{delta*100:.2f}%)")

# 1. Exact McNemar
p_mcnemar_one = stats.binom.cdf(b, b + c, 0.5)
p_mcnemar_two = 2 * p_mcnemar_one
print(f"\nMcNemar one-sided exact p: {p_mcnemar_one:.6f} (0.125000)")
print(f"McNemar two-sided exact p: {p_mcnemar_two:.6f} (0.250000)")

# 2. Wald Paired CI
# Formula: Delta +/- z * sqrt( (b + c - (b - c)^2 / n) / n^2 )
z = 1.959963984540054
se_wald = math.sqrt((b + c - ((b - c)**2) / n) / (n**2))
wald_lower = delta - z * se_wald
wald_upper = delta + z * se_wald
print(f"\nWald SE: {se_wald:.6f}")
print(f"Wald 95% CI: [{wald_lower*100:.4f}%, {wald_upper*100:.4f}%]")

# 3. Newcombe Paired Score Interval (Method 10, Statistics in Medicine 1998)
# Step A: Compute Wilson score intervals for marginal proportions p1 and p2
def wilson_interval(k, n_tot, z_val=1.959963984540054):
    p_hat = k / n_tot
    denom = 1 + (z_val**2) / n_tot
    center = (p_hat + (z_val**2) / (2 * n_tot)) / denom
    half_width = (z_val * math.sqrt(p_hat * (1 - p_hat) / n_tot + (z_val**2) / (4 * (n_tot**2)))) / denom
    return center - half_width, center + half_width

l1, u1 = wilson_interval(a + c, n, z)
l2, u2 = wilson_interval(a + b, n, z)

print(f"\nWilson 95% CI for p1 (Treatment): [{l1:.6f}, {u1:.6f}] -> [{l1*100:.2f}%, {u1*100:.2f}%]")
print(f"Wilson 95% CI for p2 (Control): [{l2:.6f}, {u2:.6f}] -> [{l2*100:.2f}%, {u2*100:.2f}%]")

# Step B: Compute sample phi correlation coefficient
# phi = (a*d - b*c) / sqrt((a+b)(c+d)(a+c)(b+d))
phi_num = a * d - b * c # 11*1 - 0*3 = 11
phi_den = math.sqrt((a + b) * (c + d) * (a + c) * (b + d)) # sqrt(11 * 4 * 14 * 1) = sqrt(616) = 24.819347
phi = phi_num / phi_den
print(f"Phi coefficient: {phi:.6f} ({phi_num} / {phi_den:.6f})")

# Step C: Combine marginal Wilson limits using phi correlation
# Lower limit L = delta - sqrt((p1 - l1)^2 + (u2 - p2)^2 - 2*phi*(p1 - l1)*(u2 - p2))
# Upper limit U = delta + sqrt((u1 - p1)^2 + (p2 - l2)^2 - 2*phi*(u1 - p1)*(p2 - l2))
term_l = (p1 - l1)**2 + (u2 - p2)**2 - 2 * phi * (p1 - l1) * (u2 - p2)
term_u = (u1 - p1)**2 + (p2 - l2)**2 - 2 * phi * (u1 - p1) * (p2 - l2)

l_newcombe = delta - math.sqrt(max(0.0, term_l))
u_newcombe = delta + math.sqrt(max(0.0, term_u))

print(f"Newcombe Method 10 Lower Bound: {l_newcombe*100:.4f}%")
print(f"Newcombe Method 10 Upper Bound: {u_newcombe*100:.4f}%")
print(f"Newcombe Method 10 95% CI: [{l_newcombe*100:.2f}%, {u_newcombe*100:.2f}%]")
