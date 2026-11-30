# AEO Stage 0.6.18 — QCOW2 Overlay Lifecycle & Guest Disk Layout Design

**Date:** November 10, 2026  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.18 — Disposable VM Execution Harness Specification  
**Classification:** P0 Execution Trust Boundary — Disk Lifecycle & State Transition Design  
**Target Architecture:** Option C — QCOW2 Disposable Overlays on WHPX  

---

## 1. The 13-State VM Lifecycle State Machine

The disposable VM execution harness operates under an explicit, deterministic 13-state sequential lifecycle with 12 guarded failure pathways:

```mermaid
stateDiagram-v2
    [*] --> TASK_RECEIVED
    TASK_RECEIVED --> TASK_VALIDATED : Task Schema & Scope Validated
    TASK_VALIDATED --> BASE_IMAGE_VERIFIED : Base Image SHA-256 Matches
    BASE_IMAGE_VERIFIED --> OVERLAY_CREATED : Sparse QCOW2 Created
    OVERLAY_CREATED --> VM_CONFIGURED : Device Hardware Mapped
    VM_CONFIGURED --> VM_STARTED : QEMU In Job Object Started
    VM_STARTED --> TASK_TRANSFERRED : Input Archive Delivered
    TASK_TRANSFERRED --> TASK_EXECUTING : Workload Running in Guest
    TASK_EXECUTING --> RESULTS_COLLECTED : Output Archive Streamed Back
    RESULTS_COLLECTED --> VM_TERMINATED : QEMU Drained & Killed
    VM_TERMINATED --> OVERLAY_DISCARDED : Overlay Unlinked & Shredded
    OVERLAY_DISCARDED --> HOST_OUTPUT_VALIDATED : Quarantine & Verification Pass
    HOST_OUTPUT_VALIDATED --> TASK_COMPLETED : Human Gate Approved
    TASK_COMPLETED --> [*]

    %% Failure Transitions
    BASE_IMAGE_VERIFIED --> BASE_IMAGE_INVALID : Hash Mismatch / Corruption
    OVERLAY_CREATED --> OVERLAY_CREATION_FAILED : Disk Full / qemu-img Error
    VM_CONFIGURED --> VM_START_FAILED : WHPX / Resource Failure
    VM_STARTED --> GUEST_UNRESPONSIVE : Boot Timeout / Kernel Panic
    TASK_TRANSFERRED --> BROKER_FAILURE : Virtio Pipe Disconnect / Malformed
    TASK_EXECUTING --> TASK_TIMEOUT : Exceeded Task Time Limit
    TASK_EXECUTING --> RESOURCE_LIMIT_EXCEEDED : vRAM / Disk Quota Exhausted
    TASK_EXECUTING --> VM_CRASHED : QEMU Process Crash
    TASK_EXECUTING --> FORCED_TERMINATION : Operator Interrupt
    HOST_OUTPUT_VALIDATED --> RESULT_VALIDATION_FAILED : Traversal / Reparse / Bad Diff
    VM_TERMINATED --> CLEANUP_FAILED : File Lock on Overlay
    OVERLAY_DISCARDED --> CLEANUP_FAILED : Overlay Cannot Be Deleted

    BASE_IMAGE_INVALID --> QUARANTINED
    OVERLAY_CREATION_FAILED --> QUARANTINED
    VM_START_FAILED --> QUARANTINED
    GUEST_UNRESPONSIVE --> QUARANTINED
    BROKER_FAILURE --> QUARANTINED
    TASK_TIMEOUT --> QUARANTINED
    RESOURCE_LIMIT_EXCEEDED --> QUARANTINED
    VM_CRASHED --> QUARANTINED
    FORCED_TERMINATION --> QUARANTINED
    RESULT_VALIDATION_FAILED --> QUARANTINED
    CLEANUP_FAILED --> QUARANTINED
```

### 1.1 State Transition Definitions & Invariants

| State | Entry Conditions | Allowed Operations | Timeouts / Quotas | Exit Conditions | Failure Transition |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`TASK_RECEIVED`** | Task request enqueued by orchestrator | Validate JSON schema, parameters, and paths | 5 seconds | Valid task parameters | `QUARANTINED` |
| **`TASK_VALIDATED`** | Task scope matches project boundary | Authorize task execution plan | 5 seconds | Task approved for VM execution | `QUARANTINED` |
| **`BASE_IMAGE_VERIFIED`** | Base image file present on host | Verify SHA-256 digest against approved registry | 10 seconds | Cryptographic hash match confirmed | `BASE_IMAGE_INVALID` |
| **`OVERLAY_CREATED`** | Base image verified immutable | Execute `qemu-img create -f qcow2 -b base.qcow2 -F qcow2 task.qcow2` | 10 seconds / Max 10 GB quota | Valid sparse QCOW2 overlay created | `OVERLAY_CREATION_FAILED` |
| **`VM_CONFIGURED`** | Overlay file initialized | Configure vCPU, vRAM, virtio-serial named pipe | 5 seconds | QEMU launch command assembled | `VM_START_FAILED` |
| **`VM_STARTED`** | QEMU assigned to Win32 Job Object | QEMU process executes `-accel whpx` | 30 seconds boot timeout | Guest agent handshake received over virtio | `VM_START_FAILED` / `GUEST_UNRESPONSIVE` |
| **`TASK_TRANSFERRED`** | Guest agent ready for input | Stream input archive (`task_input.tar.gz`) across virtio | 60 seconds / Max 50 MB | Archive receipt acknowledged by guest | `BROKER_FAILURE` |
| **`TASK_EXECUTING`** | Input archive unpacked in guest scratch | Guest runs build, test, repair loop | Task specific (e.g. 300s) / 2 GB vRAM | Guest agent signals completion | `TASK_TIMEOUT` / `RESOURCE_LIMIT_EXCEEDED` / `VM_CRASHED` |
| **`RESULTS_COLLECTED`** | Execution finished in guest | Stream output archive (`task_output.tar.gz`) back to host | 60 seconds / Max 50 MB | Full archive chunks validated on host | `BROKER_FAILURE` |
| **`VM_TERMINATED`** | Output archive safely staged on host | Send guest ACPI powerdown; drain Job Object | 15 seconds | QEMU process confirmed dead (PID absent) | `FORCED_TERMINATION` / `CLEANUP_FAILED` |
| **`OVERLAY_DISCARDED`** | QEMU process completely terminated | Unlink and securely delete task QCOW2 overlay file | 10 seconds | File deletion confirmed via Win32 API | `CLEANUP_FAILED` |
| **`HOST_OUTPUT_VALIDATED`** | Overlay destroyed; host isolated | Unpack to Quarantine Staging; inspect diffs & paths | 60 seconds | Path sanitization and test validation pass | `RESULT_VALIDATION_FAILED` |
| **`TASK_COMPLETED`** | Independent validation passed | Require human gate approval before Git integration | Operator controlled | Canonical integration completed | `QUARANTINED` |

---

## 2. Immutable Base Image Specification

The base image serves as the cryptographic ground truth for all execution instances.

### 2.1 Guest Operating System Selection: Linux vs. Windows
A thorough comparison between guest OS candidates on this Windows 11 Home host:

| Architectural Dimension | Lightweight Linux Guest (Alpine / Debian Minimal) | Engineering Linux Guest (Debian / Ubuntu Minimal) | Windows Engineering Guest (WinPE / Windows 11 Dev) |
| :--- | :--- | :--- | :--- |
| **Base Disk Size** | **~800 MB - 1.2 GB** | **~2.5 GB - 4.0 GB** | **18.0 GB - 25.0 GB** |
| **Minimum RAM** | **512 MB** | **1,536 MB - 2,048 MB** | **3,584 MB - 4,096 MB** |
| **Boot Latency** | **1.2s - 2.5s** | **3.0s - 5.5s** | **15.0s - 30.0s** |
| **Host Disk Impact (31 GB Free)** | Consumes **3.8%** of free space | Consumes **12.9%** of free space | Consumes **70%+** of free space (CRITICAL HAZARD) |
| **Host RAM Impact (7.34 GB Total)** | Consumes **6.8%** of RAM | Consumes **27.2%** of RAM | Consumes **54.4%** of RAM (Induces heavy host swapping) |
| **Toolchain Support** | Python 3.11, Git, minimal C toolchain | Full Python, Git, Node.js, Rust, GCC, Clang | Native MSBuild, Win32 API, PowerShell, .NET |
| **Licensing / Activation** | Open Source (GPL/MIT/BSD) | Open Source (GPL/MIT/BSD) | Requires Windows volume licensing / evaluation timer |
| **Recommendation** | **Primary Evaluation Candidate** | **Recommended Production Target** | **Specialized Use Only (Requires host hardware upgrade)** |

### 2.2 Base Image Cryptographic Verification
1. **Manifest Registration:** The orchestrator maintains `base_images.json` with cryptographic SHA-256 digests.
2. **Preflight Hash Check:** Before every VM startup, the orchestrator computes the SHA-256 of `base.qcow2`.
3. **Read-Only Enactment:** The backing file is opened with read-only attributes on NTFS (`attrib +R base.qcow2`) and specified to QEMU with `read-only=on`.

---

## 3. QCOW2 Disposable Overlay Mechanics

```mermaid
flowchart LR
    subgraph Backing_Store ["Read-Only Storage"]
        Base["base.qcow2<br/>(Immutable, Signed SHA-256)<br/>attrib +R"]
    end
    
    subgraph Ephemeral_Layer ["Disposable Per-Task Storage"]
        Overlay["task_101.qcow2<br/>(Sparse Copy-On-Write)<br/>Max Quota: 10 GB"]
    end
    
    subgraph Guest_Filesystem ["Guest VFS"]
        RootFS["/ (Root Filesystem)"]
        Scratch["/workspace/scratch/"]
    end

    Base -->|"Backing File (Read)"| Overlay
    Overlay -->|"Writes Diverted To Overlay"| RootFS
    RootFS --> Scratch
```

### 3.1 Overlay Creation
```bash
qemu-img.exe create -f qcow2 -b "C:\AEO\images\base.qcow2" -F qcow2 "C:\AEO\overlays\task_101.qcow2" 20G
```
- `-b base.qcow2`: Sets the backing file reference.
- `-F qcow2`: Explicitly enforces the backing file format, preventing format-probing vulnerabilities.
- Initial size on disk is $< 200$ KB (sparse header only).

### 3.2 Overlay Disposal & Secure Deletion
Upon VM termination:
1. Orchestrator verifies QEMU PID has exited.
2. Closes all file handles.
3. Unlinks `task_101.qcow2`.
4. Overwrites header blocks with cryptographic zeros before unlinking to eliminate residual task data.

---

## 4. Fundamental Boundary Correction: Scope of QCOW2 Rollback

> [!CAUTION]
> **Mandatory Security Rule:** Never claim that discarding an overlay reverses every side effect.

Discarding a task-specific disposable virtual disk overlay restores the guest disk to its immutable backing image, subject to:
1. **Persistent Virtual Devices:** Hardware devices with non-volatile flash or host-backed buffers.
2. **Host Integration Channels:** Data transferred across virtio-serial or network sockets to host-side daemons.
3. **External Side Effects:** Outbound HTTP requests, Git pushes, external API calls, webhook triggers.
4. **Shared Host Resources:** Host CPU time, host memory pages, host network interface utilization.
5. **Hypervisor Implementation Risks:** Microarchitectural side-channels (Spectre/Meltdown variants) or hypervisor breakout vulnerabilities.
