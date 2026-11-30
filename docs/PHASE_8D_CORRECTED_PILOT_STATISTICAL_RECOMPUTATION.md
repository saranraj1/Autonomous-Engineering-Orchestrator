# Phase 8D Corrected Pilot Statistical Recomputation

**Recomputation Date**: `2026-08-22`  
**Authoritative Raw Data**: `scratch/phase8d_corrected_raw.json`  
**Recomputed Artifact**: `scratch/phase8d_corrected_recomputed_metrics.json`  
**Protocol**: `Phase-8.1-Hardened`  

---

## 1. Summary Metrics Recomputation

Recomputed independently from the 45 raw JSON records in `scratch/phase8d_corrected_raw.json`:

| Metric | Condition A | Condition B | Condition C |
| :--- | :---: | :---: | :---: |
| **Tasks Evaluated ($N$)** | 15 | 15 | 15 |
| **First-Pass Success** | 0 / 15 (0.0%) | 0 / 15 (0.0%) | 0 / 15 (0.0%) |
| **Repair Attempts ($K \le 1$)** | 15 / 15 (100.0%) | 15 / 15 (100.0%) | 15 / 15 (100.0%) |
| **Repair Success** | 0 / 15 (0.0%) | 0 / 15 (0.0%) | 0 / 15 (0.0%) |
| **Final Task PASS** | **0 / 15 (0.0%)** | **0 / 15 (0.0%)** | **0 / 15 (0.0%)** |
| **Total Tokens** | 12,494 | 26,152 | 18,958 |
| **Mean Tokens / Task** | 832.93 | 1,743.47 | 1,263.87 |
| **Total Cost (USD)** | $0.06206 | $0.12127 | $0.08349 |
| **Mean Cost / Task** | $0.00414 | $0.00808 | $0.00557 |
| **Total Wall-Clock Latency**| 582.41s | 761.63s | 657.16s |
| **Mean Latency / Task** | 38.83s | 50.78s | 43.81s |

---

## 2. Standard 2x2 Contingency Table Recomputation

In standard statistical and epidemiological 2x2 contingency table notation where Binary $1 = \text{PASS}$ and $0 = \text{FAIL}$:
- **$a = (1, 1)$**: Both Baseline and Comparison PASS (Success, Success)
- **$b = (1, 0)$**: Baseline PASS, Comparison FAIL (Success, Failure)
- **$c = (0, 1)$**: Baseline FAIL, Comparison PASS (Failure, Success)
- **$d = (0, 0)$**: Both Baseline and Comparison FAIL (Failure, Failure)

### Recomputed Comparison Tables:

#### 1. Condition B vs Condition A (Primary Comparison)
- $a = 0$ (Both Pass)
- $b = 0$ (Condition A only)
- $c = 0$ (Condition B only)
- $d = 15$ (Both Fail)
- **Discordant Pairs ($b + c$)**: 0
- **Paired Risk Difference ($\Delta_{B-A}$)**: $0.0000$ ($0.0\%$)
- **Exact Two-Sided McNemar $p$-value**: $p = 1.0000$
- **Newcombe Paired Score 95% CI**: $[-0.2039, +0.2039]$

#### 2. Condition C vs Condition A (Secondary Comparison)
- $a = 0, b = 0, c = 0, d = 15$
- **Discordant Pairs**: 0
- **Paired Risk Difference ($\Delta_{C-A}$)**: $0.0000$ ($0.0\%$)
- **Exact Two-Sided McNemar $p$-value**: $p = 1.0000$
- **Newcombe Paired Score 95% CI**: $[-0.2039, +0.2039]$

#### 3. Condition B vs Condition C (Secondary Comparison)
- $a = 0, b = 0, c = 0, d = 15$
- **Discordant Pairs**: 0
- **Paired Risk Difference ($\Delta_{B-C}$)**: $0.0000$ ($0.0\%$)
- **Exact Two-Sided McNemar $p$-value**: $p = 1.0000$
- **Newcombe Paired Score 95% CI**: $[-0.2039, +0.2039]$

---

## 3. Mathematical Consistency Confirmation
- The earlier notation listing $a=15, d=0$ in `phase8d_corrected_analysis.json` was an inverted cell labeling index artifact in the script generator.
- Under rigorous mathematical standard notation ($d = \text{Both Fail} = 15$), all totals ($a+b+c+d = 15$), marginal probabilities ($p_1 = 0.0, p_2 = 0.0$), risk differences ($\Delta = 0.0\%$), and confidence bounds are completely verified and mathematically consistent.
