"""Calculate exact statistical power and detectable effect sizes for paired binary McNemar testing.

Parameters:
alpha = 0.05 (two-sided)
power = 0.80 (target power)
N = [15, 30, 60, 90, 120]
"""

import math
import scipy.stats as stats

def mcnemar_power(n_pairs, p_b, p_c, alpha=0.05):
    """Compute asymptotic power for McNemar test given discordant probabilities p_b and p_c.
    
    p_b = P(Control PASS, Treatment FAIL) [regressions]
    p_c = P(Control FAIL, Treatment PASS) [improvements]
    Delta = p_c - p_b
    n_disc = n_pairs * (p_b + p_c)
    """
    delta = p_c - p_b
    p_disc = p_b + p_c
    if p_disc == 0 or delta == 0:
        return 0.0
    
    z_alpha = stats.norm.ppf(1 - alpha / 2) # 1.96 for alpha=0.05
    
    # Under H0, var0(Delta) = p_disc / n_pairs
    # Under H1, var1(Delta) = (p_disc - delta**2) / n_pairs
    se0 = math.sqrt(p_disc / n_pairs)
    se1 = math.sqrt((p_disc - delta**2) / n_pairs)
    
    # Non-centrality parameter
    crit_val = z_alpha * se0
    # Power = P(|Z| > crit_val) under H1
    z_upper = (delta - crit_val) / se1
    z_lower = (-delta - crit_val) / se1
    power = stats.norm.cdf(z_upper) + stats.norm.cdf(z_lower)
    return power

def find_minimum_detectable_delta(n_pairs, p_b=0.02, target_power=0.80, alpha=0.05):
    """Find minimum delta = p_c - p_b to achieve target_power at given N and baseline regression rate p_b."""
    for delta_int in range(1, 100):
        delta = delta_int / 100.0
        p_c = p_b + delta
        if p_c > 1.0:
            break
        pwr = mcnemar_power(n_pairs, p_b, p_c, alpha)
        if pwr >= target_power:
            return delta, pwr
    return None, None

print("================================================================================")
print("STATISTICAL POWER & MINIMUM DETECTABLE EFFECT SIZE FOR MATCHED PAIRS (ALPHA=0.05)")
print("================================================================================")
for N in [15, 30, 60, 90, 120]:
    delta_80, pwr_80 = find_minimum_detectable_delta(N, p_b=0.03, target_power=0.80)
    pwr_20pp = mcnemar_power(N, p_b=0.03, p_c=0.23) # Delta = +20 pp
    pwr_15pp = mcnemar_power(N, p_b=0.03, p_c=0.18) # Delta = +15 pp
    pwr_10pp = mcnemar_power(N, p_b=0.03, p_c=0.13) # Delta = +10 pp
    print(f"N = {N:3d} matched pairs:")
    print(f"  - Min Detectable Delta (80% Power): +{delta_80*100:.1f} pp (Actual Power: {pwr_80*100:.1f}%)" if delta_80 else "  - Min Detectable Delta (80% Power): > 90 pp")
    print(f"  - Power for +20.0 pp gain: {pwr_20pp*100:.1f}%")
    print(f"  - Power for +15.0 pp gain: {pwr_15pp*100:.1f}%")
    print(f"  - Power for +10.0 pp gain: {pwr_10pp*100:.1f}%")
print("================================================================================")
