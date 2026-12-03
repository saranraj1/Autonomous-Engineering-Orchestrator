# AEO Stage 0.6.19 — 17-State Lifecycle & Human Approval Gate Specification

**Date:** November 11, 2026  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.19 — Execution Boundary Corrections & Prototype Readiness Gate  
**Priority:** P1 Lifecycle Separation & Human Gating (Finding F10)  
**Core Invariant:** Guest execution cannot authorize human approval or canonical integration.  

---

## 1. Executive Summary & Defect Remediation (Finding F10)

Stage 0.6.18 compressed execution, static quarantine, test validation, human approval, and canonical integration into an ambiguous sequence, creating the risk that a guest completion claim could bypass validation steps or trigger premature approval requests.

Stage 0.6.19 formalizes a strict **17-State Lifecycle State Machine** with non-skippable verification stages and a cryptographic **Diff-Bound Human Approval Token**.

---

## 2. The 17-State Lifecycle State Machine

```mermaid
stateDiagram-v2
    [*] --> TASK_CREATED
    TASK_CREATED --> TASK_PLANNED : Scope & Task Graph Built
    TASK_PLANNED --> EXECUTION_AUTHORIZED : Policy & Preflight Pass
    EXECUTION_AUTHORIZED --> VM_INITIALIZED : VM1 (Execution VM) Configured
    VM_INITIALIZED --> EXECUTING : QEMU In Job Object Running
    EXECUTING --> OUTPUT_RECEIVED : Archive Streamed to Host
    OUTPUT_RECEIVED --> OUTPUT_STATICALLY_VALIDATED : Path/ADS/Symlink Check Pass
    OUTPUT_STATICALLY_VALIDATED --> OUTPUT_VALIDATION_EXECUTED : VM2 (Clean VM) Runs Tests
    OUTPUT_VALIDATION_EXECUTED --> OUTPUT_VERIFIED : VM2 Tests Pass (Exit 0)
    OUTPUT_VERIFIED --> AWAITING_HUMAN_APPROVAL : Verified Diff Presented
    AWAITING_HUMAN_APPROVAL --> APPROVED_FOR_INTEGRATION : Valid Token Consumed
    APPROVED_FOR_INTEGRATION --> CANONICAL_INTEGRATION : Host Executes Merge
    CANONICAL_INTEGRATION --> INTEGRATION_VERIFIED : Canonical git fsck Pass
    INTEGRATION_VERIFIED --> TASK_COMPLETED : Task State Persisted
    TASK_COMPLETED --> [*]

    %% Failure / Recovery Pathways
    EXECUTING --> TASK_FAILED : Execution Error / Bad Exit
    OUTPUT_STATICALLY_VALIDATED --> TASK_FAILED : Malicious Archive / Traversal
    OUTPUT_VALIDATION_EXECUTED --> TASK_FAILED : Clean VM Tests Failed
    AWAITING_HUMAN_APPROVAL --> TASK_ABORTED : Operator Rejects Diff
    EXECUTING --> RECOVERY_REQUIRED : QEMU Crash / Watchdog Timeout
    OUTPUT_RECEIVED --> RECOVERY_REQUIRED : Pipe Broken / Corrupted Archive
    RECOVERY_REQUIRED --> TASK_FAILED : Post-Recovery Failure
```

### 2.1 State Definitions & Allowed Transitions

| State Index | State Name | Permitted Next States | Authorized Actors | Allowed Actions in State |
| :---: | :--- | :--- | :--- | :--- |
| **1** | `TASK_CREATED` | `TASK_PLANNED`, `TASK_ABORTED` | Orchestrator | Parse task requirements; create task ID. |
| **2** | `TASK_PLANNED` | `EXECUTION_AUTHORIZED`, `TASK_ABORTED` | Orchestrator | Construct file whitelist; verify dependencies. |
| **3** | `EXECUTION_AUTHORIZED` | `VM_INITIALIZED`, `TASK_ABORTED` | Policy Engine | Verify memory headroom; preflight checks. |
| **4** | `VM_INITIALIZED` | `EXECUTING`, `RECOVERY_REQUIRED` | Orchestrator | Create QCOW2 overlay 1; launch VM1. |
| **5** | `EXECUTING` | `OUTPUT_RECEIVED`, `TASK_FAILED`, `RECOVERY_REQUIRED` | Guest VM1 | Autonomous workload execution & repair loops. |
| **6** | `OUTPUT_RECEIVED` | `OUTPUT_STATICALLY_VALIDATED`, `RECOVERY_REQUIRED` | Host Broker | Stage `task_output.tar.gz` in quarantine; kill VM1. |
| **7** | `OUTPUT_STATICALLY_VALIDATED` | `OUTPUT_VALIDATION_EXECUTED`, `TASK_FAILED` | Static Scanner | Validate manifest, paths, ADS, symlinks, `.gitignore`. |
| **8** | `OUTPUT_VALIDATION_EXECUTED` | `OUTPUT_VERIFIED`, `TASK_FAILED`, `RECOVERY_REQUIRED` | Validation VM2 | Launch fresh VM2; execute tests in clean sandbox. |
| **9** | `OUTPUT_VERIFIED` | `AWAITING_HUMAN_APPROVAL`, `TASK_FAILED` | Host Verifier | Verify VM2 test receipt; generate canonical diff. |
| **10** | `AWAITING_HUMAN_APPROVAL` | `APPROVED_FOR_INTEGRATION`, `TASK_ABORTED` | Operator UI | Display verified diff, file manifest, test receipt. |
| **11** | `APPROVED_FOR_INTEGRATION` | `CANONICAL_INTEGRATION`, `TASK_ABORTED` | Human Operator | Operator submits signed cryptographic token. |
| **12** | `CANONICAL_INTEGRATION` | `INTEGRATION_VERIFIED`, `RECOVERY_REQUIRED` | Git Authority | Host performs merge into canonical branch. |
| **13** | `INTEGRATION_VERIFIED` | `TASK_COMPLETED`, `RECOVERY_REQUIRED` | Git Authority | Run `git fsck --full --strict` on canonical repo. |
| **14** | `TASK_COMPLETED` | `[*]` (Terminal) | Orchestrator | Persist final execution receipt in database. |
| **15** | `TASK_FAILED` | `[*]` (Terminal) | Orchestrator | Log failure telemetry; discard all overlays. |
| **16** | `TASK_ABORTED` | `[*]` (Terminal) | Operator / Watchdog | Operator cancellation or policy violation. |
| **17** | `RECOVERY_REQUIRED` | `TASK_FAILED`, `VM_INITIALIZED` | Recovery Engine | Kill orphaned PIDs; unlink stale overlays. |

### 2.2 Strictly Forbidden State Transitions (Fail-Closed)
- `OUTPUT_RECEIVED` $\to$ `AWAITING_HUMAN_APPROVAL` (Bypassing static and dynamic validation is strictly forbidden).
- `EXECUTING` $\to$ `APPROVED_FOR_INTEGRATION` (Guest cannot self-approve).
- `OUTPUT_VERIFIED` $\to$ `CANONICAL_INTEGRATION` (Bypassing human approval gate is strictly forbidden).
- `TASK_FAILED` $\to$ `CANONICAL_INTEGRATION` (Failed tasks cannot be integrated).

---

## 3. Cryptographic Diff-Bound Human Approval Token

To prevent diff-substitution attacks (where candidate code is modified after operator review), the approval gate requires a cryptographic token **strictly bound to the exact SHA-256 hash of the proposed diff**:

```json
{
  "token_type": "AEO_CANONICAL_MERGE_AUTHORIZATION_V2",
  "task_id": "task-01b4c9e8",
  "base_commit": "c4a7f92b4d8e11ba873c2f11161202b945ed12ab",
  "proposed_diff_sha256": "8f3e2b1a0c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b1c2d3e4f5a6b7c8d9e0f",
  "proposed_tree_sha256": "3d5e7a9b1c3e5f7a9b1c3e5f7a9b1c3e5f7a9b1c3e5f7a9b1c3e5f7a9b1c3e5f",
  "approver_identity": "tamil@WORKSTATION_HPV",
  "issued_timestamp": 1794330100.0,
  "expires_timestamp": 1794330400.0,
  "one_time_nonce": "f81d4fae-7dec-11d0-a765-00a0c91e6bf6",
  "approval_scope": "CANONICAL_MERGE_ONLY",
  "operator_signature": "MEQCIA9b...base64_hmac_or_rsa..."
}
```

### 3.1 Token Invariants
1. **Bit-for-Bit Diff Binding:** If even a single whitespace character in the candidate diff is altered after the human operator reviews it, `proposed_diff_sha256` will mismatch, and the canonical merge is rejected immediately.
2. **Single-Use Replay Protection:** The `one_time_nonce` is recorded in the host's `consumed_tokens` table. Any reuse attempt is rejected.
3. **Strict Expiration (TTL):** Tokens expire after 300 seconds (5 minutes). Stale approvals cannot be executed retroactively.
4. **Host Controls Canonical History:** The token authorizes the *trusted host* to execute the merge. The guest virtual machine never possesses the token, Git credentials, or direct repository access.
