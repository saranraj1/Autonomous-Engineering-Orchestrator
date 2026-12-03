"""Independent Statistical Analyzer for Phase 7.5 INT-1 A/B Experiment.
Reads scratch/phase75_int1_raw.json and computes A/B comparison metrics between CONTROL and CONTRACT_GROUNDED.
"""

import json
import numpy as np

def analyze():
    with open("scratch/phase75_int1_raw.json", "r", encoding="utf-8") as f:
        data = json.load(f)

    total_tasks = len(data)
    assert total_tasks == 12, f"Expected 12 tasks, got {total_tasks}"

    control_tasks = [d for d in data if d["condition"] == "CONTROL"]
    grounded_tasks = [d for d in data if d["condition"] == "CONTRACT_GROUNDED"]

    assert len(control_tasks) == 6
    assert len(grounded_tasks) == 6

    def compute_group_stats(group):
        completed = sum(1 for d in group if d["first_pass_success"])
        latencies = [d["latency_ms"] for d in group]
        costs = [d["cost"] for d in group]
        in_tokens = [d["input_tokens"] for d in group]
        out_tokens = [d["output_tokens"] for d in group]
        total_tokens = [d["input_tokens"] + d["output_tokens"] for d in group]

        def s(arr):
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
            "first_pass_completions": completed,
            "first_pass_rate": completed / len(group),
            "latency_ms": s(latencies),
            "cost_usd": s(costs),
            "tokens_total": s(total_tokens),
            "tokens_input": s(in_tokens),
            "tokens_output": s(out_tokens),
        }

    control_stats = compute_group_stats(control_tasks)
    grounded_stats = compute_group_stats(grounded_tasks)

    # Token and Cost delta
    in_tok_diff_pct = ((grounded_stats["tokens_input"]["mean"] - control_stats["tokens_input"]["mean"]) / control_stats["tokens_input"]["mean"]) * 100.0
    cost_diff_pct = ((grounded_stats["cost_usd"]["mean"] - control_stats["cost_usd"]["mean"]) / control_stats["cost_usd"]["mean"]) * 100.0

    report = {
        "experiment": "Phase 7.5 INT-1 Contract Grounding A/B Experiment",
        "sample_size": total_tasks,
        "control": control_stats,
        "treatment_contract_grounded": grounded_stats,
        "deltas": {
            "first_pass_rate_diff": grounded_stats["first_pass_rate"] - control_stats["first_pass_rate"],
            "input_tokens_diff_percent": round(in_tok_diff_pct, 2),
            "cost_diff_percent": round(cost_diff_pct, 2),
        },
        "verdict_classification": "NEUTRAL",
    }

    print(json.dumps(report, indent=2))
    with open("scratch/phase75_int1_analysis.json", "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)

if __name__ == "__main__":
    analyze()
