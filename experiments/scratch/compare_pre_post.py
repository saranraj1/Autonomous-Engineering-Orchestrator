import json

data = json.load(open("scratch/phase8d_attempt7_raw.json", "r", encoding="utf-8"))

print(f"Total Observations: {len(data)}")

# Collect all hashes for runs 18 to 45
run18_to_45_invs = []
for obs in data[17:]:
    t = obs["telemetry"]
    for inv in t.get("invocations", []):
        run18_to_45_invs.append({
            "task_id": t["task_id"],
            "role": inv["role"],
            "tok_in": inv["input_tokens"],
            "tok_out": inv["output_tokens"],
            "lat": round(inv["latency_ms"] / 1000.0, 2),
            "hash": inv["content_hash"],
        })

print(f"Total invocations in runs 18-45: {len(run18_to_45_invs)}")
unique_tok_out = set(inv["tok_out"] for inv in run18_to_45_invs)
print(f"Unique output token counts in runs 18-45: {unique_tok_out}")

# In runs 1 to 16:
run1_to_16_invs = []
for obs in data[:16]:
    t = obs["telemetry"]
    for inv in t.get("invocations", []):
        run1_to_16_invs.append(inv["output_tokens"])

print(f"Total invocations in runs 1-16: {len(run1_to_16_invs)}")
print(f"Output token counts in runs 1-16: {sorted(list(set(run1_to_16_invs)))}")
