# AEO Stage 0.6.19 — Independent Output Validation Architecture Specification

**Date:** November 11, 2026  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.19 — Execution Boundary Corrections & Prototype Readiness Gate  
**Priority:** P0 Verification Security Gate (Finding F02)  
**Core Invariant:** The host orchestrator must NEVER execute returned project code.  

---

## 1. Executive Summary & Defect Remediation (Finding F02)

Stage 0.6.18 proposed that returned guest task output would undergo "independent host-side test verification." Stage 0.6.19 identifies this as a fatal security flaw:

> **The Verification Hazard:** If the host orchestrator executes returned test scripts, build commands, or tools (`pytest`, `npm test`, `cargo build`) directly on the Windows host, any adversarial or compromised payload returned by the guest executes with the host user's full privileges. The hypervisor boundary is rendered meaningless if the host willingly executes untrusted code after extraction.

Stage 0.6.19 establishes the **Two-Environment Serialized Validation Architecture**:
$$\text{Environment 1 (Execution VM)} \longrightarrow \text{Host Static Gate} \longrightarrow \text{Environment 2 (Validation VM)} \longrightarrow \text{Human Approval Gate}$$

The trusted host performs **only static, parser-hardened inspections** (hashes, diff parsing, path verification). All dynamic execution (tests, compilation, linting) occurs strictly inside isolated virtual machines.

---

## 2. The Three Architectural Environments

```mermaid
flowchart TD
    subgraph Env1 ["Environment 1: Engineering Execution VM (Untrusted)"]
        E1_Base[("Immutable Base Image (Read-Only)")]
        E1_Overlay[("Task Overlay 1 (Disposable)")]
        E1_Workload["Untrusted Engineering Workload<br/>(Task Code, Scripts, Repair Loops)"]
        E1_Output["Generate: task_output.tar.gz + manifest.json"]
    end

    subgraph Host_TCB ["Trusted Host Orchestrator (Windows 11 Home)"]
        Quarantine["Quarantine Staging Directory<br/>(No Code Execution)"]
        StaticValidator["Static Parser & Normalizer<br/>(Path Traversal, ADS, Reparse, AST Checks)"]
        DiffEngine["Canonical Diff Generator<br/>(Computes Exact Content Diff)"]
        HumanGate["Human Operator Approval Gate<br/>(Cryptographic Diff-Bound Token)"]
        GitQuarantine["Canonical Git Import Authority"]
    end

    subgraph Env2 ["Environment 2: Independent Validation VM (Untrusted Sandboxed)"]
        E2_Base[("Immutable Base Image (Read-Only)")]
        E2_Overlay[("Fresh Disposable Overlay 2")]
        E2_Runner["Independent Verification Runner<br/>(Executes Candidate Tests in Clean VM)"]
        E2_Receipt["Produces Cryptographic Validation Receipt"]
    end

    E1_Base --> E1_Overlay --> E1_Workload --> E1_Output
    E1_Output ==>|"Streamed via Virtio-Serial"| Quarantine
    Quarantine --> StaticValidator --> DiffEngine
    
    DiffEngine ==>|"Packages Clean Candidate Source"| E2_Runner
    E2_Base --> E2_Overlay --> E2_Runner --> E2_Receipt
    
    E2_Receipt ==>|"Streamed back to Host"| DiffEngine
    DiffEngine --> HumanGate --> GitQuarantine
```

### 2.1 Environmental Boundary Specifications

| Environment | Purpose | Lifetime | Network State | Credential State | Storage Isolation |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Environment 1: Execution VM** | Executes primary task, generates diffs, runs autonomous repair loops. | Ephemeral (Task duration, e.g. 300s). | Mode 1 (Disabled) or Mode 2 (Restricted Proxy). | Zero host credentials; optional 300s task token. | Ephemeral QCOW2 Overlay 1; destroyed immediately upon output transfer. |
| **Host Orchestrator (TCB)** | Static analysis, manifest verification, diff calculation, token management. | Permanent (Host process). | Host network. | Host DPAPI, canonical Git access. | Quarantine staging directory; NEVER executes returned files. |
| **Environment 2: Validation VM** | Independent verification of candidate code from a pristine baseline. | Ephemeral (Test duration, e.g. 120s). | **STRICTLY MODE 1 (NETWORK DISABLED)**. | **ZERO CREDENTIALS**. | Fresh Ephemeral QCOW2 Overlay 2; zero inheritance from Environment 1. |

---

## 3. Serialized Two-VM Lifecycle & Hardware Feasibility

Because the host is constrained to **7.34 GB physical RAM** with ~0.84–1.5 GB available, running Environment 1 and Environment 2 concurrently is strictly prohibited. The validation sequence is strictly serialized:

```mermaid
sequenceDiagram
    autonumber
    participant Host as Host Orchestrator (TCB)
    participant VM1 as Environment 1 (Execution VM)
    participant Q as Host Quarantine Staging
    participant VM2 as Environment 2 (Validation VM)
    participant Human as Human Operator

    Host->>VM1: 1. Launch VM1 with Overlay 1 & Task Input
    VM1->>VM1: 2. Execute Workload & Autonomous Tests
    VM1->>Q: 3. Stream task_output.tar.gz + manifest.json
    Host->>VM1: 4. Terminate VM1 & Shred Overlay 1
    Note over VM1: VM1 completely destroyed. RAM released to host.
    
    Host->>Q: 5. Static Validation (Paths, ADS, Symlinks, Formats)
    alt Static Validation Fails
        Host->>Host: Transition to QUARANTINED (Abort)
    end
    
    Host->>VM2: 6. Launch VM2 from Clean Base Image with Fresh Overlay 2
    Host->>VM2: 7. Inject Candidate Code into Clean Scratch
    VM2->>VM2: 8. Run Verification Battery in Clean VM (No Network)
    VM2->>Host: 9. Stream Validation Receipt & Raw Execution Logs
    Host->>VM2: 10. Terminate VM2 & Shred Overlay 2
    Note over VM2: VM2 completely destroyed. RAM released to host.
    
    alt Validation Failed
        Host->>Host: Transition to RESULT_VALIDATION_FAILED (Abort)
    end
    
    Host->>Human: 11. Present Verified Diff + Clean VM Receipt
    Human->>Host: 12. Submit Signed DirectMergeAuthorization Token
    Host->>Host: 13. Canonical Git Commit & Integration
```

---

## 4. Host Static Inspection Gate

Before candidate files can enter Environment 2, the host static validator executes non-executing inspections:
1. **Archive Safety:** Quarantine unpacker enforces bounds (max 100 MB, max 1,000 files).
2. **Path Sanitization:** Rejects `..`, absolute paths, drive letters (`C:`), Windows ADS (`:`), and DOS device names (`CON`, `NUL`).
3. **Symlink and Reparse Rejection:** Rejects any symbolic link or junction.
4. **Git Metadata Protection:** Strictly rejects any path starting with `.git/` or containing `.git/`. Legitimate repository files such as `.gitignore` and `.gitattributes` are permitted if valid text files.
5. **Executable Header Inspection:** If the project is Python/TypeScript, binary executables (PE `.exe`, ELF binaries) are flagged or rejected unless explicitly whitelisted in the task contract.

---

## 5. Security & Resource Analysis

### 5.1 Security Advantages
1. **Zero Host Code Execution:** Even if Environment 1 returns a poisoned `conftest.py`, a malicious `setup.py`, or an exploit targeting `pytest`, it is executed only inside Environment 2. If Environment 2 crashes or hangs, the host is completely unaffected.
2. **Zero Side-Effect Inheritance:** Environment 2 boots from the pristine, immutable base image. Any persistent malware, Trojan, modified system utility, or backdoored package installed in Environment 1's overlay is eliminated.
3. **No Network in Validation:** Environment 2 runs strictly with `-net none`. Candidate tests cannot exfiltrate data, call external webhooks, or rely on unverified third-party network downloads.

### 5.2 Resource Trade-offs
- **Execution Overhead:** Running two serialized VMs increases total task turnaround time by the boot and teardown duration of the second VM (~5 to 8 seconds for a lightweight Linux guest).
- **Host RAM Feasibility:** Because VM1 is terminated and its QEMU process drained before VM2 is launched, host memory consumption never exceeds a single VM instance ($\le 1$ GB RAM).
