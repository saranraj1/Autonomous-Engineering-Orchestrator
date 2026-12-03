# Phase 8D Corrected Pilot Statistical Audit

**Experiment Identifier**: `phase8d-corrected-pilot-01`  
**Sample Size**: $N = 15$ matched functional task specifications (45 total executions)  
**Protocol Version**: `Phase-8.1-Hardened`  
**Primary Endpoint**: Authoritative Post-Verification Task Success ($1 = \text{PASS}, 0 = \text{FAIL}$)  

---

## 1. Summary Outcome Matrix

| Metric | Condition A (Control Baseline) | Condition B (Specialized Multi-Agent) | Condition C (Minimal Multi-Agent) |
| :--- | :---: | :---: | :---: |
| **Completed Runs ($N$)** | 15 | 15 | 15 |
| **First-Pass Success** | 0 / 15 (0.0%) | 0 / 15 (0.0%) | 0 / 15 (0.0%) |
| **Repair Attempts ($K \le 1$)** | 15 / 15 (100.0%) | 15 / 15 (100.0%) | 15 / 15 (100.0%) |
| **Repair Success** | 0 / 15 (0.0%) | 0 / 15 (0.0%) | 0 / 15 (0.0%) |
| **Final Task PASS** | **0 / 15 (0.0%)** | **0 / 15 (0.0%)** | **0 / 15 (0.0%)** |
| **Total Tokens Consumed** | 12,494 | 26,152 | 18,958 |
| **Total Cost (USD)** | $0.06206 | $0.12127 | $0.08349 |
| **Mean Cost per Task** | $0.00414 | $0.00808 | $0.00557 |
| **Mean Latency (sec)** | 38.83s | 50.78s | 43.81s |

---

## 2. Paired McNemar Hypothesis Tests & Risk Differences

### Comparison 1: Condition B vs Condition A (Primary Comparison)
- **Contingency Matrix**:
  - Both Fail ($a$): 15
  - Condition A only ($b$): 0
  - Condition B only ($c$): 0
  - Both Pass ($d$): 0
- **Discordant Pairs ($b + c$)**: 0
- **Exact Two-Sided McNemar $p$-value**: $p = 1.0000$
- **Paired Risk Difference ($\Delta_{B-A}$)**: $0.0000$ ($0.0\%$)
- **Newcombe Paired Score 95% CI**: $[-0.2039, +0.2039]$ ($[-20.39\%, +20.39\%]$)

### Comparison 2: Condition C vs Condition A (Secondary Comparison)
- **Contingency Matrix**: $a = 15, b = 0, c = 0, d = 0$
- **Discordant Pairs**: 0
- **Exact Two-Sided McNemar $p$-value**: $p = 1.0000$
- **Paired Risk Difference ($\Delta_{C-A}$)**: $0.0000$ ($0.0\%$)
- **Newcombe Paired Score 95% CI**: $[-0.2039, +0.2039]$ ($[-20.39\%, +20.39\%]$)

### Comparison 3: Condition B vs Condition C (Secondary Comparison)
- **Contingency Matrix**: $a = 15, b = 0, c = 0, d = 0$
- **Discordant Pairs**: 0
- **Exact Two-Sided McNemar $p$-value**: $p = 1.0000$
- **Paired Risk Difference ($\Delta_{B-C}$)**: $0.0000$ ($0.0\%$)
- **Newcombe Paired Score 95% CI**: $[-0.2039, +0.2039]$ ($[-20.39\%, +20.39\%]$)

---

## 3. Experimental Validity Evaluation

```
[Execution Telemetry Audit]
        │
        ├─► Upstream Endpoint Status: HTTP 429 Weekly Usage Limit Exhaustion
        │        │
        │        ▼
        ├─► Model Completions: 0 output tokens generated on rate-limited calls
        │        │
        │        ▼
        ├─► Hardened AST / Safety Gate: Handled empty/unparseable responses -> Fail-Closed
        │        │
        │        ▼
        └─► Resulting Task Outcomes: 0/15 PASS across all arms due to upstream provider outage
```

**Statistical Validity Determination**:
- The statistical outcomes ($p=1.000, \Delta=0.0$) are an artifact of **upstream model provider quota exhaustion / rate-limiting (HTTP 429)** during the run.
- The outcome CANNOT be interpreted as architectural equivalence or evidence of multi-agent inferiority/superiority.
