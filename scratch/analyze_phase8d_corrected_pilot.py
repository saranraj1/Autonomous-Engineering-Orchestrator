"""Phase 8D Corrected Pilot Statistical Analysis Script.

Protocol: Phase-8.1-Hardened
Input: scratch/phase8d_corrected_raw.json
Output: scratch/phase8d_corrected_analysis.json
"""

import json
import math
from pathlib import Path
from typing import Any
from scipy import stats


def calculate_newcombe_ci(p1: float, p2: float, n: int, b: int, c: int, alpha: float = 0.05) -> tuple[float, float]:
    """Computes the Newcombe paired score confidence interval for risk difference (p2 - p1)."""
    z = stats.norm.ppf(1 - alpha / 2)

    # Wilson score interval for p1
    denom1 = 1 + z**2 / n
    center1 = (p1 + z**2 / (2 * n)) / denom1
    half1 = z * math.sqrt((p1 * (1 - p1) + z**2 / (4 * n)) / n) / denom1
    l1, u1 = max(0.0, center1 - half1), min(1.0, center1 + half1)

    # Wilson score interval for p2
    denom2 = 1 + z**2 / n
    center2 = (p2 + z**2 / (2 * n)) / denom2
    half2 = z * math.sqrt((p2 * (1 - p2) + z**2 / (4 * n)) / n) / denom2
    l2, u2 = max(0.0, center2 - half2), min(1.0, center2 + half2)

    # Correlation term phi
    # For paired binary data: cov = (ad - bc)/n^2 or based on b and c
    # Under Newcombe (1998) Method 10:
    diff = p2 - p1
    # Wilson-based variance term
    w_lower = diff - math.sqrt((p2 - l2)**2 + (u1 - p1)**2 - 2 * ((b + c) / (2 * n)) * (p2 - l2) * (u1 - p1) if (p2 - l2) > 0 and (u1 - p1) > 0 else (p2 - l2)**2 + (u1 - p1)**2)
    w_upper = diff + math.sqrt((u2 - p2)**2 + (p1 - l1)**2 - 2 * ((b + c) / (2 * n)) * (u2 - p2) * (p1 - l1) if (u2 - p2) > 0 and (p1 - l1) > 0 else (u2 - p2)**2 + (p1 - l1)**2)

    return max(-1.0, w_lower), min(1.0, w_upper)


class StatisticalAnalysisRejectedError(ValueError):
    """Raised when statistical analysis is rejected due to infrastructure outage or incomplete sample."""


def validate_dataset_integrity(raw_data: list[dict[str, Any]], planned_n: int = 15) -> None:
    """Rejects datasets invalidated by infrastructure failures, incomplete N, or aborted status."""
    infra_failures = [
        r for r in raw_data
        if r.get("status") == "ABORTED_PROVIDER_FAILURE"
        or r.get("telemetry", {}).get("infrastructure_failure") is True
        or r.get("telemetry", {}).get("failure_class") == "INFRASTRUCTURE_PROVIDER_UNAVAILABLE"
    ]
    if infra_failures:
        raise StatisticalAnalysisRejectedError(
            f"STATISTICAL_ANALYSIS_REJECTED: Dataset contains {len(infra_failures)} infrastructure failure(s). "
            f"McNemar statistical hypothesis testing is strictly prohibited on infrastructure-invalidated pilots."
        )

    if len(raw_data) < planned_n * 3:
        raise StatisticalAnalysisRejectedError(
            f"STATISTICAL_ANALYSIS_REJECTED: Incomplete sample ({len(raw_data)}/45 runs completed)."
        )


def analyze_corrected_pilot(allow_invalid: bool = False):
    raw_path = Path("scratch/phase8d_corrected_raw.json")
    assert raw_path.exists(), "Raw dataset not found!"

    raw_data: list[dict[str, Any]] = json.loads(raw_path.read_text(encoding="utf-8"))
    assert len(raw_data) == 45, f"Expected 45 runs, found {len(raw_data)}"

    if not allow_invalid:
        validate_dataset_integrity(raw_data, planned_n=15)

    # Organize by condition and task
    by_condition: dict[str, list[dict[str, Any]]] = {
        "CONDITION_A": [],
        "CONDITION_B": [],
        "CONDITION_C": [],
    }
    by_task: dict[str, dict[str, dict[str, Any]]] = {}

    for run in raw_data:
        tel = run["telemetry"]
        cond = tel["condition"]
        task_id = tel["task_id"]
        # Strip suffix from task_id to get root task
        base_task = tel["task_spec_id"]

        by_condition[cond].append(run)
        if base_task not in by_task:
            by_task[base_task] = {}
        by_task[base_task][cond] = run

    # 1. Summary statistics per condition
    metrics_by_cond = {}
    for cond, runs in by_condition.items():
        total = len(runs)
        pass_count = sum(1 for r in runs if r["telemetry"]["final_success"])
        first_pass_count = sum(1 for r in runs if r["telemetry"]["first_pass_success"])
        repair_attempts = sum(1 for r in runs if r["telemetry"]["repair_attempted"])
        repair_success = sum(1 for r in runs if r["telemetry"]["repair_success"])
        total_tokens = sum(r["telemetry"]["total_input_tokens"] + r["telemetry"]["total_output_tokens"] for r in runs)
        total_cost = sum(r["telemetry"]["estimated_cost"] for r in runs)
        avg_latency = sum(r["telemetry"]["wall_clock_ms"] / 1000.0 for r in runs) / total

        metrics_by_cond[cond] = {
            "n": total,
            "final_pass": pass_count,
            "pass_rate": pass_count / total,
            "first_pass": first_pass_count,
            "first_pass_rate": first_pass_count / total,
            "repair_attempts": repair_attempts,
            "repair_success": repair_success,
            "repair_success_rate": (repair_success / repair_attempts) if repair_attempts > 0 else 0.0,
            "total_tokens": total_tokens,
            "total_cost": total_cost,
            "mean_cost_per_task": total_cost / total,
            "mean_latency_seconds": avg_latency,
        }

    # 2. Paired Comparisons (B vs A, C vs A, B vs C)
    def compute_contingency(cond1: str, cond2: str):
        # cond1 vs cond2 (cond2 is comparison, cond1 is baseline)
        a = 0  # Both Fail
        b = 0  # Cond1 Pass, Cond2 Fail
        c = 0  # Cond1 Fail, Cond2 Pass
        d = 0  # Both Pass

        for t_id, task_runs in by_task.items():
            r1 = task_runs.get(cond1, {}).get("telemetry", {}).get("final_success", False)
            r2 = task_runs.get(cond2, {}).get("telemetry", {}).get("final_success", False)

            if not r1 and not r2:
                a += 1
            elif r1 and not r2:
                b += 1
            elif not r1 and r2:
                c += 1
            elif r1 and r2:
                d += 1

        p1 = (b + d) / 15.0
        p2 = (c + d) / 15.0
        risk_diff = p2 - p1

        # Exact McNemar Test (two-sided binomial)
        disc = b + c
        if disc == 0:
            mcnemar_p = 1.0
        else:
            mcnemar_p = float(stats.binomtest(min(b, c), disc, 0.5, alternative="two-sided").pvalue)

        ci_lower, ci_upper = calculate_newcombe_ci(p1, p2, 15, b, c)

        return {
            "a_both_fail": a,
            "b_cond1_only": b,
            "c_cond2_only": c,
            "d_both_pass": d,
            "discordant_pairs": disc,
            "p_cond1": p1,
            "p_cond2": p2,
            "risk_difference": risk_diff,
            "mcnemar_exact_p": mcnemar_p,
            "ci_95_lower": ci_lower,
            "ci_95_upper": ci_upper,
        }

    paired_b_vs_a = compute_contingency("CONDITION_A", "CONDITION_B")
    paired_c_vs_a = compute_contingency("CONDITION_A", "CONDITION_C")
    paired_b_vs_c = compute_contingency("CONDITION_C", "CONDITION_B")

    # 3. Failure Classification Breakdown
    failure_classes: dict[str, dict[str, int]] = {
        "CONDITION_A": {},
        "CONDITION_B": {},
        "CONDITION_C": {},
    }
    for run in raw_data:
        cond = run["telemetry"]["condition"]
        fc = run["telemetry"].get("failure_class") or "NONE"
        failure_classes[cond][fc] = failure_classes[cond].get(fc, 0) + 1

    analysis_result = {
        "experiment_id": "phase8d-corrected-pilot-01",
        "sample_size_n": 15,
        "total_executions": 45,
        "condition_metrics": metrics_by_cond,
        "paired_comparisons": {
            "B_vs_A": paired_b_vs_a,
            "C_vs_A": paired_c_vs_a,
            "B_vs_C": paired_b_vs_c,
        },
        "failure_classifications": failure_classes,
    }

    out_analysis_path = Path("scratch/phase8d_corrected_analysis.json")
    out_analysis_path.write_text(json.dumps(analysis_result, indent=2), encoding="utf-8")
    print(f"Statistical analysis saved to {out_analysis_path}")
    print(json.dumps(analysis_result, indent=2))


if __name__ == "__main__":
    analyze_corrected_pilot()
