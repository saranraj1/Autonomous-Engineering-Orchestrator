import json
import math
import scipy.stats as stats

with open("scratch/phase75_int5_validation_raw.json", "r") as f:
    data = json.load(f)

print(f"Total raw executions: {len(data)}")

controls = [d for d in data if d["condition"] == "CONTROL"]
treatments = [d for d in data if d["condition"] == "TREATMENT"]

print(f"Control count: {len(controls)}, Treatment count: {len(treatments)}")

# Check matched specifications
# Pair up by index: 0,1 ; 2,3 ; 4,5 ; ... (or val-task-01, 02; 03, 04...)
pairs = []
for i in range(0, len(data), 2):
    c = data[i]
    t = data[i+1]
    pairs.append((c, t))

print(f"Matched pairs: {len(pairs)}")

concordant_pass = sum(1 for c, t in pairs if c["final_success"] and t["final_success"])
concordant_fail = sum(1 for c, t in pairs if not c["final_success"] and not t["final_success"])
b_discordant = sum(1 for c, t in pairs if c["final_success"] and not t["final_success"])
c_discordant = sum(1 for c, t in pairs if not c["final_success"] and t["final_success"])

print("\n--- PAIRED 2x2 TABLE (McNemar) ---")
print(f"Control PASS, Treatment PASS: {concordant_pass}")
print(f"Control PASS, Treatment FAIL (b): {b_discordant}")
print(f"Control FAIL, Treatment PASS (c): {c_discordant}")
print(f"Control FAIL, Treatment FAIL: {concordant_fail}")

# Exact McNemar:
# Binomial test with n = b + c = 3, p = 0.5, observed = 0 (or 3)
n_disc = b_discordant + c_discordant
p_mcnemar_one_sided = stats.binom.cdf(min(b_discordant, c_discordant), n_disc, 0.5)
p_mcnemar_two_sided = 2 * p_mcnemar_one_sided

print(f"\nMcNemar n_discordant = {n_disc}")
print(f"McNemar one-sided p: {p_mcnemar_one_sided:.4f}")
print(f"McNemar two-sided p: {p_mcnemar_two_sided:.4f}")

# Fisher's Exact Test on Independent Contingency Table
# Control: PASS = 11, FAIL = 4
# Treatment: PASS = 14, FAIL = 1
# Table: [[11, 4], [14, 1]]
fisher_table = [
    [sum(1 for c in controls if c["final_success"]), sum(1 for c in controls if not c["final_success"])],
    [sum(1 for t in treatments if t["final_success"]), sum(1 for t in treatments if not t["final_success"])],
]
print("\n--- INDEPENDENT 2x2 TABLE (Fisher Sensitivity) ---")
print(f"Table: {fisher_table}")
res_fisher_2sided = stats.fisher_exact(fisher_table, alternative="two-sided")
res_fisher_greater = stats.fisher_exact(fisher_table, alternative="greater")
res_fisher_less = stats.fisher_exact(fisher_table, alternative="less")
print(f"Fisher's Exact Odds Ratio: {res_fisher_2sided.statistic:.4f}")
print(f"Fisher's Exact Two-Sided p: {res_fisher_2sided.pvalue:.4f}")
print(f"Fisher's Exact One-Sided (less/greater) p: {res_fisher_less.pvalue:.4f} / {res_fisher_greater.pvalue:.4f}")

# Paired Confidence Interval for Difference in Proportions (p_t - p_c = 14/15 - 11/15 = 3/15 = 0.20)
# Method: Wald paired CI and Tango / Newcombe score method
p_diff = (c_discordant - b_discordant) / len(pairs)
# Standard error for paired difference: sqrt((b + c - (b - c)^2 / n) / n^2)
se_paired = math.sqrt((b_discordant + c_discordant - ((b_discordant - c_discordant)**2) / len(pairs)) / (len(pairs)**2))
ci_lower_wald = p_diff - 1.96 * se_paired
ci_upper_wald = p_diff + 1.96 * se_paired
print(f"\nPaired Difference: {p_diff:.4f} (+{p_diff*100:.2f} pp)")
print(f"Paired SE: {se_paired:.4f}")
print(f"Wald Paired 95% CI: [{ci_lower_wald*100:.2f}%, {ci_upper_wald*100:.2f}%]")

# Newcombe paired score CI:
# Individual Wilson score CIs for p1 and p2:
def wilson_score_interval(x, n, conf=0.95):
    z = 1.95996
    p = x / n
    denom = 1 + z**2 / n
    center = (p + z**2 / (2*n)) / denom
    spread = (z * math.sqrt(p * (1 - p) / n + z**2 / (4 * n**2))) / denom
    return center - spread, center + spread

l1, u1 = wilson_score_interval(14, 15)
l2, u2 = wilson_score_interval(11, 15)
# Newcombe method 10 for paired data:
# phi = (ad - bc) / sqrt((a+b)(c+d)(a+c)(b+d))
# For paired table: a=11, b=0, c=3, d=1
a_p = concordant_pass
b_p = b_discordant
c_p = c_discordant
d_p = concordant_fail
phi = (a_p*d_p - b_p*c_p) / math.sqrt((a_p+b_p)*(c_p+d_p)*(a_p+c_p)*(b_p+d_p)) if (a_p+b_p)*(c_p+d_p)*(a_p+c_p)*(b_p+d_p) > 0 else 0.0
# Newcombe lower & upper:
# L = p_diff - sqrt((p1 - l1)^2 + (u2 - p2)^2 - 2*phi*(p1 - l1)*(u2 - p2))
p1 = 14/15
p2 = 11/15
l_newcombe = p_diff - math.sqrt((p1 - l1)**2 + (u2 - p2)**2 - 2 * phi * (p1 - l1) * (u2 - p2))
u_newcombe = p_diff + math.sqrt((u1 - p1)**2 + (p2 - l2)**2 - 2 * phi * (u1 - p1) * (p2 - l2))
print(f"Newcombe Paired 95% CI: [{l_newcombe*100:.2f}%, {u_newcombe*100:.2f}%]")

# Provenance Check
token_provs = set(d["token_provenance"] for d in data)
cost_provs = set(d["cost_provenance"] for d in data)
latency_provs = set(d["latency_provenance"] for d in data)
print(f"\nToken Provenances in raw data: {token_provs}")
print(f"Cost Provenances in raw data: {cost_provs}")
print(f"Latency Provenances in raw data: {latency_provs}")

# Treatment Failures & Recovery Breakdown
t_first_pass_fails = [t for t in treatments if not t["first_pass_success"]]
print(f"\nTreatment 1st-Pass Failures: {len(t_first_pass_fails)} ({[t['task_id'] for t in t_first_pass_fails]})")
t_recovered = [t for t in t_first_pass_fails if t["final_success"]]
print(f"Treatment Recovered: {len(t_recovered)} ({[t['task_id'] for t in t_recovered]})")
t_unrecovered = [t for t in t_first_pass_fails if not t["final_success"]]
print(f"Treatment Unrecovered: {len(t_unrecovered)} ({[t['task_id'] for t in t_unrecovered]})")
