# AEO Stage 0.6.18 — Resource Budget, Performance & Capacity Model

**Date:** November 10, 2026  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.18 — Disposable VM Execution Harness Specification  
**Classification:** Engineering Feasibility & Host Capacity Modeling  
**Target Host:** Windows 11 Home Single Language (OS Build 26200, AMD64, NTFS)  

---

## 1. Measured Host Hardware Baseline

The following resource boundaries were measured directly on the host using Python 3.11.5 standard library and Win32 APIs:

| Resource Dimension | Measured Value | Operational Boundary & Constraints |
| :--- | :--- | :--- |
| **Physical Processor** | AMD Ryzen 5 (Zen 3, 6 physical cores, 12 threads) | Ample compute capacity for 1 to 4 vCPUs per VM instance. |
| **Physical Memory (RAM)** | 7.34 GB total (~8,192 MB physical) | Constrained; desktop processes consume ~6.5 GB during normal operation. |
| **Available RAM** | ~0.84 GB to 1.50 GB (under standard desktop workload) | **CRITICAL CONSTRAINT:** Any guest requiring $> 2$ GB RAM will induce aggressive host paging into swap. |
| **Virtual Memory (Swap)** | 14.75 GB total (Windows managed pagefile) | Provides crash prevention buffer, but pagefile thrashing severely degrades hypervisor performance. |
| **Host Disk Space (`C:\`)** | 475.78 GB total / 31.08 GB free (NTFS) | **STORAGE CONSTRAINT:** Base images and overlays must remain comfortably under 10 GB to maintain a 20 GB host buffer. |

---

## 2. Evaluation of Three Guest Execution Profiles

```mermaid
xychart-beta
    title "Guest Profile Resource Comparison (Memory in MB)"
    x-axis ["Lightweight Linux", "Engineering Linux", "Windows Engineering"]
    y-axis "RAM Allocated (MB)" 0 --> 5000
    bar [512, 2048, 4096]
```

### 2.1 Profile Comparison Matrix

| Architectural Metric | Profile 1: Lightweight Linux (Alpine / Debian Minimal) | Profile 2: Engineering Linux (Debian / Ubuntu Dev) | Profile 3: Windows Engineering (WinPE / Windows 11 Dev) |
| :--- | :--- | :--- | :--- |
| **Target Workload** | Fast Python test suites, pure script verification, linting, formatting. | Full Python 3.11, Node.js, Rust/Cargo, GCC/Clang builds, Docker CLI. | Native Win32 MSBuild, C#/.NET, PowerShell, Windows desktop tests. |
| **Minimum Viable RAM** | 256 MB | 1,024 MB | 2,048 MB |
| **Recommended RAM** | **512 MB** | **2,048 MB** | **4,096 MB** |
| **Virtual CPUs (vCPUs)** | 1 vCPU | 2 vCPUs | 4 vCPUs |
| **Base Disk Size** | ~800 MB - 1.2 GB | ~2.5 GB - 4.5 GB | 18.0 GB - 22.0 GB |
| **Overlay Growth per Task** | 50 MB - 250 MB | 200 MB - 1,000 MB | 500 MB - 3,000 MB |
| **Estimated Boot Latency** | 1.2s - 2.5s | 3.5s - 6.0s | 15.0s - 30.0s |
| **Estimated Shutdown Latency** | 0.8s - 1.5s | 1.5s - 3.0s | 5.0s - 12.0s |
| **Input/Output Archive Transfer** | 0.5s - 1.2s | 1.0s - 2.5s | 2.0s - 5.0s |
| **Total Task Startup Overhead** | **~2.5s** | **~6.5s** | **~22.0s** |
| **Host RAM Utilization (7.34 GB)** | **6.8%** of host RAM | **27.2%** of host RAM | **54.4%** of host RAM (**High risk of swap thrashing**) |
| **Host Free Disk Buffer (31 GB)** | Leaves **29.8 GB** free (Safe) | Leaves **26.0 GB** free (Safe) | Leaves **9.0 GB** free (**Critical disk exhaustion risk**) |
| **Maximum Safe Concurrency** | $N = 2$ | **$N = 1$ (Strictly Serialized)** | **$N = 1$ (Requires closing background apps)** |

---

## 3. Host Capacity & Concurrency Model

### 3.1 Strict Serialization Mandate ($N = 1$)
Given that host physical RAM is 7.34 GB and currently available RAM fluctuates between 0.84 GB and 1.5 GB:
1. **Parallel Execution is Prohibited:** Attempting to run $N \ge 2$ VMs simultaneously under Profile 2 or Profile 3 would exceed physical memory, forcing the Windows Memory Manager to page active host and guest memory pages to the disk swapfile. This causes severe latency spikes and potential watchdog timeouts.
2. **Mandatory Concurrency Rule:**
   ```
   AEO VM EXECUTION CONCURRENCY ON THIS HOST MUST BE STRICTLY N = 1 (SERIALIZED).
   ```

### 3.2 Expected Task Throughput
Under strictly serialized ($N = 1$) execution:
- **Lightweight Linux Tasks (e.g. 30s pytest run):**
  - Overhead: 2.5s (boot + transfer) + 30s execution + 2.0s (output + teardown) = **34.5s per task** (~104 tasks/hour).
- **Engineering Linux Tasks (e.g. 120s multi-tool build):**
  - Overhead: 6.5s + 120s + 4.0s = **130.5s per task** (~27 tasks/hour).
- **Windows Engineering Tasks (e.g. 180s MSBuild task):**
  - Overhead: 22.0s + 180s + 15.0s = **217.0s per task** (~16 tasks/hour).

---

## 4. Empirical Benchmarking Plan for Implementation Stage

When physical hypervisor implementation is authorized in a future stage:
1. **Benchmark 1 (Boot & Ready Latency):** Measure wall-clock duration from `qemu-system-x86_64.exe` invocation to reception of `READY_FOR_INPUT` frame over virtio-serial.
2. **Benchmark 2 (Disk I/O Throughput):** Measure sustained sequential and random write throughput on the QCOW2 overlay using `fio` inside the guest.
3. **Benchmark 3 (Memory Pressure & Paging):** Monitor host `Available MBytes` and `Pages/sec` via Windows Performance Counters (`perfmon`) during peak compilation workloads.
4. **Benchmark 4 (Teardown & Unlink Latency):** Measure duration from `REQUEST_SHUTDOWN` to complete overlay unlinking and Job Object drainage.
