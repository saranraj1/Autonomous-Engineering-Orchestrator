import math

n = 15
a = 11 # Ctrl Pass, Treat Pass
b = 0  # Ctrl Pass, Treat Fail
c = 3  # Ctrl Fail, Treat Pass
d = 1  # Ctrl Fail, Treat Fail

diff = (c - b) / n
se_paired = math.sqrt((b + c - ((c - b)**2) / n)) / n
wald_lower = diff - 1.95996 * se_paired
wald_upper = diff + 1.95996 * se_paired

print(f"Paired Difference: {diff:.4f} (+{diff*100:.2f}%)")
print(f"Paired SE: {se_paired:.5f}")
print(f"Wald Paired 95% CI: [{wald_lower*100:.2f}%, {wald_upper*100:.2f}%]")

# Newcombe Paired Score Method
def wilson_score_interval(x, n):
    z = 1.95996
    p = x / n
    denom = 1 + z**2 / n
    center = (p + z**2 / (2*n)) / denom
    spread = (z * math.sqrt(p * (1 - p) / n + z**2 / (4 * n**2))) / denom
    return center - spread, center + spread

p1 = (a + c) / n # 14/15 = 0.9333
p2 = (a + b) / n # 11/15 = 0.7333
l1, u1 = wilson_score_interval(a + c, n)
l2, u2 = wilson_score_interval(a + b, n)

phi = (a * d - b * c) / math.sqrt((a + b) * (c + d) * (a + c) * (b + d))
l_newcombe = diff - math.sqrt((p1 - l1)**2 + (u2 - p2)**2 - 2 * phi * (p1 - l1) * (u2 - p2))
u_newcombe = diff + math.sqrt((u1 - p1)**2 + (p2 - l2)**2 - 2 * phi * (u1 - p1) * (p2 - l2))

print(f"Wilson for p1 (Treatment): [{l1*100:.2f}%, {u1*100:.2f}%]")
print(f"Wilson for p2 (Control): [{l2*100:.2f}%, {u2*100:.2f}%]")
print(f"Phi coefficient: {phi:.4f}")
print(f"Newcombe Paired 95% CI: [{l_newcombe*100:.2f}%, {u_newcombe*100:.2f}%]")
