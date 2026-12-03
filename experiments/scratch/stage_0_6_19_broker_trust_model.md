# AEO Stage 0.6.19 — Host-Authoritative Broker Trust Model & Protocol Specification

**Date:** November 11, 2026  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.19 — Execution Boundary Corrections & Prototype Readiness Gate  
**Priority:** P0 Architecture Gate (Finding F03)  
**Core Invariant:** The host is the sole authority. Guest messages are untrusted inputs.  

---

## 1. Executive Summary & Defect Remediation (Finding F03)

Stage 0.6.18 relied on HMAC-SHA256 signatures with a guest-held symmetric secret to authenticate broker messages. Stage 0.6.19 identifies this as a flawed trust assumption:

> **The Guest-Secret Fallacy:** If an untrusted workload compromises the guest virtual machine (via local privilege escalation, malicious script execution, or code injection into the guest daemon), the attacker gains direct read access to guest RAM. The attacker can extract the HMAC key and forge arbitrary "authenticated" messages. Presenting HMAC as proof of guest trustworthiness is invalid.

### 1.1 What Cryptographic Framing Proves vs. What It Does NOT Prove

| Verification Property | Proved by HMAC / Framing? | True Security Boundary & Enforcement Point |
| :--- | :--- | :--- |
| **Integrity against off-path channel corruption** | **YES** | Protects against virtio pipe bit-flips, truncated writes, or stream desynchronization. |
| **Binding to a specific task instance** | **YES** | Ensures a packet was produced for session $S_k$ and not an unrelated session. |
| **Proof that the guest agent is uncompromised** | **NO** | A compromised agent possesses the secret key and can generate valid HMAC digests. |
| **Proof that test results or exit codes are truthful** | **NO** | A hostile workload can report `exit_code: 0` and `tests_passed: 100` regardless of actual execution. |
| **Authority to transition orchestrator state** | **NO** | The host owns the state machine; guest messages are strictly untrusted event proposals. |

---

## 2. Host-Authoritative State & Session Control

To eliminate guest manipulation of orchestration state, the broker protocol is redesigned so that **the host owns all state, sequence tracking, and decision logic**:

```mermaid
flowchart TD
    subgraph Host_Control ["Host-Authoritative Broker (TCB)"]
        HostState["Host State Machine<br/>(Only Host Advances State)"]
        SeqTracker["Expected Sequence Counter: Seq = N"]
        MonotonicClock["Host Monotonic Clock<br/>(Absolute Deadline: T_max)"]
        QuarantineGate["Host Quarantine & Verification Engine"]
    end

    subgraph Guest_Untrusted ["Untrusted Guest VM"]
        GuestAgent["Guest Runner / Daemon"]
        CompromisedCode["Malicious / Untrusted Code"]
    end

    GuestAgent -.->|"Extracts Secret from RAM"| CompromisedCode
    CompromisedCode ==>|"Sends Forged EXECUTION_COMPLETE"| HostControl
    
    subgraph Host_Validation_Filters ["Host Ingress Validation"]
        F1{"Valid JSON & Max 64 KB?"}
        F2{"Matches Active Session ID & Nonce?"}
        F3{"Sequence Number == Expected Seq?"}
        F4{"Host Monotonic Time <= Deadline?"}
        F5{"Is Proposed Verb Valid for Current State?"}
    end

    HostControl --> F1 --> F2 --> F3 --> F4 --> F5
    F5 -->|"Advances State ONLY IF Host Confirms"| HostState
    F5 -.->|"Any Failure: Terminate VM via Job Object"| QuarantineGate
```

### 2.1 State Ownership Rules
1. **Host-Owned State Machine:** The guest never instructs the host to "transition to TASK_COMPLETED". The guest can only submit `TASK_PROGRESS` notifications or an `OUTPUT_READY` notification containing an artifact digest.
2. **Monotonically Increasing Sequence Numbers ($Seq = 1, 2, 3...$):**
   - The host initializes `expected_seq = 1`.
   - Every frame from the guest must contain `seq == expected_seq`.
   - Any frame with `seq < expected_seq` is dropped as a duplicate/replay.
   - Any frame with `seq > expected_seq` triggers immediate channel abort and quarantine (stream desynchronization).
   - After successfully processing a frame, the host increments `expected_seq += 1`.
3. **Host Monotonic Deadlines:** Timeouts are measured exclusively on the host using `time.monotonic()`. Guest-reported execution times or timestamps are ignored for timeout enforcement.
4. **Session Nonce Binding:** Each VM execution generates a 128-bit random session nonce ($N_s$). Frames lacking $N_s$ are discarded.

---

## 3. Revised Broker Frame Protocol Schema

```json
{
  "version": "2.0",
  "task_id": "task-01b4c9e8",
  "session_nonce": "9e2c65a7-9f7a-4c22-b5b4-d50c95cfd01e",
  "sequence_number": 4,
  "verb": "TASK_OUTPUT_READY",
  "payload": {
    "output_archive_sha256": "3a7b...",
    "output_archive_bytes": 1420850,
    "manifest_sha256": "9f1e...",
    "reported_exit_code": 0
  },
  "channel_integrity_hmac": "4f53..."
}
```

### 3.1 Permitted Guest Ingress Verbs
The host broker accepts only six strictly defined notification verbs:
1. `GUEST_READY`: Guest daemon has booted and is ready to receive input.
2. `HEARTBEAT`: Periodic keepalive frame (must be received every 5s; resets host watchdog).
3. `PROGRESS_UPDATE`: Informational progress percentages and phase names (treated as untrusted UI telemetry).
4. `OUTPUT_CHUNK`: Streaming chunk of the output archive ($\le 64$ KB per chunk, base64-encoded).
5. `TASK_OUTPUT_READY`: Notification that all output chunks have been transmitted.
6. `SHUTDOWN_REQUESTED`: Guest requests clean ACPI shutdown after completing its run.

**All other verbs—specifically any command requesting host shell execution, process spawning, file reading, file mounting, or credential queries—are strictly forbidden and fail closed.**

---

## 4. Attack Scenarios & Host Defenses

| Attack Scenario | Attacker Action inside Guest | Host Broker Defense Mechanism | Final Outcome |
| :--- | :--- | :--- | :--- |
| **A1: Fake Success Forgery** | Compromised guest fails tests, but sends `reported_exit_code: 0` and claims all tests passed. | Host treats `reported_exit_code` as an unverified claim. Host launches Environment 2 (Validation VM) and runs tests independently. | Attacker claim ignored; code fails in Validation VM $\to$ `RESULT_VALIDATION_FAILED`. |
| **A2: Replay of Previous Session** | Attacker records valid frames from Task A and replays them during Task B. | Host validates `session_nonce` ($N_s$). The replayed frame contains Task A's nonce, which does not match Task B's active session. | Frame rejected immediately $\to$ `SESSION_NONCE_MISMATCH`. |
| **A3: Message Duplication / Out-of-Order Injection** | Attacker duplicates a frame or injects frames out of sequence to confuse broker state. | Host checks monotonic sequence number ($Seq$). If frame does not equal `expected_seq`, it is rejected. | Rejected as `SEQUENCE_MISMATCH` or `DUPLICATE_MESSAGE`. |
| **A4: Host Command Injection Attempt** | Attacker attempts to send `{"verb": "EXEC_HOST_COMMAND", "cmd": "cmd.exe"}` across virtio pipe. | Verb is validated against strict whitelist. Unknown or forbidden verbs trigger immediate fail-closed termination. | QEMU terminated via Job Object $\to$ `FORBIDDEN_VERB_REJECTED` $\to$ `QUARANTINED`. |
| **A5: Broker Flood / Resource Exhaustion** | Attacker floods virtio-serial with high-frequency frames or oversized payloads. | Broker enforces 64 KB maximum frame limit and a rate limit of 50 msgs/second. | Connection dropped $\to$ `QUARANTINED`. |
