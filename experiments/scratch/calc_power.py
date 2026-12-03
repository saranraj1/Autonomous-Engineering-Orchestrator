import math

def binom_pmf(k, n, p):
    return math.comb(n, k) * (p ** k) * ((1.0 - p) ** (n - k))

def binom_test_pvalue_exact(k, n, p0=0.5):
    # Two-sided exact binomial test (doubling min(tail) or summing probabilities <= pmf(k))
    # Standard exact test: sum of pmf(i, n, p0) for all i where pmf(i, n, p0) <= pmf(k, n, p0) + 1e-12
    rel_tol = 1e-12
    pmf_k = binom_pmf(k, n, p0)
    p_val = 0.0
    for i in range(n + 1):
        pmf_i = binom_pmf(i, n, p0)
        if pmf_i <= pmf_k * (1.0 + rel_tol):
            p_val += pmf_i
    return min(1.0, p_val)

def mcnemar_exact_power(n, p10, p01, alpha=0.05):
    p_disc = p10 + p01
    if p_disc == 0:
        return 0.0
    theta = p01 / p_disc # probability of success for condition B given discordance
    power = 0.0
    for d in range(1, n + 1):
        p_d = binom_pmf(d, n, p_disc)
        rej_prob = 0.0
        for k in range(d + 1):
            pval = binom_test_pvalue_exact(k, d, 0.5)
            if pval <= alpha + 1e-12:
                rej_prob += binom_pmf(k, d, theta)
        power += p_d * rej_prob
    return power

print("McNemar Exact Power Calculations:")
print("=" * 80)
print(f"{'N':>3} | {'p10':>5} | {'p01':>5} | {'Diff':>5} | {'p_disc':>6} | {'Unadj (a=0.05)':>15} | {'Holm-1 (a=0.0167)':>18} | {'Holm-2 (a=0.025)':>17}")
print("-" * 80)

scenarios = [
    # N=30
    (30, 0.05, 0.30),
    (30, 0.067, 0.317), # diff=0.25, p_disc=0.384
    (30, 0.05, 0.35), # diff=0.30, p_disc=0.40
    (30, 0.033, 0.366), # diff=0.333, p_disc=0.40
    (30, 0.05, 0.40), # diff=0.35, p_disc=0.45
    (30, 0.033, 0.433), # diff=0.40, p_disc=0.466
    # N=45
    (45, 0.05, 0.30), # diff=0.25, p_disc=0.35
    (45, 0.067, 0.317), # diff=0.25, p_disc=0.384
    (45, 0.05, 0.35), # diff=0.30, p_disc=0.40
    (45, 0.033, 0.366), # diff=0.333, p_disc=0.40
    (45, 0.05, 0.40), # diff=0.35, p_disc=0.45
    # N=60
    (60, 0.05, 0.30), # diff=0.25, p_disc=0.35
    (60, 0.067, 0.317), # diff=0.25, p_disc=0.384
    (60, 0.05, 0.35), # diff=0.30, p_disc=0.40
]

for n, p10, p01 in scenarios:
    diff = p01 - p10
    p_disc = p10 + p01
    pow_unadj = mcnemar_exact_power(n, p10, p01, alpha=0.05)
    pow_holm1 = mcnemar_exact_power(n, p10, p01, alpha=0.05 / 3.0)
    pow_holm2 = mcnemar_exact_power(n, p10, p01, alpha=0.05 / 2.0)
    print(f"{n:>3} | {p10:>5.3f} | {p01:>5.3f} | {diff:>5.3f} | {p_disc:>6.3f} | {pow_unadj:>14.3f}% | {pow_holm1:>17.3f}% | {pow_holm2:>16.3f}%")
