import math
import scipy.stats as stats

# Check binomtest for k=0, n=1 and k=1, n=1
res1 = stats.binomtest(k=1, n=1, p=0.5, alternative="two-sided")
print(f"binomtest(k=1, n=1, p=0.5): p-value = {res1.pvalue}")
res0 = stats.binomtest(k=0, n=1, p=0.5, alternative="two-sided")
print(f"binomtest(k=0, n=1, p=0.5): p-value = {res0.pvalue}")

# Hand derivation of exact binomial p-value:
# For n = 1, under H0: p = 0.5:
# P(X = 0) = 0.5
# P(X = 1) = 0.5
# For k = 0, two-sided p-value = P(X <= 0) + P(X >= 1) = 0.5 + 0.5 = 1.0
# For k = 1, two-sided p-value = P(X >= 1) + P(X <= 0) = 0.5 + 0.5 = 1.0
print("Hand derivation for n=1: p = 1.000000")

# For n = 0 (b=0, c=0):
# No discordant pairs exist. Null hypothesis of marginal symmetry cannot be tested/no discrepancy observed.
# By convention in exact McNemar test, p = 1.000000.
print("Hand derivation for n=0: 0 discordant pairs, p = 1.000000")

# Check Newcombe paired score interval calculation details:
def wilson(k, n, z=1.959963984540054):
    p = k / n
    denom = 1 + z**2 / n
    center = (p + z**2 / (2*n)) / denom
    hw = (z * math.sqrt(p*(1-p)/n + z**2/(4*n**2))) / denom
    return center - hw, center + hw

# Wilson intervals:
l_6, u_6 = wilson(6, 15)
l_5, u_5 = wilson(5, 15)
print(f"Wilson 95% for 6/15: [{l_6:.6f}, {u_6:.6f}]")
print(f"Wilson 95% for 5/15: [{l_5:.6f}, {u_5:.6f}]")

# Newcombe for A vs C (a=5, b=1, c=0, d=9):
# p1 = (a+b)/15 = 6/15 = 0.4000
# p2 = (a+c)/15 = 5/15 = 0.333333
# delta = p2 - p1 = -1/15 = -0.066667
# phi = (5*9 - 1*0) / sqrt(6 * 9 * 5 * 10) = 45 / sqrt(2700) = 45 / 51.961524 = 0.8660254
phi_num = 45
phi_den = math.sqrt(6 * 9 * 5 * 10)
phi = phi_num / phi_den
delta = 5/15 - 6/15
l1, u1 = l_6, u_6 # for p1 (0.4)
l2, u2 = l_5, u_5 # for p2 (0.3333)

term_l = (5/15 - l2)**2 + (u1 - 6/15)**2 - 2 * phi * (5/15 - l2) * (u1 - 6/15)
term_u = (u2 - 5/15)**2 + (6/15 - l1)**2 - 2 * phi * (u2 - 5/15) * (6/15 - l1)
lower = delta - math.sqrt(term_l)
upper = delta + math.sqrt(term_u)
print(f"Newcombe Method 10 CI for RD(C - A): [{lower:.6f}, {upper:.6f}]")
print(f"Newcombe Method 10 CI for RD(A - C): [{-upper:.6f}, {-lower:.6f}]")
