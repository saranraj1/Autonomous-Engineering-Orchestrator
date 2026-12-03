# AEO Stage 0.6.19 — Resource Budget, Storage Quotas & Crash Recovery Assessment

**Date:** November 11, 2026  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.19 — Execution Boundary Corrections & Prototype Readiness Gate  
**Priority:** P1 Resource & Recovery Hardening (Findings F05, F08, F09, F11)  
**Host Hardware Baseline:** 7.34 GB Physical RAM, AMD Ryzen 5 (6c/12t), 31.08 GB Free Disk (`C:\`)  

---

## 1. Executive Summary & Defect Remediation

Stage 0.6.18 contained several resource-model and recovery deficiencies:
1. **Finding F05:** Proposed a 2 GB guest memory allocation despite measured host available RAM being only ~0.84–1.5 GB.
2. **Finding F08:** Assumed host Win32 Job Object limits directly constrained guest Linux processes.
3. **Finding F09:** Conflated logical QCOW2 file deletion with physical secure erasure.
4. **Finding F11:** Relied on raw JSON files without atomic write-ahead semantics and killed orphaned processes based on bare PIDs without checking for PID reuse.

Stage 0.6.19 provides rigorous, evidence-grounded engineering corrections across all four dimensions.

---

## 2. Memory Headroom & Fail-Closed Admission Control (Finding F05)

### 2.1 Host Headroom Reality
- Total Physical RAM: **7.34 GB** (7,516 MB).
- Windows System & Desktop Commit: **~5.80–6.50 GB** under typical developer operation.
- Measured Available RAM: **~0.84–1.50 GB**.
- Pagefile Buffer: 14.75 GB total commit limit.

> **Correction:** Allocating 2,048 MB to a guest VM would immediately exceed physical RAM, forcing Windows to page host and guest memory to disk. This causes severe hypervisor latency spikes, watchdog timeouts, and system unresponsiveness.

```mermaid
xychart-beta
    title "Host RAM vs Guest Allocation (MB)"
    x-axis ["Host Total", "Host In-Use", "Host Available", "Safe 512MB Guest", "Unsafe 2GB Guest"]
    y-axis "Memory (MB)" 0 --> 8000
    bar [7516, 6200, 1316, 768, 2300]
```

### 2.2 Reconciled Guest Memory Profiles
1. **Baseline Allocation (Default): 512 MB vRAM.**
   - QEMU Host Overhead: ~150–200 MB working set.
   - Total Host Memory Impact: ~700 MB.
   - Fits safely within the measured 0.84–1.50 GB available RAM buffer.
2. **Conditional Engineering Profile: 1,024 MB vRAM.**
   - Total Host Memory Impact: ~1,250 MB.
   - Permitted **only** when preflight memory check confirms $\ge 2,000$ MB available RAM.
3. **Heavy Profile (2,048 MB vRAM):**
   - **STRICTLY REJECTED** as a default on this host.

### 2.3 Fail-Closed Memory Admission Gate
Before starting any VM, the orchestrator queries `GlobalMemoryStatusEx`:
```python
if mem.ullAvailPhys < (guest_ram_bytes + 512 * 1024 * 1024):
    # Less than guest RAM + 512MB safety buffer
    raise MemoryAdmissionError("INSUFFICIENT_HOST_RAM_HEADROOM")
```
If available physical memory is insufficient, the task fails closed or pauses until host memory is freed.

---

## 3. Dual-Layer Process & CPU Containment (Finding F08)

A host Win32 Job Object manages the host `qemu-system-x86_64.exe` process. It **cannot** inspect or directly control Linux processes executing inside the guest virtual machine:

```mermaid
flowchart TD
    subgraph Host_Layer ["Host-Side Containment (Win32 Job Object)"]
        H_Job["Win32 Job Object"]
        H_QEMU["qemu-system-x86_64.exe (PID 14280)"]
        H_Job -->|"kill_on_close = True"| H_QEMU
        H_Job -->|"ProcessMemoryLimit: 1280 MB"| H_QEMU
        H_Job -->|"CpuRateControl: Max 50%"| H_QEMU
    end

    subgraph Guest_Layer ["Guest-Side Containment (Linux cgroups v2)"]
        G_Cgroup["systemd slice / cgroup v2 (/sys/fs/cgroup/aeo-task/)"]
        G_Mem["memory.max = 448M (Leaves 64M for kernel)"]
        G_Pids["pids.max = 128 (Fork-bomb protection)"]
        G_Cpu["cpu.max = 100000 100000 (100% of 1 vCPU)"]
        
        G_Cgroup --> G_Mem
        G_Cgroup --> G_Pids
        G_Cgroup --> G_Cpu
        
        G_Workload["Untrusted Engineering Workload (Tasks, Compilers, Pytest)"]
        G_Cgroup --> G_Workload
    end

    H_QEMU -->|"Hardware Virtualization (WHPX)"| Guest_Layer
```

1. **Host-Side Enforcement (Win32 Job Object):**
   - Peak Working Set: Bounded to 1,280 MB.
   - Process Kill on Close: Guaranteed termination if orchestrator dies.
2. **Guest-Side Enforcement (Linux cgroups v2):**
   - Memory Limit (`memory.max`): 448 MB (prevents guest OOM killer from killing the broker daemon).
   - Process Limit (`pids.max`): 128 processes (prevents fork-bombs inside the VM from hanging the guest kernel).
   - CPU Quota (`cpu.max`): 100% of 1 vCPU.

---

## 4. Host Storage Quotas & Sparse File Behavior

> **Correction:** A 20 GB QCOW2 virtual capacity is an internal guest limit, **not** a host disk quota.

Because QCOW2 is a sparse format, it expands dynamically as the guest writes data:
1. **Dynamic Expansion Risk:** If an untrusted workload creates large files (e.g. `dd if=/dev/urandom of=bomb.dat bs=1G count=15`), the host QCOW2 overlay expands by 15 GB on `C:\`.
2. **Host Disk Quota Enforcement:**
   - Host orchestrator monitors `os.path.getsize(overlay_path)` every 2 seconds.
   - Hard Quota: **5,120 MB (5 GB)**.
   - If the overlay file exceeds 5 GB on host NTFS, the orchestrator triggers an immediate forced termination of QEMU via Job Object and transitions the task to `RESOURCE_LIMIT_EXCEEDED`.
3. **Host Free-Space Buffer:** The orchestrator requires $\ge 20.0$ GB free space on `C:\` before launching any VM.

---

## 5. Overlay Disposal vs. Physical Secure Erasure (Finding F09)

To ensure scientific accuracy in documentation:
- **Logical Disposal:** Deleting the QCOW2 file via `os.remove()` marks NTFS clusters as free in the Volume Bitmap ($MFT).
- **Physical Media Reality on SSDs:** Modern solid-state drives utilize flash translation layers (FTL) and wear-leveling. Overwriting a file with zeros does **not** guarantee that physical NAND flash cells are overwritten.
- **True Physical Sanitization:** Requires ATA Secure Erase or NVMe Format.
- **Recommended Architecture:** **Ephemeral Cryptographic Erasure (Future Design Option)**:
  - Generate a random 256-bit AES-XTS key per task in host memory.
  - Mount the QCOW2 overlay with QEMU LUKS encryption (`--object secret,id=sec0,data=... -drive ...,encrypt.format=luks`).
  - Upon task exit, securely zero the encryption key in host memory (`RtlSecureZeroMemory`).
  - Without the ephemeral key, all residual physical flash clusters become mathematically unrecoverable ciphertext.

---

## 6. Durable Write-Ahead Journal & PID Reuse Protection (Finding F11)

### 6.1 Atomic Write-Ahead Journaling
A simple JSON `write()` call is vulnerable to partial writes if the host crashes mid-write:
```python
def atomic_journal_write(journal_path: Path, data: dict) -> None:
    tmp_path = journal_path.with_suffix(f".tmp.{os.getpid()}.{time.time_ns()}")
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.flush()
        os.fsync(f.fileno())  # Guarantees write reaches physical disk
    os.replace(tmp_path, journal_path)  # Win32 atomic file rename
```

### 6.2 PID Reuse & Process Verification Protocol
> **Critical Rule:** Never terminate a process based solely on a stored PID. Windows reuses process IDs rapidly. Terminating an arbitrary PID could kill an unrelated user application.

On orchestrator startup or crash recovery, before terminating a PID:
1. **Query Process Creation Time:** Call Win32 `GetProcessTimes()` and verify that the creation timestamp matches the journal's recorded launch timestamp within $\pm 1$ second.
2. **Query Process Executable Identity:** Call `QueryFullProcessImageNameW()` and verify that the executable path matches `*\qemu-system-x86_64.exe`.
3. **Verify Job Object Association:** Verify that the process is a member of the task's Win32 Job Object via `IsProcessInJob()`.
4. Only when all three checks pass is `TerminateProcess()` executed.
