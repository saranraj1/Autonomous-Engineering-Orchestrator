# AEO Stage 0.6.18 — STRIDE Threat Model & Security Acceptance Criteria

**Date:** November 10, 2026  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.18 — Disposable VM Execution Harness Specification  
**Classification:** P0 Execution Trust Boundary — Comprehensive Threat Assessment  
**Model Methodology:** STRIDE (Spoofing, Tampering, Repudiation, Information Disclosure, Denial of Service, Elevation of Privilege)  

---

## 1. STRIDE Threat Model Analysis (15 Attack Vectors)

```mermaid
flowchart TD
    subgraph Attack_Surface ["Threat Vectors & Boundaries"]
        T1["T01: Guest Hypervisor Breakout"]
        T2["T02: QEMU Host Process Compromise"]
        T3["T03: Broker IPC Protocol Injection"]
        T4["T04: Host Filesystem Exposure"]
        T5["T05: Host Network Port Probing / SSRF"]
        T6["T06: Malicious Archive / Path Traversal"]
        T7["T07: Credential Exfiltration"]
        T8["T08: Task Identity Spoofing"]
        T9["T09: Session Replay Attack"]
        T10["T10: Host Resource Exhaustion / Forkbomb"]
        T11["T11: Overlay Desynchronization / Corruption"]
        T12["T12: Base Image Modification"]
        T13["T13: Canonical Git Poisoning"]
        T14["T14: Fabricated Test Execution Claim"]
        T15["T15: Crash Journal State Manipulation"]
    end

    subgraph Defense_Envelopes ["Security Envelopes"]
        E1["Hardware SLAT + Unprivileged QEMU"]
        E2["Win32 Job Object (kill_on_close)"]
        E3["Strict JSON-RPC + HMAC Signatures"]
        E4["No Directory Mounts (Archive Only)"]
        E5["-net none / Forward Proxy Allowlist"]
        E6["Host Quarantine + Path Normalizer"]
        E7["DPAPI Segregation + Secret Redaction"]
        E8["HMAC Task-Binding + Nonce"]
        E9["Monotonic Time + 300s Timestamp Gate"]
        E10["vRAM / vCPU Quotas + Active Process Limits"]
        E11["Sparse QCOW2 Checksum + Shredding"]
        E12["SHA-256 Digest Verification on Host"]
        E13["DirectMergeAuthorization + Human Gate"]
        E14["Independent Host Test Execution Engine"]
        E15["Atomic Journaling + Unverified Quarantine"]
    end

    T1 --> E1
    T2 --> E2
    T3 --> E3
    T4 --> E4
    T5 --> E5
    T6 --> E6
    T7 --> E7
    T8 --> E8
    T9 --> E9
    T10 --> E10
    T11 --> E11
    T12 --> E12
    T13 --> E13
    T14 --> E14
    T15 --> E15
```

---

## 2. Exhaustive STRIDE Threat Analysis Matrix

| ID | STRIDE Category | Threat Vector & Attacker Capability | Attack Path | Security Impact | Existing Mitigation | Proposed Mitigation | Evidence Needed | Residual Risk | Qualification Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **T01** | Elevation of Privilege | **Guest Hypervisor Breakout:** Attacker executes kernel exploit in guest to exploit WHPX/QEMU device emulation bug. | Guest kernel $\to$ virtio device driver exploit $\to$ host user space. | Host code execution under standard user `tamil`. | Standard user token privileges. | Minimal device model (virtio-only), ASLR/DEP, unprivileged host execution. | QEMU CVE audit and WHPX patch verification. | Low (exploits require complex memory corruption in WHPX/QEMU). | `FEASIBLE_BUT_UNVALIDATED` |
| **T02** | Elevation of Privilege | **QEMU Process Compromise:** Attacker compromises QEMU process and attempts persistence. | Escaped QEMU process spawns persistent background child processes. | Host persistence across task executions. | Option A process management. | Win32 Job Object with `kill_on_close = True` and process tree termination. | Verified synchronous drainage in test `test_G03`. | Very Low (Job Objects are kernel-enforced). | `QUALIFIED_FOR_SPECIFICATION` |
| **T03** | Tampering | **Broker IPC Injection:** Untrusted guest sends malformed byte sequences or exploits parser bugs. | Virtio-serial channel $\to$ host broker named pipe. | Broker crash or memory corruption on host. | None (new component). | Strict 64 KB framing bound, strict JSON-RPC schema, fail-closed disconnect. | Verified schema validation in `test_C01-C03`. | Low. | `QUALIFIED_FOR_SPECIFICATION` |
| **T04** | Information Disclosure | **Host Filesystem Exposure:** Guest attempts to traverse into host `C:\Users\tamil`. | Guest issues path traversal or device link. | Exposure of host source code and documents. | File permission ACLs. | Zero filesystem sharing; input/output bounded archives only. | Verified in `test_D01`. | Negligible. | `QUALIFIED_FOR_SPECIFICATION` |
| **T05** | Information Disclosure | **Host Network Port Probing / SSRF:** Guest probes host loopback sockets or internal LAN. | Guest network stack $\to$ `127.0.0.1` or LAN `192.168.x.x`. | Access to local dev servers, Docker, or router admin. | Host firewall. | Mode 1 (`-net none`) by default; user-mode proxy in Mode 2. | Verified in `test_E01`. | Negligible in Mode 1; Low in Mode 2. | `QUALIFIED_FOR_SPECIFICATION` |
| **T06** | Tampering | **Malicious Output Archive:** Guest returns archive with `../../` or symlinks pointing to host files. | Output archive unpacking on host. | Host file overwrite (Zip-Slip) or arbitrary deletion. | Stage 0.6.12 worktree sanitizer. | `QuarantineSanitizer` rejecting traversal, symlinks, ADS, and DOS devices. | Verified in `test_D01-D06`. | Negligible (proven regex & path parsing). | `QUALIFIED_FOR_SPECIFICATION` |
| **T07** | Information Disclosure | **Credential Exfiltration:** Guest accesses host tokens or leaks environment variables. | Reading guest environment or memory dumps. | Exposure of GitHub or cloud tokens. | Sanitize environment in Stage 0.6.13. | Zero host credentials passed to VM; ephemeral tokens with 300s TTL. | Verified in `test_F01-F03`. | Negligible. | `QUALIFIED_FOR_SPECIFICATION` |
| **T08** | Spoofing | **Task Identity Spoofing:** Untrusted workload claims to be a different task ID. | Sending broker frames with spoofed task ID. | Pollution of other task execution records. | Task IDs generated by orchestrator. | Cryptographic HMAC binding with pre-shared session key. | Verified in `test_C01-C02`. | Negligible. | `QUALIFIED_FOR_SPECIFICATION` |
| **T09** | Repudiation | **Session Replay Attack:** Attacker replays previous valid broker completion message. | Re-transmitting recorded frames. | Premature task completion or false success. | None. | Session nonce (`uuid4`) + timestamp window ($\le 300$s). | Verified in `test_C04`. | Negligible. | `QUALIFIED_FOR_SPECIFICATION` |
| **T10** | Denial of Service | **Host Resource Exhaustion:** Guest executes memory bomb, fork bomb, or fills virtual disk. | Consuming host CPU, RAM, or disk space. | Host crash or system freeze. | Job Object limits. | QEMU memory bound (`-m 2048M`), sparse overlay quota, 1 concurrent VM limit. | Verified in `test_A03`. | Low. | `QUALIFIED_FOR_SPECIFICATION` |
| **T11** | Tampering | **Overlay Corruption:** Interrupted write or crash leaves corrupted QCOW2 overlay. | Abrupt termination during write. | Corrupted state reused by next task. | None. | Overlay destroyed and unlinked after every task; never reused. | Verified in `test_B01`. | Negligible. | `QUALIFIED_FOR_SPECIFICATION` |
| **T12** | Tampering | **Base Image Modification:** Malicious process modifies backing image. | Guest attempts direct write to backing file. | Permanent poisoning of future VM instances. | None. | Backing image opened with `read-only=on` and NTFS read-only attribute (`attrib +R`). | Verified hash comparison in `test_B01`. | Negligible. | `QUALIFIED_FOR_SPECIFICATION` |
| **T13** | Tampering | **Canonical Git Poisoning:** Untrusted guest attempts to inject malicious commits or hooks into repo. | Submitting poisoned `.git/hooks` in output. | Remote code execution on orchestrator or developers. | Stage 0.6.6 quarantine validation. | Complete quarantine inspection; `.git` paths rejected; human approval gate. | Verified in `test_D03`. | Negligible. | `QUALIFIED_FOR_SPECIFICATION` |
| **T14** | Repudiation | **Fabricated Test Evidence:** Guest falsifies test runner output to report all tests passed. | Generating fake JUnit XML or pytest logs. | Merging broken code into canonical repository. | None. | Host independently verifies tests; guest claims are never trusted blindly. | Verified in `test_B01`. | Low (requires independent host validation). | `QUALIFIED_FOR_SPECIFICATION` |
| **T15** | Tampering | **Crash Journal Manipulation:** Manipulating journal to bypass verification. | Modifying host `vm_lifecycle_journal.json`. | Incomplete tasks marked as completed. | Durable SQLite/JSON journal. | Journal stored in host orchestrator private directory; incomplete tasks fail-closed to `QUARANTINED`. | Verified in `test_G01-G02`. | Negligible. | `QUALIFIED_FOR_SPECIFICATION` |

---

## 3. Concrete Security Acceptance Criteria

Before Candidate Option C can be authorized for production implementation and deployment, all eleven criteria must be empirically proven:

1. **SAC-01 (Canonical Git Isolation):** Untrusted guest execution has zero direct write access to canonical Git metadata, branches, or hooks.
2. **SAC-02 (Credential Segregation):** Host DPAPI secrets, SSH keys, and cloud tokens are strictly excluded from the guest environment.
3. **SAC-03 (Narrow Host Protocol):** The host broker rejects all unauthorized verbs and general-purpose shell commands.
4. **SAC-04 (Archive Path Safety):** Host quarantine rejects all archives containing path traversal (`..`), symlinks, Windows ADS (`:`), or DOS device names.
5. **SAC-05 (Cryptographic Request Binding):** Every broker message is authenticated via HMAC-SHA256 bound to task ID, VM instance ID, and session nonce.
6. **SAC-06 (Verified Overlay Disposal):** The task QCOW2 overlay is deleted and verified unlinked prior to output validation.
7. **SAC-07 (Immutable Base Image Integrity):** Base image SHA-256 digest is verified before overlay creation; backing file is opened read-only.
8. **SAC-08 (Independent Host Verification):** The host orchestrator independently validates all returned code and test evidence.
9. **SAC-09 (Mandatory Human Authorization Gate):** No task output can be merged into canonical Git storage without explicit operator authorization.
10. **SAC-10 (Fail-Closed Quarantine Recovery):** Any task interruption, timeout, broker failure, or crash transitions the task directly to `QUARANTINED`.
11. **SAC-11 (Kernel Process Containment):** The QEMU process and all descendant processes are terminated synchronously on orchestrator exit via Win32 Job Object.
