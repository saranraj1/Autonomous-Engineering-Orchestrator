# AEO Stage 0.6.18 — Disposable VM Architecture & Trust Boundary Specification

**Date:** November 10, 2026  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.18 — Disposable VM Execution Harness Specification  
**Classification:** P0 Execution Trust Boundary — Core Architecture Specification  
**Architecture:** Option C — Disposable VM Execution Harness (QEMU + WHPX + QCOW2)  
**Host Platform:** Windows 11 Home Single Language (OS Build 26200, AMD64, NTFS)  
**Operating Posture:** Option A Active; Option B Unprovisioned  
**Production Status:** NO-GO for unattended untrusted execution  

---

## 1. Architectural Mission & Core Principle

The mission of Candidate Option C is to provide an execution boundary capable of running arbitrary, project-controlled engineering tasks (including code builds, test executions, dependency resolutions, and repair loops) inside isolated virtual machines without exposing the host orchestrator, host credentials, canonical Git repositories, or unrelated host files.

### 1.1 Core Principle
```
UNTRUSTED GUEST EXECUTION + NARROW HOST CAPABILITIES + INDEPENDENT HOST VALIDATION
```
1. **The Guest is Untrusted:** Any process, user, daemon, or kernel state inside the guest virtual machine is considered hostile or compromised by untrusted project code.
2. **Narrow Host Capabilities:** The host exposes zero general-purpose command shells, zero filesystem mount points, zero credential caches, and zero direct Git mutation interfaces to the guest.
3. **Independent Host Validation:** The host never trusts execution claims, test outputs, or status codes reported by the guest. All artifacts, diffs, test logs, and Git commits are independently inspected, quarantined, and verified by the host orchestrator before canonical integration.

---

## 2. System Architecture & Trust Boundary Model

The AEO Disposable VM Execution Harness divides the computing environment into four distinct trust boundaries:

```mermaid
flowchart TD
    subgraph Host_TCB ["Host Trusted Computing Base (Windows 11 Home - User tamil)"]
        Orchestrator["AEO Host Orchestrator<br/>(Planner, Task Graph, Verification Engine)"]
        JobObject["Win32 Job Object<br/>(Process Containment: kill_on_close = True)"]
        Broker["Host-Side Virtio-Serial Broker<br/>(Narrow Protocol, HMAC Validation)"]
        Quarantine["Host Quarantine Staging<br/>(Path Normalizer, Symlink & Reparse Rejector)"]
        CanonicalRepo["Canonical Git Repository<br/>(Offline / Human Gated)"]
        CredentialVault["Host Credential Vault<br/>(DPAPI, SSH Keys, GitHub Tokens)"]
    end

    subgraph Hypervisor_Ring ["Hardware Virtualization Boundary (Ring -1)"]
        WHPX["Windows Hypervisor Platform (WHPX)<br/>(SLAT / AMD-V Hardware Virtualization)"]
    end

    subgraph Disposable_VM ["Disposable VM Execution Harness (Untrusted)"]
        QEMUProcess["qemu-system-x86_64.exe<br/>(Host Process in Job Object)"]
        
        subgraph Guest_Hardware ["Virtual Hardware Environment"]
            vCPU["Virtual CPUs (1-2 vCPUs)"]
            vRAM["Guest RAM (512MB - 2GB)"]
            VirtioSerialDev["Virtio-Serial Device"]
            
            subgraph Storage_Layer ["Guest Virtual Disk"]
                BaseImage[("Immutable Base Image<br/>(read-only backing file)")]
                Overlay[("Task QCOW2 Overlay<br/>(disposable write layer)")]
            end
        end

        subgraph Guest_OS ["Guest OS & Workload (Untrusted Ring 0 / Ring 3)"]
            GuestKernel["Guest Linux / Windows Kernel"]
            GuestDaemon["AEO Guest Agent<br/>(Task Runner, Local Execution)"]
            UntrustedCode["Project Code Execution<br/>(Tests, Scripts, Compilers)"]
        end
    end

    %% Interactions & Boundaries
    Orchestrator -->|"Assigns Process PID"| JobObject
    JobObject -->|"Strict Process Containment"| QEMUProcess
    Orchestrator -->|"Manages"| Broker
    CredentialVault -.->|"STRICTLY BLOCKED: No Host Secrets"| Guest_OS
    
    QEMUProcess -->|"Accelerated via"| WHPX
    WHPX -->|"Isolates Guest Hardware"| Guest_Hardware
    
    Broker <==|"Bidirectional Virtio-Serial Pipe<br/>(Framed JSON-RPC, HMAC Signed)"| VirtioSerialDev
    VirtioSerialDev <--> GuestDaemon
    GuestDaemon --> UntrustedCode
    
    BaseImage -->|"Read-Only Backing"| Overlay
    Overlay -->|"Mounts as root / scratch"| Guest_OS
    
    GuestDaemon ==>|"Returns Output Archive"| Broker
    Broker ==>|"Unpacks to Staging"| Quarantine
    Quarantine ==>|"Validates Paths, No Reparse/ADS"| Orchestrator
    Orchestrator ==>|"Human Approval Gate"| CanonicalRepo
```

### 2.1 Trust Boundary Descriptions

| Component | Trust Level | Boundary Mechanism | Invariant Guaranteed |
| :--- | :--- | :--- | :--- |
| **Host Orchestrator** | **TCB (Trusted)** | Standard Win32 user space | Holds orchestrator intelligence, planning graph, verification rules. |
| **Credential Vault** | **TCB (Trusted)** | Windows DPAPI CurrentUser | Strictly isolated on host; zero host DPAPI keys or credentials exposed to VM. |
| **Canonical Repository** | **TCB (Trusted)** | NTFS ACLs + Local Git metadata | Read-only to task generation; canonical commits require human approval. |
| **Host Virtio Broker** | **TCB (Trusted)** | Named pipe (`\\.\pipe\aeo-broker-...`) | Narrow JSON-RPC framing; rejects arbitrary host execution requests. |
| **QEMU Process** | **Host Process (Confined)** | Win32 Job Object | Kernel-enforced tree termination (`kill_on_close = True`); cannot escape Job. |
| **WHPX Hypervisor** | **Hardware Boundary** | AMD-V / SLAT (Ring -1) | Enforces guest hardware address virtualization and CPU execution state. |
| **Guest OS & Code** | **UNTRUSTED** | QCOW2 Virtual Disk + RAM | Arbitrary project code execution; cannot write to host filesystem directly. |
| **QCOW2 Overlay** | **Ephemeral** | Sparse Copy-on-Write overlay | Captures all guest disk mutations; discarded and deleted on task exit. |
| **Quarantine Staging** | **Verification Zone** | Disposable staging directory | Inspects guest output archives before any host worktree or Git ingestion. |

---

## 3. Host Process Containment Specification

To guarantee that the QEMU process cannot outlive the host orchestrator or consume unbounded host resources, process containment is enforced via the Win32 Job Object subsystem:

### 3.1 Job Object Configuration
1. **Creation and Limit Assignment:**
   - Limit Flags: `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE (0x2000)` combined with `JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION (0x0400)`.
   - Active Process Limit: Explicitly bounded (e.g., maximum 8 processes to prevent fork-bombs inside helper tools).
   - Peak Job Memory Limit: Enforced at the Job level (e.g., 2,560 MB for Engineering Linux) to protect host memory.
2. **Launch Sequence:**
   - Launch `qemu-system-x86_64.exe` with `CREATE_SUSPENDED (0x00000004)`.
   - Call `AssignProcessToJobObject(hJob, hProcess)`.
   - Resume thread with `ResumeThread(hThread)`.
   - This eliminates the race condition where a child could spawn or crash before containment is established.
3. **Guaranteed Drain on Close:**
   - When the orchestrator exits, crashes, or closes the Job Object handle, the Windows kernel synchronously terminates all processes associated with the Job Object.

---

## 4. End-to-End Execution Workflow

1. **Task Planning:** Orchestrator plans task $T_k$ and defines input scope.
2. **Environment Allocation:**
   - Verify immutable base image SHA-256 digest against approved registry.
   - Allocate disposable QCOW2 overlay: `task_Tk_overlay.qcow2`.
   - Generate task session nonce $N_k$ and ephemeral HMAC secret key $K_k$.
3. **VM Start & Handshake:**
   - QEMU launched under Job Object with `-accel whpx -drive file=task_Tk_overlay.qcow2,backing=base.qcow2 -device virtio-serial -chardev pipe...`.
   - Guest boots and Guest Daemon transmits `READY_FOR_INPUT` frame over virtio-serial.
   - Broker verifies session nonce and HMAC digest.
4. **Input Archive Streaming:**
   - Host packages sanitized task worktree (excluding `.git/`) into bounded archive `task_input.tar.gz`.
   - Broker streams archive chunks to guest agent.
5. **Autonomous Guest Execution:**
   - Guest unpacks archive into `/workspace/scratch/`.
   - Guest executes engineering commands (e.g. `pytest`, `cargo test`, `npm test`), bounded repair attempts, and records structured execution logs.
6. **Output Collection:**
   - Guest packages modified worktree files into `task_output.tar.gz`.
   - Guest streams output chunks back to Host Broker.
   - Guest issues `REQUEST_SHUTDOWN`.
7. **Clean Teardown & Overlay Disposal:**
   - Host terminates QEMU process cleanly via Job Object.
   - Host unlinks and securely deletes `task_Tk_overlay.qcow2`.
8. **Independent Host Verification:**
   - Host unpacks output archive into Quarantine Staging.
   - Validates path safety, rejects symlinks/reparse points/ADS, runs test regression battery.
   - Submits changes to operator for canonical Git integration approval.
