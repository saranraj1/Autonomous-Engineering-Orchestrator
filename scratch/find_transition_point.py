import json

data = json.load(open("scratch/phase8d_attempt7_raw.json", "r", encoding="utf-8"))

print(f"{'Run':<4} {'Task ID':<26} {'Final':<6} {'Invs':<5} {'Latencies (s)':<25} {'Out Tokens'}")
print("=" * 80)

for i, obs in enumerate(data):
    t = obs["telemetry"]
    invs = t.get("invocations", [])
    lats = [round(inv["latency_ms"] / 1000.0, 2) for inv in invs]
    out_toks = [inv["output_tokens"] for inv in invs]
    print(f"{i+1:<4} {t['task_id']:<26} {str(t['final_success']):<6} {len(invs):<5} {str(lats):<25} {out_toks}")
