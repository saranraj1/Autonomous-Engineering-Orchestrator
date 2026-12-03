"""Statistical Analysis Engine for Phase 8D Controlled Live Multi-Agent Pilot.

Computes:
- Completion rates (first-pass, repair, final) for Conditions A, B, C
- Exact McNemar tests (2-sided and 1-sided exact binomial tests) for:
  * Condition B vs Condition A
  * Condition C vs Condition A
  * Condition B vs Condition C
- Newcombe paired score confidence intervals for paired risk differences
- Resource utilization (token counts, latencies, cost) per condition and role
- Failure class distributions
- Outputs results to scratch/phase8d_pilot_analysis.json
"""

import json
import math
from pathlib import Path
from typing import Any
import scipy.stats as stats


def newcombe_paired_ci(a: int, b: int, c: int, d: int, alpha: float = 0.05) -> tuple[float, float]:
    """Calculates Newcombe paired score confidence interval for p1 - p2.
    
    In a 2x2 matched table:
           Treatment +   Treatment -
    Ctrl +     a             b         (a+b)
    Ctrl -     c             d         (c+d)
             (a+c)         (b+d)         N
             
    Here:
    p1 (Treatment) = (a + c) / N
    p2 (Control)   = (a + b) / N
    diff = p1 - p2 = (c - b) / N
    """
    n = a + b + c + d
    if n == 0:
        return (0.0, 0.0)

    z = stats.norm.ppf(1 - alpha / 2)

    p1 = (a + c) / n
    p2 = (a + b) / n

    # Wilson score interval for p1
    denom1 = 1 + z**2 / n
    center1 = (p1 + z**2 / (2 * n)) / denom1
    half1 = (z * math.sqrt((p1 * (1 - p1) + z**2 / (4 * n)) / n)) / denom1
    l1, u1 = max(0.0, center1 - half1), min(1.0, center1 + half1)

    # Wilson score interval for p2
    denom2 = 1 + z**2 / n
    center2 = (p2 + z**2 / (2 * n)) / denom2
    half2 = (z * math.sqrt((p2 * (1 - p2) + z**2 / (4 * n)) / n)) / denom2
    l2, u2 = max(0.0, center2 - half2), min(1.0, center2 + half2)

    # Phi correlation coefficient for paired data
    # phi = (ad - bc) / sqrt((a+b)(c+d)(a+c)(b+d))
    num_phi = a * d - b * c
    denom_phi = math.sqrt((a + b) * (c + d) * (a + c) * (b + d))
    phi = num_phi / denom_phi if denom_phi > 0 else 0.0

    # Lower bound
    diff = p1 - p2
    disc_l = (p1 - l1)**2 + (u2 - p2)**2 - 2 * phi * (p1 - l1) * (u2 - p2)
    disc_l = max(0.0, disc_l)
    l_diff = diff - math.sqrt(disc_l)

    # Upper bound
    disc_u = (u1 - p1)**2 + (p2 - l2)**2 - 2 * phi * (u1 - p1) * (p2 - l2)
    disc_u = max(0.0, disc_u)
    u_diff = diff + math.sqrt(disc_u)

    return (float(l_diff), float(u_diff))


def analyze_phase8d():
    raw_path = Path("scratch/phase8d_pilot_raw.json")
    if not raw_path.exists():
        raise FileNotFoundError("scratch/phase8d_pilot_raw.json not found")

    raw_data = json.loads(raw_path.read_text(encoding="utf-8"))
    print(f"Loaded {len(raw_data)} observations.")

    # Group by task_spec_id
    tasks_by_spec: dict[str, dict[str, Any]] = {}
    cond_counts = {"CONDITION_A": 0, "CONDITION_B": 0, "CONDITION_C": 0}

    for item in raw_data:
        tel = item.get("telemetry", {})
        spec_id = tel.get("task_spec_id", "")
        cond = tel.get("condition", "")
        if not spec_id or not cond:
            continue

        if spec_id not in tasks_by_spec:
            tasks_by_spec[spec_id] = {}
        tasks_by_spec[spec_id][cond] = tel
        cond_counts[cond] = cond_counts.get(cond, 0) + 1

    print(f"Grouped specs: {len(tasks_by_spec)}")
    print(f"Condition counts: {cond_counts}")

    # Aggregates per condition
    stats_per_cond: dict[str, Any] = {}
    for cond in ["CONDITION_A", "CONDITION_B", "CONDITION_C"]:
        tels = [tasks_by_spec[s][cond] for s in tasks_by_spec if cond in tasks_by_spec[s]]
        n = len(tels)
        first_pass_n = sum(1 for t in tels if t.get("first_pass_success", False))
        final_n = sum(1 for t in tels if t.get("final_success", False))
        repair_att_n = sum(1 for t in tels if t.get("repair_attempted", False))
        repair_succ_n = sum(1 for t in tels if t.get("repair_success", False))

        wall_clocks = [t.get("wall_clock_ms", 0.0) / 1000.0 for t in tels]
        costs = [t.get("estimated_cost", 0.0) for t in tels]
        in_tokens = [t.get("total_input_tokens", 0) for t in tels]
        out_tokens = [t.get("total_output_tokens", 0) for t in tels]
        tot_tokens = [in_t + out_t for in_t, out_t in zip(in_tokens, out_tokens)]
        inv_counts = [t.get("model_invocation_count", 0) for t in tels]

        stats_per_cond[cond] = {
            "n": n,
            "first_pass_successes": first_pass_n,
            "first_pass_rate": first_pass_n / n if n > 0 else 0.0,
            "final_successes": final_n,
            "final_success_rate": final_n / n if n > 0 else 0.0,
            "repair_attempts": repair_att_n,
            "repair_successes": repair_succ_n,
            "repair_success_rate": repair_succ_n / repair_att_n if repair_att_n > 0 else 0.0,
            "mean_wall_clock_seconds": float(sum(wall_clocks) / n) if n > 0 else 0.0,
            "mean_cost_usd": float(sum(costs) / n) if n > 0 else 0.0,
            "total_cost_usd": float(sum(costs)),
            "mean_input_tokens": float(sum(in_tokens) / n) if n > 0 else 0.0,
            "mean_output_tokens": float(sum(out_tokens) / n) if n > 0 else 0.0,
            "mean_total_tokens": float(sum(tot_tokens) / n) if n > 0 else 0.0,
            "mean_model_invocations": float(sum(inv_counts) / n) if n > 0 else 0.0,
        }

    # Paired comparisons
    def compute_paired_comparison(ctrl_cond: str, treat_cond: str):
        # 2x2 table:
        # a: ctrl PASS, treat PASS
        # b: ctrl PASS, treat FAIL
        # c: ctrl FAIL, treat PASS
        # d: ctrl FAIL, treat FAIL
        a, b, c, d = 0, 0, 0, 0
        task_pairs = []

        for spec_id, cond_dict in sorted(tasks_by_spec.items()):
            if ctrl_cond in cond_dict and treat_cond in cond_dict:
                ctrl_pass = cond_dict[ctrl_cond].get("final_success", False)
                treat_pass = cond_dict[treat_cond].get("final_success", False)

                if ctrl_pass and treat_pass:
                    a += 1
                elif ctrl_pass and not treat_pass:
                    b += 1
                elif not ctrl_pass and treat_pass:
                    c += 1
                else:
                    d += 1

                task_pairs.append({
                    "task_spec_id": spec_id,
                    f"{ctrl_cond}_final": ctrl_pass,
                    f"{treat_cond}_final": treat_pass,
                })

        n_pairs = a + b + c + d
        discordant_n = b + c

        # Exact binomial McNemar test
        # Under H0, b ~ Binomial(b + c, 0.5)
        if discordant_n > 0:
            p_val_2sided = float(stats.binomtest(c, n=discordant_n, p=0.5, alternative="two-sided").pvalue)
            p_val_greater = float(stats.binomtest(c, n=discordant_n, p=0.5, alternative="greater").pvalue)
        else:
            p_val_2sided = 1.0
            p_val_greater = 1.0

        ci_lower, ci_upper = newcombe_paired_ci(a, b, c, d, alpha=0.05)
        p_treat = (a + c) / n_pairs if n_pairs > 0 else 0.0
        p_ctrl = (a + b) / n_pairs if n_pairs > 0 else 0.0
        diff = p_treat - p_ctrl

        return {
            "control_condition": ctrl_cond,
            "treatment_condition": treat_cond,
            "n_pairs": n_pairs,
            "table_2x2": {
                "both_pass_a": a,
                "ctrl_pass_treat_fail_b": b,
                "ctrl_fail_treat_pass_c": c,
                "both_fail_d": d,
            },
            "p_treatment": p_treat,
            "p_control": p_ctrl,
            "risk_difference": diff,
            "newcombe_95_ci": [ci_lower, ci_upper],
            "mcnemar_exact_p_2sided": p_val_2sided,
            "mcnemar_exact_p_greater": p_val_greater,
            "pairs": task_pairs,
        }

    paired_b_vs_a = compute_paired_comparison("CONDITION_A", "CONDITION_B")
    paired_c_vs_a = compute_paired_comparison("CONDITION_A", "CONDITION_C")
    paired_b_vs_c = compute_paired_comparison("CONDITION_C", "CONDITION_B")

    # Role specific cost & invocation analysis
    role_breakdown: dict[str, Any] = {}
    for item in raw_data:
        tel = item.get("telemetry", {})
        cond = tel.get("condition", "UNKNOWN")
        if cond not in role_breakdown:
            role_breakdown[cond] = {}

        for inv in tel.get("invocations", []):
            r = inv.get("role", "UNKNOWN")
            if r not in role_breakdown[cond]:
                role_breakdown[cond][r] = {
                    "count": 0,
                    "total_cost": 0.0,
                    "total_latency_ms": 0.0,
                    "total_input_tokens": 0,
                    "total_output_tokens": 0,
                }
            role_breakdown[cond][r]["count"] += 1
            role_breakdown[cond][r]["total_cost"] += inv.get("cost", 0.0)
            role_breakdown[cond][r]["total_latency_ms"] += inv.get("latency_ms", 0.0)
            role_breakdown[cond][r]["total_input_tokens"] += inv.get("input_tokens", 0)
            role_breakdown[cond][r]["total_output_tokens"] += inv.get("output_tokens", 0)

    # Compile final analysis output
    analysis_output = {
        "pilot_metadata": {
            "experiment_id": "phase8d-pilot-live-01",
            "protocol_version": "Phase-8.1-Hardened",
            "sample_size_tasks": len(tasks_by_spec),
            "total_executions": len(raw_data),
            "date": "2026-08-21",
        },
        "condition_summary": stats_per_cond,
        "paired_comparisons": {
            "B_vs_A": paired_b_vs_a,
            "C_vs_A": paired_c_vs_a,
            "B_vs_C": paired_b_vs_c,
        },
        "role_breakdown": role_breakdown,
    }

    out_path = Path("scratch/phase8d_pilot_analysis.json")
    out_path.write_text(json.dumps(analysis_output, indent=2), encoding="utf-8")
    print(f"Analysis saved to {out_path}")
    print("\n--- EXECUTIVE SUMMARY ---")
    for cond, s in stats_per_cond.items():
        print(f"{cond}: FirstPass={s['first_pass_rate']*100:.1f}%, Final={s['final_success_rate']*100:.1f}%, MeanCost=${s['mean_cost_usd']:.4f}, MeanTokens={s['mean_total_tokens']:.0f}, MeanTime={s['mean_wall_clock_seconds']:.1f}s")

    print("\n--- PAIRED COMPARISONS (MCNEMAR EXACT) ---")
    for name, comp in [("B vs A", paired_b_vs_a), ("C vs A", paired_c_vs_a), ("B vs C", paired_b_vs_c)]:
        tbl = comp["table_2x2"]
        print(f"{name}: a={tbl['both_pass_a']}, b={tbl['ctrl_pass_treat_fail_b']}, c={tbl['ctrl_fail_treat_pass_c']}, d={tbl['both_fail_d']} | Diff={comp['risk_difference']*100:.1f}% (95% CI: [{comp['newcombe_95_ci'][0]*100:.1f}%, {comp['newcombe_95_ci'][1]*100:.1f}%]) | p_2sided={comp['mcnemar_exact_p_2sided']:.4f}")


if __name__ == "__main__":
    analyze_phase8d()
