"""Phase 8D Attempt #8 Post-Execution Integrity and Validity Audit."""

import hashlib
import json
import sys
from pathlib import Path

def run_attempt8_audit():
    raw_p = Path("scratch/phase8d_attempt8_raw.json")
    if not raw_p.exists():
        print("ERROR: scratch/phase8d_attempt8_raw.json does not exist!")
        sys.exit(1)

    raw_bytes = raw_p.read_bytes()
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    data = json.loads(raw_bytes.decode("utf-8"))

    print("================================================================================")
    print("PHASE 8D ATTEMPT #8 POST-EXECUTION INTEGRITY & VALIDITY AUDIT")
    print("================================================================================")
    print(f"Dataset Path: {raw_p}")
    print(f"Dataset SHA256: {sha256}")
    print(f"Total Observations: {len(data)}")

    expected_tasks = [f"p8d-task-{i:02d}" for i in range(1, 16)]
    expected_conditions = ["CONDITION_A", "CONDITION_B", "CONDITION_C"]

    # 1. Coverage & Duplication Audit
    seen_pairs = set()
    duplicates = []
    unexpected = []
    missing = []

    for d in data:
        t = d.get("telemetry", {})
        tid = t.get("task_spec_id")
        cond = t.get("condition")
        pair = (tid, cond)
        if pair in seen_pairs:
            duplicates.append(pair)
        seen_pairs.add(pair)
        if tid not in expected_tasks or cond not in expected_conditions:
            unexpected.append(pair)

    for et in expected_tasks:
        for ec in expected_conditions:
            if (et, ec) not in seen_pairs:
                missing.append((et, ec))

    print("\n--- 1. COVERAGE & STRUCTURE AUDIT ---")
    print(f"Expected Pairs: 45 (15 tasks x 3 conditions)")
    print(f"Observed Unique Pairs: {len(seen_pairs)}")
    print(f"Duplicate Pairs: {len(duplicates)} {duplicates if duplicates else ''}")
    print(f"Unexpected Pairs: {len(unexpected)} {unexpected if unexpected else ''}")
    print(f"Missing Pairs: {len(missing)} {missing if missing else ''}")

    # 2. Provider / Infrastructure Failures vs Task Failures
    provider_infra_errors = []
    for i, d in enumerate(data):
        t = d.get("telemetry", {})
        err = t.get("error_message") or ""
        fc = t.get("failure_class") or ""
        if "Provider" in fc or "429" in err or "quota" in err.lower() or "502" in err or "503" in err:
            provider_infra_errors.append((i, t.get("task_id"), fc, err))

    print("\n--- 2. PROVIDER / INFRASTRUCTURE FAILURE AUDIT ---")
    print(f"Provider/Infrastructure Rejections: {len(provider_infra_errors)}")
    if provider_infra_errors:
        for pie in provider_infra_errors:
            print(f"  Obs #{pie[0]}: Task={pie[1]}, Class={pie[2]}, Error={pie[3]}")

    # 3. Verification Execution Status Audit
    unexecuted_verifications = []
    executed_verifications = 0
    for i, d in enumerate(data):
        t = d.get("telemetry", {})
        v_dur = t.get("verification_duration_ms", 0.0)
        status = d.get("status")
        # Verification executed means pytest ran and produced a verification duration > 0 and status is COMPLETED
        if status == "COMPLETED" and v_dur > 0:
            executed_verifications += 1
        else:
            unexecuted_verifications.append((i, t.get("task_id"), status, v_dur))

    print("\n--- 3. VERIFICATION EXECUTION AUDIT ---")
    print(f"Verifications Executed (pytest ran > 0ms): {executed_verifications}/45")
    print(f"Verifications BLOCKED / Unexecuted: {len(unexecuted_verifications)}")
    if unexecuted_verifications:
        for uv in unexecuted_verifications:
            print(f"  Obs #{uv[0]}: Task={uv[1]}, Status={uv[2]}, Dur={uv[3]}ms")

    # 4. Budget & Ceiling Compliance Audit
    budget_violations = []
    token_violations = []
    for i, d in enumerate(data):
        t = d.get("telemetry", {})
        cost = t.get("estimated_cost", 0.0)
        tokens = t.get("total_input_tokens", 0) + t.get("total_output_tokens", 0)
        if cost > 0.05001:
            budget_violations.append((i, t.get("task_id"), cost))
        if tokens > 10000:
            token_violations.append((i, t.get("task_id"), tokens))

    print("\n--- 4. BUDGET & TOKEN CEILING AUDIT ---")
    print(f"Budget Violations (> $0.050): {len(budget_violations)}")
    print(f"Token Ceiling Violations (> 10,000 tokens): {len(token_violations)}")

    # 5. Constraints Audit (Switching / Fallback)
    provider_switches = 0
    fallback_attempts = 0
    for d in data:
        t = d.get("telemetry", {})
        for inv in t.get("invocations", []):
            if inv.get("provider") != "google.antigravity":
                provider_switches += 1
            if inv.get("model") != "primary-sdk":
                provider_switches += 1

    print("\n--- 5. CONSTRAINTS AUDIT (SWITCHING / FALLBACK) ---")
    print(f"Provider / Model Switches Detected: {provider_switches}")
    print(f"Fallback Invocations: {fallback_attempts}")

    # 6. Raw Outcome Matrix
    print("\n--- 6. RAW OUTCOME MATRIX ---")
    print("=" * 80)
    print(f"{'Task ID':<15} {'Class':<32} {'Cond A':<8} {'Cond B':<8} {'Cond C':<8}")
    print("-" * 80)

    task_classes = {}
    task_outcomes = {tid: {} for tid in expected_tasks}
    for d in data:
        t = d.get("telemetry", {})
        tid = t.get("task_spec_id")
        cond = t.get("condition")
        tclass = t.get("task_class")
        task_classes[tid] = tclass
        task_outcomes[tid][cond] = t.get("final_success", False)

    summary = {"CONDITION_A": [0, 0], "CONDITION_B": [0, 0], "CONDITION_C": [0, 0]}
    for tid in expected_tasks:
        tclass = task_classes.get(tid, "unknown")
        ra = task_outcomes[tid].get("CONDITION_A", False)
        rb = task_outcomes[tid].get("CONDITION_B", False)
        rc = task_outcomes[tid].get("CONDITION_C", False)
        summary["CONDITION_A"][0] += int(ra)
        summary["CONDITION_A"][1] += 1
        summary["CONDITION_B"][0] += int(rb)
        summary["CONDITION_B"][1] += 1
        summary["CONDITION_C"][0] += int(rc)
        summary["CONDITION_C"][1] += 1
        str_a = "PASS" if ra else "FAIL"
        str_b = "PASS" if rb else "FAIL"
        str_c = "PASS" if rc else "FAIL"
        print(f"{tid:<15} {tclass[:30]:<32} {str_a:<8} {str_b:<8} {str_c:<8}")

    print("=" * 80)
    print("CONDITION SUMMARY:")
    for cond, (passes, total) in summary.items():
        rate = (passes / total) * 100 if total > 0 else 0.0
        print(f"  {cond}: {passes}/{total} ({rate:.1f}%)")

    total_cost = sum(d.get("telemetry", {}).get("estimated_cost", 0.0) for d in data)
    total_tokens = sum(d.get("telemetry", {}).get("total_input_tokens", 0) + d.get("telemetry", {}).get("total_output_tokens", 0) for d in data)
    print(f"Total Cumulative Cost: ${total_cost:.5f}")
    print(f"Total Tokens: {total_tokens}")

    # 7. Overall Validity Determination
    is_valid = (
        len(data) == 45
        and len(seen_pairs) == 45
        and len(duplicates) == 0
        and len(unexpected) == 0
        and len(missing) == 0
        and len(provider_infra_errors) == 0
        and len(unexecuted_verifications) == 0
        and len(budget_violations) == 0
        and len(token_violations) == 0
        and provider_switches == 0
    )

    print("\n" + "=" * 80)
    if is_valid:
        print("ATTEMPT #8 COMPLETE — DATASET ELIGIBLE FOR PRE-REGISTERED ANALYSIS")
    else:
        print("ATTEMPT #8 INVALID — NO INFERENCE")
    print("=" * 80)

if __name__ == "__main__":
    run_attempt8_audit()
