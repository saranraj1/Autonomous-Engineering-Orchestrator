"""Forensic Inspection of scratch/phase8d_corrected_raw.json."""

import json
import math
from pathlib import Path
from typing import Any
from scipy import stats


def run_forensic_audit():
    raw_path = Path("scratch/phase8d_corrected_raw.json")
    raw_data: list[dict[str, Any]] = json.loads(raw_path.read_text(encoding="utf-8"))

    print(f"Total raw records loaded: {len(raw_data)}")

    invocations_summary = {
        "total_invocations": 0,
        "successful_invocations": 0,
        "zero_output_invocations": 0,
        "rate_limited_or_error_invocations": 0,
        "invocations_by_role": {},
    }

    per_task_forensics = []

    for idx, run in enumerate(raw_data, 1):
        tel = run["telemetry"]
        cond = tel["condition"]
        task_id = tel["task_id"]
        task_spec_id = tel["task_spec_id"]
        task_class = tel["task_class"]
        first_pass = tel["first_pass_success"]
        final_pass = tel["final_success"]
        repair_att = tel["repair_attempted"]
        repair_succ = tel["repair_success"]
        fc = tel["failure_class"]
        in_tokens = tel["total_input_tokens"]
        out_tokens = tel["total_output_tokens"]
        cost = tel["estimated_cost"]
        dur_ms = tel["wall_clock_ms"]
        invocations = tel.get("invocations", [])

        inv_count = len(invocations)
        invocations_summary["total_invocations"] += inv_count

        inv_details = []
        for inv in invocations:
            role = inv.get("role", "UNKNOWN")
            invocations_summary["invocations_by_role"][role] = invocations_summary["invocations_by_role"].get(role, 0) + 1

            in_t = inv.get("input_tokens", 0)
            out_t = inv.get("output_tokens", 0)
            lat_ms = inv.get("latency_ms", 0.0)

            if out_t == 0:
                invocations_summary["zero_output_invocations"] += 1
            else:
                invocations_summary["successful_invocations"] += 1

            inv_details.append({
                "role": role,
                "input_tokens": in_t,
                "output_tokens": out_t,
                "latency_ms": lat_ms,
            })

        per_task_forensics.append({
            "index": idx,
            "task_spec_id": task_spec_id,
            "condition": cond,
            "task_class": task_class,
            "first_pass_success": first_pass,
            "final_success": final_pass,
            "repair_attempted": repair_att,
            "repair_success": repair_succ,
            "failure_class": fc,
            "input_tokens": in_tokens,
            "output_tokens": out_tokens,
            "cost_usd": cost,
            "latency_seconds": dur_ms / 1000.0,
            "invocations": inv_details,
        })

    # Detailed metrics per condition
    by_cond = {"CONDITION_A": [], "CONDITION_B": [], "CONDITION_C": []}
    by_task_spec = {}

    for item in per_task_forensics:
        c = item["condition"]
        ts = item["task_spec_id"]
        by_cond[c].append(item)
        if ts not in by_task_spec:
            by_task_spec[ts] = {}
        by_task_spec[ts][c] = item

    cond_metrics = {}
    for c, items in by_cond.items():
        n = len(items)
        final_p = sum(1 for x in items if x["final_success"])
        first_p = sum(1 for x in items if x["first_pass_success"])
        rep_att = sum(1 for x in items if x["repair_attempted"])
        rep_succ = sum(1 for x in items if x["repair_success"])
        in_t = sum(x["input_tokens"] for x in items)
        out_t = sum(x["output_tokens"] for x in items)
        tot_c = sum(x["cost_usd"] for x in items)
        tot_lat = sum(x["latency_seconds"] for x in items)

        cond_metrics[c] = {
            "n": n,
            "first_pass_count": first_p,
            "first_pass_rate": first_p / n,
            "final_pass_count": final_p,
            "final_pass_rate": final_p / n,
            "repair_attempts": rep_att,
            "repair_success": rep_succ,
            "repair_success_rate": (rep_succ / rep_att) if rep_att > 0 else 0.0,
            "total_input_tokens": in_t,
            "total_output_tokens": out_t,
            "total_tokens": in_t + out_t,
            "mean_tokens_per_task": (in_t + out_t) / n,
            "total_cost_usd": tot_c,
            "mean_cost_usd": tot_c / n,
            "total_latency_seconds": tot_lat,
            "mean_latency_seconds": tot_lat / n,
        }

    # Recompute Contingency Tables under STANDARD 2x2 NOTATION:
    # Standard 2x2 notation:
    # a = (+, +) Both Pass (Success, Success)
    # b = (+, -) Baseline Pass, Comparison Fail
    # c = (-, +) Baseline Fail, Comparison Pass
    # d = (-, -) Both Fail (Failure, Failure)
    def compute_standard_contingency(baseline_cond: str, comp_cond: str):
        a = 0  # Both Pass
        b = 0  # Baseline Pass, Comp Fail
        c = 0  # Baseline Fail, Comp Pass
        d = 0  # Both Fail

        for ts, cond_map in by_task_spec.items():
            base_pass = cond_map[baseline_cond]["final_success"]
            comp_pass = cond_map[comp_cond]["final_success"]

            if base_pass and comp_pass:
                a += 1
            elif base_pass and not comp_pass:
                b += 1
            elif not base_pass and comp_pass:
                c += 1
            else:
                d += 1

        p_base = (a + b) / 15.0
        p_comp = (a + c) / 15.0
        risk_diff = p_comp - p_base
        disc = b + c
        mcnemar_p = float(stats.binomtest(min(b, c), disc, 0.5, alternative="two-sided").pvalue) if disc > 0 else 1.0

        # Wilson score intervals
        z = stats.norm.ppf(0.975)
        # Baseline
        denom1 = 1 + z**2 / 15
        center1 = (p_base + z**2 / 30) / denom1
        half1 = z * math.sqrt((p_base * (1 - p_base) + z**2 / 60) / 15) / denom1
        l1, u1 = max(0.0, center1 - half1), min(1.0, center1 + half1)

        # Comp
        denom2 = 1 + z**2 / 15
        center2 = (p_comp + z**2 / 30) / denom2
        half2 = z * math.sqrt((p_comp * (1 - p_comp) + z**2 / 60) / 15) / denom2
        l2, u2 = max(0.0, center2 - half2), min(1.0, center2 + half2)

        ci_lower = risk_diff - math.sqrt((p_comp - l2)**2 + (u1 - p_base)**2)
        ci_upper = risk_diff + math.sqrt((u2 - p_comp)**2 + (p_base - l1)**2)

        return {
            "standard_2x2_notation": {
                "a_both_pass": a,
                "b_baseline_only": b,
                "c_comp_only": c,
                "d_both_fail": d,
            },
            "discordant_pairs": disc,
            "p_baseline": p_base,
            "p_comparison": p_comp,
            "risk_difference_comp_minus_base": risk_diff,
            "mcnemar_exact_two_sided_p": mcnemar_p,
            "newcombe_95_ci_lower": max(-1.0, ci_lower),
            "newcombe_95_ci_upper": min(1.0, ci_upper),
        }

    paired_b_vs_a = compute_standard_contingency("CONDITION_A", "CONDITION_B")
    paired_c_vs_a = compute_standard_contingency("CONDITION_A", "CONDITION_C")
    paired_b_vs_c = compute_standard_contingency("CONDITION_C", "CONDITION_B")

    forensic_data = {
        "experiment_id": "phase8d-corrected-pilot-01",
        "protocol_version": "Phase-8.1-Hardened",
        "sample_size_n": 15,
        "total_executions": 45,
        "invocations_summary": invocations_summary,
        "condition_metrics": cond_metrics,
        "recomputed_paired_comparisons_standard_2x2": {
            "B_vs_A": paired_b_vs_a,
            "C_vs_A": paired_c_vs_a,
            "B_vs_C": paired_b_vs_c,
        },
        "per_task_records": per_task_forensics,
    }

    out_path = Path("scratch/phase8d_corrected_recomputed_metrics.json")
    out_path.write_text(json.dumps(forensic_data, indent=2), encoding="utf-8")
    print(f"Recomputed metrics saved to {out_path}")
    print(f"Invocations breakdown: {json.dumps(invocations_summary, indent=2)}")


if __name__ == "__main__":
    run_forensic_audit()
