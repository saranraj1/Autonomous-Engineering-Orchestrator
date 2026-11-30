import json

data = json.load(open("scratch/phase8d_attempt7_raw.json", "r", encoding="utf-8"))

print(f"Total Observations: {len(data)}")

for i, obs in enumerate(data):
    t = obs["telemetry"]
    invs = t.get("invocations", [])
    tokens_in = [inv["input_tokens"] for inv in invs]
    tokens_out = [inv["output_tokens"] for inv in invs]
    latencies = [round(inv["latency_ms"] / 1000.0, 2) for inv in invs]
    successes = [inv["success"] for inv in invs]
    content_hashes = [inv["content_hash"] for inv in invs]
    
    print(f"[{i+1:02d}] {t['task_id']:<25} | Final={str(t['final_success']):<5} | Invs={len(invs)} | TokIn={tokens_in} | TokOut={tokens_out} | Lat={latencies}s | Hashes={content_hashes}")
