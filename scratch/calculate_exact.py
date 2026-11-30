import scipy.stats as stats

# Independent 2x2 table
# Row 1: Control (11 Pass, 4 Fail)
# Row 2: Treatment (14 Pass, 1 Fail)
table = [[11, 4], [14, 1]]
res_2sided = stats.fisher_exact(table, alternative="two-sided")
res_less = stats.fisher_exact(table, alternative="less")
res_greater = stats.fisher_exact(table, alternative="greater")

print(f"Table: {table}")
print(f"Odds ratio: {res_2sided.statistic:.4f} (Inverted: {1/res_2sided.statistic:.4f})")
print(f"Two-sided Fisher p: {res_2sided.pvalue:.4f}")
print(f"One-sided Fisher p (less): {res_less.pvalue:.4f}")
print(f"One-sided Fisher p (greater): {res_greater.pvalue:.4f}")

# Recompute McNemar for b=0, c=3
# b=0, c=3, n=3
res_binom_two = stats.binomtest(k=0, n=3, p=0.5, alternative="two-sided")
res_binom_one = stats.binomtest(k=0, n=3, p=0.5, alternative="less")
print(f"\nExact McNemar for b=0, c=3:")
print(f"Two-sided McNemar p: {res_binom_two.pvalue:.4f}")
print(f"One-sided McNemar p: {res_binom_one.pvalue:.4f}")
