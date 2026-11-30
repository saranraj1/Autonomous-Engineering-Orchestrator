# AEO Stage 0.6.18 — Architecture Decision Record & Security Qualification

**Date:** November 10, 2026  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.18 — Disposable VM Execution Harness Specification  
**Classification:** P0 Execution Trust Boundary — Formal Architecture Decision Record (ADR)  
**Target Architecture:** Candidate Option C (QEMU + WHPX + Immutable Base Image + QCOW2 Overlay)  
**Current Operating Posture:** Option A Active; Option B Unprovisioned  
**Production Status:** NO-GO for unattended untrusted execution  
**Implementation Authorization:** NOT GRANTED (Specification and Feasibility Only)  

---

## 1. Context & Architectural Problem Statement

Previous stages (0.6.10 through 0.6.17) demonstrated that running untrusted, project-controlled engineering workloads directly under the host operating system—even with dedicated standard worker accounts (`aeo-worker`), environment sanitization, Job Object process containment, and offline registry hive restoration—leaves persistent user-level registry, profile, and system state that cannot be reliably or mathematically reset without kernel-level isolation boundaries.

Stage 0.6.17 investigated three architectural candidates and recommended investigating **Candidate Option C (Disposable VM Execution Harness via WHPX + QEMU)** as the only mathematically sound isolation boundary.

Stage 0.6.18 was commissioned to assess host feasibility, design the complete lifecycle and threat model, formalize technical specifications, author a rigorous specification test suite, and answer twelve explicit architectural questions.

---

## 2. Answers to the Twelve Explicit Architecture Decision Questions

### Question 1: Can this host support the proposed VM architecture?
- **Decision:** **`FEASIBLE_BUT_UNVALIDATED`**
- **Technical Basis:** Empirical read-only inspection confirmed that the host (Windows 11 Home Single Language, Build 26200, 64-bit AMD64) features an AMD Ryzen 5 processor with active AMD-V and SLAT hardware virtualization extensions, and the Windows Hypervisor Platform (WHPX) is functioning (WSL2 is active). However, because no QEMU binary is installed and no live VM has booted under WHPX on this host, it is classified as feasible but empirically unvalidated.

### Question 2: Is QEMU-WHPX a viable implementation candidate?
- **Decision:** **`QUALIFIED_FOR_SPECIFICATION`**
- **Technical Basis:** QEMU with `-accel whpx` runs entirely in user mode under standard unprivileged user accounts (`tamil`), requires zero third-party kernel drivers, supports sparse QCOW2 copy-on-write overlays, and natively supports virtio-serial communication over Windows named pipes. It can be encapsulated within Win32 Job Objects (`kill_on_job_close = True`).

### Question 3: Which guest OS is the most practical initial choice?
- **Decision:** **`QUALIFIED_FOR_SPECIFICATION` — Minimal Engineering Linux Guest (Debian / Alpine)**
- **Technical Basis:** A lightweight Linux guest image requires only 800 MB - 2 GB disk space and 512 MB - 2 GB RAM, booting in 1.5 - 3.5 seconds. On this host (which has 7.34 GB total RAM with ~0.84 - 1.5 GB available, and 31.08 GB free disk space), a full Windows 11 guest (requiring 20 GB disk and 4 GB RAM) would consume 65% of all free disk and induce severe host memory thrashing. Linux is the overwhelmingly superior initial target.

### Question 4: What is the smallest acceptable host-guest communication surface?
- **Decision:** **`QUALIFIED_FOR_SPECIFICATION` — Framed JSON-RPC over Virtio-Serial Named Pipe**
- **Technical Basis:** Virtio-serial (`-device virtio-serial-pci -chardev pipe`) completely avoids exposing a network stack, socket listeners, or shared filesystem drivers (like VirtioFS/9P). Every frame is authenticated via HMAC-SHA256 bound to `task_id`, `vm_instance_id`, and a session nonce. Only six non-destructive verbs are allowed. Arbitrary host commands are strictly rejected.

### Question 5: How should workspaces enter and leave the VM?
- **Decision:** **`QUALIFIED_FOR_SPECIFICATION` — Bounded Input and Output Archives (tar.gz / zip)**
- **Technical Basis:** The host orchestrator packages sanitized task files into `task_input.tar.gz` (excluding `.git/` and secrets). The guest unpacks into a private scratch disk, executes the workload, and packages results into `task_output.tar.gz` streamed back across virtio-serial. Unrestricted directory sharing is strictly rejected.

### Question 6: How will the host validate untrusted outputs?
- **Decision:** **`QUALIFIED_FOR_SPECIFICATION` — Host Quarantine Staging with Deep Inspection & Human Gate**
- **Technical Basis:** Output archives are unpacked strictly into a disposable quarantine directory (`C:\AEO\quarantine\`). The `QuarantineSanitizer` rejects path traversal (`..`), absolute paths, Windows Alternate Data Streams (`:`), DOS device names (`CON`, `NUL`), symlinks, and reparse points. The orchestrator independently verifies tests and diffs. Merging into canonical Git requires explicit human operator authorization.

### Question 7: How will network access be controlled?
- **Decision:** **`QUALIFIED_FOR_SPECIFICATION` — Mode 1 (Network Disabled) by Default**
- **Technical Basis:** Default execution uses `-net none`, completely blocking outbound network access, data exfiltration, and local port probing. If dependency acquisition is required, Mode 2 (Restricted Outbound via host forward proxy) is granted with strict domain allowlists. Overlay rollback is explicitly documented as incapable of undoing network side effects.

### Question 8: How will credentials remain outside the guest?
- **Decision:** **`QUALIFIED_FOR_SPECIFICATION` — Strict Exclusion & Ephemeral Scoped Tokens**
- **Technical Basis:** Host DPAPI secrets, SSH keys, GitHub tokens, and orchestrator signing keys are never mounted, passed, or inherited by the guest. Environment variables are sanitized. If external access is necessary, the host issues short-lived, task-scoped tokens with strict cryptographic TTL ($\le 300$s).

### Question 9: How will crashes and orphaned VM processes be handled?
- **Decision:** **`QUALIFIED_FOR_SPECIFICATION` — Win32 Job Object Containment & Durable Journal Recovery**
- **Technical Basis:** The QEMU process is assigned to a Win32 Job Object with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE (0x2000)`, guaranteeing synchronous process tree termination if the orchestrator terminates. On startup, the orchestrator scans `vm_lifecycle_journal.json`, detects incomplete tasks, forcefully terminates orphaned PIDs, shreds unreferenced overlays, and marks incomplete tasks as `QUARANTINED`.

### Question 10: What resources and concurrency can the host realistically support?
- **Decision:** **`QUALIFIED_FOR_SPECIFICATION` — Concurrency Limit $N = 1$ (Strictly Serialized)**
- **Technical Basis:** Host physical RAM is 7.34 GB, with ~0.84 - 1.5 GB currently free under typical desktop use. Free disk space is 31.08 GB. Running $N \ge 2$ VMs simultaneously would induce swap thrashing and disk exhaustion. Concurrency must be strictly $N = 1$, allocating at most 2 vCPUs and 2 GB vRAM to the guest.

### Question 11: Which requirements remain unqualified?
- **Decision:** **`UNQUALIFIED` (Pending Physical Validation)**
- **Technical Basis:** The following four requirements remain unqualified until a physical prototype is built and tested:
  1. Live boot performance and WHPX acceleration stability of portable QEMU on Windows 11 Build 26200.
  2. End-to-end virtio-serial named pipe throughput under sustained load on Windows host.
  3. Live guest toolchain installation inside a custom Linux base image.
  4. Real-world hypervisor breakout resilience testing against patched QEMU builds.

### Question 12: What must happen before implementation is authorized?
- **Decision:** **`REQUIRES_ADMINISTRATIVE_AUTHORIZATION` & Stage Gate Approval**
- **Technical Basis:** Before implementing Option C in production:
  1. Operator must authorize downloading a standalone portable QEMU release.
  2. Base image construction pipeline must be established and cryptographically signed.
  3. A dedicated Stage 0.6.19 prototype must execute sandboxed benchmarks in an isolated directory.
  4. Adversarial security testing must validate QEMU process tree containment under simulated crash conditions.

---

## 3. Formal Qualification Status Summary

| Architectural Component | Qualification Verdict | Operational Status |
| :--- | :--- | :--- |
| **Host Feasibility (Windows 11 Home, AMD-V, SLAT, WHPX)** | **FEASIBLE_BUT_UNVALIDATED** | Hardware active; QEMU binary uninstalled |
| **Option C Architecture & Trust Boundary Model** | **QUALIFIED_FOR_SPECIFICATION** | Comprehensive specification complete |
| **13-State Lifecycle & 12 Failure Pathways** | **QUALIFIED_FOR_SPECIFICATION** | Verified in test suite (25 tests passing) |
| **Virtio-Serial Broker Protocol & Framing** | **QUALIFIED_FOR_SPECIFICATION** | Verified in test suite |
| **Workspace Archive Transfer & Quarantine** | **QUALIFIED_FOR_SPECIFICATION** | Verified path traversal & symlink rejection |
| **Network Modes & Side-Effect Non-Reversibility** | **QUALIFIED_FOR_SPECIFICATION** | Mode 1 default enforced |
| **Host Credential Exclusion & DPAPI Segregation** | **QUALIFIED_FOR_SPECIFICATION** | Verified zero secret exposure |
| **Job Object Process Containment & Crash Recovery** | **QUALIFIED_FOR_SPECIFICATION** | Win32 Job Object & Journal verified |
| **Production Execution Posture** | **NO-GO FOR UNATTENDED EXECUTION** | Prototype implementation unvalidated |
| **Implementation Authorization** | **NOT GRANTED** | Formal Stage 0.6.18 exit criteria met |

**Primary Architectural Verdict:**
```
OPTION_C_DISPOSABLE_VM_HARNESS_QUALIFIED_FOR_SPECIFICATION_PENDING_PROTOTYPE_AUTHORIZATION
```
