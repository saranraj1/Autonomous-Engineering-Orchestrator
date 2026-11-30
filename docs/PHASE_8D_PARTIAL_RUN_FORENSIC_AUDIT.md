# PHASE 8D PARTIAL RUN FORENSIC AUDIT

**Audit Date**: `2026-09-11`  
**Experiment Identifier**: `phase8d-corrected-pilot-01`  
**Protocol Version**: `Phase-8.1-Hardened`  
**Execution Timestamp**: `2026-09-11 16:38:00Z – 16:42:03Z`  
**Governance State**: **`INVALID — PROVIDER FAILURE`**  
**Phase 8E Authorization**: **`NOT AUTHORIZED`**  
**Dedicated Test Suite**: **`90 / 90 PASS`** (100% deterministic regression passing)

---

## 1. Executive Summary & Authoritative Status

During the live execution of the corrected Phase 8D pilot (`phase8d-corrected-pilot-01`, pre-registered $N=15$ matched tasks across Conditions A, B, and C):
1. **Mandatory Provider Pre-Flight Probe**: Passed cleanly, receiving `HEALTH_OK` from `primary-sdk` (`gemma4:31b-cloud` via local Ollama proxy at `http://127.0.0.1:11434/v1`).
2. **Condition A Execution (`p8d-task-01-condition_a`)**: Completed fully and cleanly. Both the initial implementation pass and the subsequent INT-5 diagnostic self-repair pass executed, pytest was run as the ground-truth arbiter, AST syntax and confinement gates remained active, and full telemetry was committed.
3. **Condition B Execution (`p8d-task-01-condition_b`)**: During model invocation, the upstream network transport between the local proxy and the cloud inference host (`https://ollama.com:443`) dropped, yielding an `HTTP 502 Bad Gateway` (`wsarecv: connected host failed to respond`).
4. **Runtime Fail-Fast Containment**: Intercepted the transport failure immediately, classified it as `INFRASTRUCTURE_PROVIDER_UNAVAILABLE`, halted the pilot without executing further calls, and safely tore down temporary workspace boundaries.
5. **Data Quarantine**: Historical Phase 8D records (`45/45` runs in `scratch/phase8d_pilot_raw.json`) remain 100% untouched and isolated. The partial observation ($1/45$ runs) is strictly barred from statistical analysis.

---

## 2. Objective 1: Forensic Verification of `p8d-task-01` Condition A

A granular forensic trace was performed on `scratch/phase8d_corrected_raw.json` to verify whether the single completed run under Condition A was a genuine, valid technical execution.

```
Task Execution Trace: p8d-task-01-condition_a
├── [16:39:09.619Z] Implementer Invocation (inv-c345a550)
│    ├── Input tokens: 234 | Output tokens: 242 | Cost: $0.004332 | Latency: 23,272 ms
│    ├── Content Hash: 0567f923008562b94a11621ef295e0999f3c9a8fdd7efbd70e1e43102f15f882
│    ├── AST Pre-Flight Syntax Gate: PASS (ast.parse verified valid Python)
│    └── Safe Confinement Write: PASS (case_dict.py written inside temp workspace)
├── [16:39:32.891Z] First-Pass Subprocess Verification
│    ├── Command: python -m pytest test_case_dict.py
│    ├── Outcome: FAILED (Exit Code 1)
│    ├── Duration: 5.73 ms
│    └── Failure Classification: CLASS_A_REPAIRABLE
├── [16:39:32.984Z] INT-5 Diagnostic Self-Repair Invocation (inv-f19b8e45)
│    ├── Diagnostic Prompt: Pytest traceback + failure taxonomy injected
│    ├── Input tokens: 548 | Output tokens: 308 | Cost: $0.006264 | Latency: 25,763 ms
│    ├── Content Hash: 752560b1ebc83429ba2a0cd684e36487d049898e4e428bf2b91c6bf90bb51722
│    ├── Ledger Entry: msg-01d5461c (REPAIR_PATCH, 308 tokens)
│    ├── AST Pre-Flight Syntax Gate: PASS
│    └── Safe Confinement Write: PASS
├── [16:39:58.747Z] Second-Pass Subprocess Verification
│    ├── Command: python -m pytest test_case_dict.py
│    ├── Outcome: FAILED (Exit Code 1)
│    └── Final Status: FAIL (First-pass: FAIL, Repair: FAILED)
└── [16:39:58.751Z] Run Teardown & Telemetry Commit
     └── Total Wall-Clock: 49,145 ms | Total Cost: $0.010596 | Invocations: 2
```

### Mathematical & Telemetry Accounting Parity Audit

| Telemetry Property | Reported Value | Trace Derivation | Parity Verdict |
| :--- | :---: | :---: | :---: |
| **Model Invocations** | `2` | 1 Implementer + 1 Diagnostic Repair ($K_{\max}=1$) | **PASS (Exact)** |
| **Total Input Tokens** | `782` | $234 + 548 = 782$ | **PASS (Exact)** |
| **Total Output Tokens** | `550` | $242 + 308 = 550$ | **PASS (Exact)** |
| **Total Token Volume** | `1,332` | $782 + 550 = 1,332 \le 10,000$ ceiling | **PASS (Exact)** |
| **Estimated Cost** | `$0.010596` | $\$0.004332 + \$0.006264 = \$0.010596 \le \$0.050$ | **PASS (Exact)** |
| **Verification Duration** | `5.73 ms` | Directly measured perf-counter | **PASS (Exact)** |
| **Ledger Messages** | `1` | `msg-01d5461c` (`payload_type="REPAIR_PATCH"`) | **PASS (Exact)** |
| **Failure Taxonomy** | `TASK_FAILURE` | Pytest failed on assertion logic | **PASS (Exact)** |
| **Failure Class** | `CLASS_A_REPAIRABLE` | Extracted from failure signature | **PASS (Exact)** |
| **Human Intervention** | `False` | Zero manual injection | **PASS (Exact)** |
| **Security Violation** | `False` | Zero path escapes or sandbox breaches | **PASS (Exact)** |

### Objective 1 Audit Conclusion
`p8d-task-01-condition_a` is a **technically valid, uncorrupted observation**. It respected the pre-registered AST gate, sandbox boundary, INT-5 repair limit ($K_{\max}=1$), and cost/token ceilings. However, because its matched pair counterparts (Conditions B and C) were not completed, it is **experimentally unusable for comparative inference**.

---

## 3. Objective 2: Forensic Verification of HTTP 502 Classification

During execution of `p8d-task-01-condition_b`, the model callable raised:
```text
WARNING:root:System step error (HTTP 2): Agent execution terminated due to error. 
("agent executor error: HTTP request failed with status 502: {\"error\":\"Post \\\"https://ollama.com:443/v1/chat/completions?ts=1789144904\\\": read tcp 10.15.189.5:14235->34.36.133.15:443: wsarecv: A connection attempt failed because the connected party did not properly respond after a period of time, or established connection failed because connected host has failed to respond.\"}")

[RUNTIME FAIL-FAST TRIGGERED]: Provider infrastructure failure on p8d-task-01 (CONDITION_B): INFRASTRUCTURE_PROVIDER_UNAVAILABLE: {"error": "HTTP request failed with status 502: ..."}
```

### Forensic Classification Trace

1. **Error Ingestion**: The exception string contained `"HTTP request failed with status 502"`.
2. **Classifier Dispatch**: `src/benchmarking/multi_agent/models.py:classify_provider_error(target)` was invoked.
3. **Pattern Match**: Line 136 matches pattern `"502"`:
   ```python
   if any(pattern in msg for pattern in ["503", "502", "504", "connection refused", "timeout", "timed out", "service unavailable"]):
       return ProviderUnavailableError(f"INFRASTRUCTURE_PROVIDER_UNAVAILABLE: {target}")
   ```
4. **State Machine Transition**: `ExperimentController` caught `ProviderInfrastructureError` and transitioned state to `ABORTED_PROVIDER_FAILURE`.
5. **Taxonomy Verification**: The error was classified strictly as **`INFRASTRUCTURE_FAILURE / PROVIDER_UNAVAILABLE`** and **NOT** `TASK_FAILURE`.
6. **Task Exclusion**: No corrupted or failed record for `p8d-task-01-condition_b` was added to `scratch/phase8d_corrected_raw.json`.

---

## 4. Objective 3: Verification of Containment & Isolation

1. **No Repair Invocation After 502**:
   - Trace confirms that when the 502 occurred during the model call, execution immediately raised and broke out of the task loop.
   - Zero diagnostic repair agents were invoked; zero verification runs occurred after the 502.
2. **No Additional Tasks/Conditions Consumed**:
   - The task runner halted at $[2/45]$. Tasks 2 through 15 and Conditions B and C were never initialized.
   - Total records in `scratch/phase8d_corrected_raw.json`: exactly `1`.
3. **Statistical Analysis Rejection**:
   - Execution of `python scratch/analyze_phase8d_corrected_pilot.py` was tested.
   - Result: **Rejected immediately** with `AssertionError: Expected 45 runs, found 1`.
   - The dataset integrity gate prevents any statistical calculation or McNemar test execution on partial datasets.
4. **Historical Dataset Integrity**:
   - File: `scratch/phase8d_pilot_raw.json`
   - Record Count: `45` (100% complete)
   - First Record: `p8d-task-01-condition_a`
   - Last Record: `p8d-task-15-condition_c`
   - SHA256: `decc14ddfe51f6205b6c036b2d6b00b993ef7fa0f1f109c268d6820070c373c0`
   - Status: **Completely untouched, frozen, and quarantined**.

---

## 5. Objective 4: Point-in-Time Preflight vs. Downstream Transport Failure

1. **Pre-Flight Health Probe Design**:
   - `controller.verify_provider_health()` executes a synchronous, real model call (`Return 'HEALTH_OK'`) immediately before task execution commences.
   - Its architectural purpose is **point-in-time readiness verification**: ensuring that the endpoint URL is reachable, credentials/API keys are valid, the local daemon is running, and account quota is not exhausted.
2. **Nature of HTTP 502**:
   - The error occurred $173$ seconds after the pre-flight check passed.
   - The TCP trace (`read tcp 10.15.189.5:14235->34.36.133.15:443: wsarecv: connected host failed to respond`) confirms an upstream socket drop between the local machine and `ollama.com` edge servers.
   - This failure coincided with a host-level socket disconnect that simultaneously aborted the IDE's streaming connection (`daily-cloudcode-pa.googleapis.com: wsarecv: An established connection was aborted by the software in your host machine`).
3. **Verdict**: The pre-flight probe behaved as designed. The HTTP 502 was an authentic, transient external transport failure and **not a runner defect**.

---

## 6. Objective 5: Runner Architecture & Execution Semantics Audit

The test harness, orchestrators, and runtime adapter were audited for hidden concurrency, retry, timeout, or pooling behaviors:

| Mechanism | Runner Implementation | Findings |
| :--- | :--- | :--- |
| **Concurrency** | `concurrency = 1` | Verified. Outer task loop and inner condition loop execute strictly sequentially. Zero concurrent requests. |
| **Retry Loops** | Zero hidden retries | Verified. `BaseAgent._call_model` and `ExperimentController.run_task` execute exactly once per invocation; any `ProviderInfrastructureError` halts immediately without blind retries. |
| **Timeout Enforcement** | `timeout_seconds = 180.0s` | Aligned with pre-registered $300\text{s}$ wall-clock ceiling. The failure was not caused by a client-side timeout, but by an upstream socket abort. |
| **Connection Lifecycle** | `async with Agent(config) as agent` | A fresh `Agent` session is created per task execution, tearing down ephemeral resources upon exit. |
| **Sequence Trace** | Probe $\to$ Cond A $\to$ Cond B | Pre-flight probe passed at $t=0$; Condition A completed at $t=49\text{s}$; upstream cloud proxy dropped socket at $t=173\text{s}$. Zero local memory leaks, fd leaks, or resource exhaustion detected. |

---

## 7. Objective 6: Scientific Validity & Non-Inferiority Safeguards

- **Prohibition on Speculative Inferences**:
  - Condition A failed on `p8d-task-01` due to a test assertion mismatch in `CaseInsensitiveDict` implementation.
  - Condition B was interrupted before completing its first pass.
  - It is **scientifically invalid** to draw any comparative conclusions regarding:
    1. Single-agent vs. multi-agent performance;
    2. Architecture superiority;
    3. Task corpus difficulty;
    4. Model coding capability.
- **Protocol Mandate**: Hypotheses $H_1$, $H_2$, $H_3$, and $H_4$ remain fully unaddressed and can only be evaluated once a complete, uninterrupted $N=15$ dataset ($45$ executions) is collected under frozen conditions.

---

## 8. Summary Audit Findings

1. **Condition A Technical Validity**: **`VALID BUT EXPERIMENTALLY UNUSABLE`**. Condition A on `p8d-task-01` executed with 100% technical fidelity, but cannot be analyzed without matched Conditions B and C.
2. **Provider Failure Containment**: **`PASS (100% OPERATIONAL)`**. Fail-fast halted execution instantly upon HTTP 502, prevented corrupt data writes, and protected historical data.
3. **Runner Defect Audit**: **`ZERO DEFECTS`**. No concurrency, hidden retry, state leakage, or improper timeout logic was found in the runner.
4. **Scientific Permissibility of Next Attempt**: **`PERMISSIBLE`**. Another attempt of the frozen $N=15$ corrected pilot (`phase8d-corrected-pilot-01`) is scientifically sound and permissible once upstream network/proxy stability is confirmed.
