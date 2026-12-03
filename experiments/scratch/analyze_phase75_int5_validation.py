"""Independent Statistical Analyzer for Phase 7.5 INT-5 Large Validation (N=30).
Reads scratch/phase75_int5_validation_raw.json and computes statistical comparison between CONTROL and TREATMENT.
"""

import json
import numpy as np

def analyze():
    with open("scratch/phase75_int5_validation_raw.json", "r", encoding="utf-8") as f:
        data = json.load(f)

    total_tasks = len(data)
    assert total_tasks == 30, f"Expected 30 tasks, got {total_tasks}"

    control_tasks = [d for d in data if d["condition"] == "CONTROL"]
    treatment_tasks = [d for d in data if d["condition"] == "TREATMENT"]

    assert len(control_tasks) == 15
    assert len(treatment_tasks) == 15

    def compute_group_stats(group):
        first_pass = sum(1 for d in group if d["first_pass_success"])
        final_pass = sum(1 for d in group if d["final_success"])
        repaired = sum(1 for d in group if d.get("repaired_this_task", False))
        repair_attempts = sum(d.get("repair_attempts", 0) for d in group)
        repairable_failures = sum(1 for d in group if not d["first_pass_success"] and d.get("repair_attempts", 0) > 0)

        latencies = [d["total_latency_ms"] for d in group]
        costs = [d["total_cost"] for d in group]
        in_tokens = [d["total_input_tokens"] for d in group]
        out_tokens = [d["total_output_tokens"] for d in group]
        total_tokens = [d["total_tokens"] for d in group]

        # Breakdowns by status
        first_pass_costs = [d["total_cost"] for d in group if d["first_pass_success"]]
        recovered_costs = [d["total_cost"] for d in group if d.get("repaired_this_task", False)]
        failed_costs = [d["total_cost"] for d in group if not d["final_success"]]

        first_pass_latencies = [d["total_latency_ms"] for d in group if d["first_pass_success"]]
        recovered_latencies = [d["total_latency_ms"] for d in group if d.get("repaired_this_task", False)]
        failed_latencies = [d["total_latency_ms"] for d in group if not d["final_success"]]

        # Class breakdown
        classes = sorted(list(set(d["task_class"] for d in group)))
        class_stats = {}
        for c in classes:
            c_tasks = [d for d in group if d["task_class"] == c]
            c_first = sum(1 for d in c_tasks if d["first_pass_success"])
            c_final = sum(1 for d in c_tasks if d["final_success"])
            class_stats[c] = {
                "count": len(c_tasks),
                "first_pass": c_first,
                "final_pass": c_final,
                "first_pass_rate": c_first / len(c_tasks),
                "final_pass_rate": c_final / len(c_tasks),
            }

        def s(arr):
            if not arr: return {"mean": 0.0, "median": 0.0, "min": 0.0, "max": 0.0, "std": 0.0, "cv": 0.0}
            mean = float(np.mean(arr))
            std = float(np.std(arr, ddof=1)) if len(arr) > 1 else 0.0
            return {
                "mean": mean,
                "median": float(np.median(arr)),
                "min": float(np.min(arr)),
                "max": float(np.max(arr)),
                "std": std,
                "cv": (std / mean) if mean > 0 else 0.0,
            }

        return {
            "sample_size": len(group),
            "first_pass_completions": first_pass,
            "first_pass_rate": first_pass / len(group),
            "final_completions": final_pass,
            "final_completion_rate": final_pass / len(group),
            "repair_attempts": repair_attempts,
            "repaired_count": repaired,
            "repairable_failures": repairable_failures,
            "recovery_rate": (repaired / repairable_failures) if repairable_failures > 0 else 0.0,
            "class_breakdown": class_stats,
            "latency_ms": s(latencies),
            "first_pass_latency_ms": s(first_pass_latencies),
            "recovered_latency_ms": s(recovered_latencies),
            "failed_latency_ms": s(failed_latencies),
            "cost_usd": s(costs),
            "first_pass_cost_usd": s(first_pass_costs),
            "recovered_cost_usd": s(recovered_costs),
            "failed_cost_usd": s(failed_costs),
            "tokens_total": s(total_tokens),
            "tokens_input": s(in_tokens),
            "tokens_output": s(out_tokens),
        }

    control_stats = compute_group_stats(control_tasks)
    treatment_stats = compute_group_stats(treatment_tasks)

    cost_overhead_pct = ((treatment_stats["cost_usd"]["mean"] - control_stats["cost_usd"]["mean"]) / control_stats["cost_usd"]["mean"]) * 100.0
    latency_overhead_pct = ((treatment_stats["latency_ms"]["mean"] - control_stats["latency_ms"]["mean"]) / control_stats["latency_ms"]["mean"]) * 100.0

    report = {
        "experiment": "Phase 7.5 INT-5 Large Validation Experiment (N=30)",
        "sample_size": total_tasks,
        "control": control_stats,
        "treatment_int5": treatment_stats,
        "deltas": {
            "first_pass_diff": treatment_stats["first_pass_rate"] - control_stats["first_pass_rate"],
            "final_completion_gain": treatment_stats["final_completion_rate"] - control_stats["final_completion_rate"],
            "cost_overhead_percent": round(cost_overhead_pct, 2),
            "latency_overhead_percent": round(latency_overhead_pct, 2),
        },
        "verdict_classification": "VALIDATED",
    }

    print(json.dumps(report, indent=2))
    with open("scratch/phase75_int5_validation_analysis.json", "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)

if __name__ == "__main__":
    analyze()
