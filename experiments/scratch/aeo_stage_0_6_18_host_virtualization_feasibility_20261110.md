# AEO Stage 0.6.18 — Host Virtualization Feasibility & Capability Matrix Report

**Date:** November 10, 2026  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.18 — Disposable VM Execution Harness Specification  
**Classification:** P0 Execution Trust Boundary — Host Feasibility Assessment  
**Target Host:** Windows 11 Home Single Language, 64-bit AMD64  
**Operating Posture:** Option A Active; Option B Unprovisioned  
**Production Status:** NO-GO for unattended untrusted execution  

---

## 1. Executive Summary

This report provides the empirical, read-only feasibility evaluation of the host operating environment for supporting **Option C: Disposable VM Execution Harness** (QEMU + Windows Hypervisor Platform WHPX + immutable base image + task-specific QCOW2 overlay).

The assessment was conducted entirely under standard user privileges (`tamil`), without administrator elevation, without installing virtualization software, without altering Windows optional features, and without modifying active Option A configuration.

### Key Feasibility Findings:
1. **Hardware Virtualization Active:** The host processor is an AMD Ryzen 5 (AMD64 Family 25 Model 80 Stepping 0, Zen 3 architecture) with 6 physical cores and 12 logical threads. Hardware virtualization extensions (AMD-V) and Second Level Address Translation (SLAT / Rapid Virtualization Indexing) are enabled in UEFI/BIOS and active in the running kernel.
2. **Windows Hypervisor Platform (WHPX) Present:** Windows Hypervisor Platform kernel interface is present and active, evidenced by WSL 2 (`Ubuntu`) running in user space.
3. **Windows Edition Constraint (Home Single Language):** Windows 11 Home Single Language (OS Build 26200) does **not** include Hyper-V Management Tools, the Hyper-V Virtual Machine Management Service (`vmms`), or Windows Sandbox (`WindowsSandbox.exe`).
4. **QEMU-WHPX Feasibility:** A standalone portable user-mode QEMU binary (`qemu-system-x86_64.exe`) utilizing the `-accel whpx` flag is feasible to execute under standard user privileges, but is currently **unvalidated** because QEMU is not installed on the host.
5. **Memory and Storage Boundaries:** Physical RAM is 7.34 GB total with ~0.84 GB to 1.5 GB available in standard desktop workloads; free disk space on drive `C:\` is 31.08 GB. These tight resource boundaries strictly limit concurrent VM execution to $N = 1$ and strongly favor lightweight Linux guests over full Windows virtual machines.

---

## 2. Host System Baseline & Empirical Inspection

Empirical measurements gathered via Python 3.11.5 standard library and Win32 system APIs:

| Parameter | Measured Value | Security & Feasibility Implications |
| :--- | :--- | :--- |
| **Operating System** | Windows 11 Home Single Language | Consumer edition; lacks Hyper-V role and Windows Sandbox. |
| **OS Version / Build** | Version 10.0.26200 (24H2 Canary/Dev) | Reconciles build discrepancy from earlier 26100 approximations. |
| **Architecture** | AMD64 / x86_64 | Full 64-bit hardware virtualization support. |
| **CPU Model** | AMD Ryzen (Family 25 Model 80, Stepping 0) | Zen 3 microarchitecture with AMD-V and nested paging. |
| **Cores / Threads** | 6 Physical Cores / 12 Logical Processors | Sufficient compute capacity to allocate 1-2 vCPUs per VM. |
| **Physical RAM** | 7.34 GB Total (~8,192 MB physical) | Constrained host memory; limits VM guest RAM allocation. |
| **Available RAM** | ~0.84 GB (under active desktop workload) | Requires lean guest profiles ($\le 1$ GB RAM) to avoid paging. |
| **Virtual Memory (Swap)** | 14.75 GB Total (Windows managed pagefile) | Host swap buffer; heavy VM paging degrades responsiveness. |
| **System Drive Storage** | `C:\` NTFS (475.78 GB Total / 31.08 GB Free) | 31 GB free space accommodates 1-5 GB Linux base images; 20 GB Windows guest would exhaust safe storage buffer. |
| **Execution Token** | Unprivileged Standard User (`is_admin: false`) | Zero elevation invariant strictly preserved. |
| **Local SAM Workers** | `aeo-worker*` accounts strictly ABSENT | Error 2221 confirmed; zero worker accounts provisioned. |
| **Secondary Logon** | `seclogon` service: State 1 STOPPED, Manual | Option B unprovisioned invariant preserved. |

---

## 3. Host Virtualization Capability Matrix

The table below classifies the host virtualization technologies evaluated for AEO against standardized capability states:
- **Confirmed on host**: Tool is present and operational.
- **Available but not enabled**: Feature/tool exists on host but requires activation or service startup.
- **Requires administrator authorization**: Requires elevated UAC prompt or admin privileges to install or enable.
- **Theoretically supported but not verified**: Architecture supports the technology without elevation, but executable is absent.
- **Unsupported or unavailable**: OS edition or hardware prohibits the technology.

| Technology | Host Capability State | Technical Details & Boundary Analysis | Suitability for AEO Disposable Harness |
| :--- | :--- | :--- | :--- |
| **QEMU + WHPX** (`-accel whpx`) | **Theoretically supported but not verified** | Windows Hypervisor Platform allows user-mode hypervisors to run VMs with Ring -1 acceleration without admin privileges. Portable QEMU binary does not require OS-level installation or drivers. Binary is currently absent. | **PREFERRED CANDIDATE**: Provides hardware isolation, QCOW2 disposable overlays, virtio-serial narrow IPC, and zero host filesystem sharing. |
| **Windows Sandbox** (`WindowsSandbox.exe`) | **Unsupported or unavailable** | Windows Sandbox uses Hyper-V containerized isolation, but Microsoft restricts it to Windows Pro, Enterprise, and Education editions. Absent on Windows 11 Home Single Language. | **UNAVAILABLE**: Cannot be used without an unauthorized OS edition upgrade. |
| **Hyper-V Manager / VMMS** | **Unsupported or unavailable** | The complete Hyper-V hypervisor management service (`vmms.exe`) and Hyper-V PowerShell module require Windows Pro/Enterprise. | **UNAVAILABLE**: Absent on Home edition. |
| **WSL 2** (`wsl.exe`) | **Confirmed on host** | WSL 2 is installed with Ubuntu distribution. Utilizes lightweight Hyper-V utility VM under the hood. | **UNSUITABLE AS PER-TASK VM**: WSL2 is an interactive multi-user container sharing a single persistent virtual disk (`ext4.vhdx`), host mounts (`/mnt/c`), and network stack. Lacks per-task ephemeral QCOW2 disk overlay discarding. |
| **Docker Desktop** (`docker.exe`) | **Available but not enabled** | Docker client v29.4.0 is installed, but the Docker daemon is currently stopped. Requires WSL2 backend. | **POOR TRUST BOUNDARY**: Linux containers share the Linux kernel, provide weak privilege separation against kernel exploits, and do not provide an immutable hardware VM boundary. |
| **VirtualBox** (`vboxmanage.exe`) | **Unsupported or unavailable** | VirtualBox is not installed. Installing VirtualBox requires administrator elevation to install kernel drivers (`VBoxDrv.sys`), conflicting with zero-elevation invariant. | **REJECTED**: Requires kernel driver installation. |

---

## 4. QEMU-WHPX Feasibility & Host Compatibility Analysis

### 4.1 WHPX User-Mode Architecture
The Windows Hypervisor Platform (WHPX) API (`WinHvPlatform.dll`, `WinHvEmulation.dll`) provides an open API enabling third-party virtualization software (like QEMU) to utilize the native Windows kernel hypervisor. 

Key advantages for AEO:
1. **Unprivileged Execution:** A standard user process can open the WHPX partition handle and execute guest code within isolated virtual hardware address spaces.
2. **No Kernel Drivers Required:** Unlike VirtualBox or VMware Workstation, QEMU with WHPX relies exclusively on the built-in Windows hypervisor driver (`hvix64.sys` / `hvax64.sys`), eliminating the need to install third-party kernel-mode drivers.
3. **Process Tree Containment:** The `qemu-system-x86_64.exe` process runs as a standard Win32 process on the host. It can be encapsulated within a Win32 Job Object configured with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE (0x2000)`, ensuring guaranteed cleanup if the orchestrator terminates.

### 4.2 Portable Binary Deployment
QEMU for Windows can be deployed as a portable, self-contained directory containing `qemu-system-x86_64.exe`, `qemu-img.exe`, and associated DLLs (such as `libglib-2.0-0.dll`, `libpixman-1-0.dll`). It does not require Windows registry registration, service installation, or administrator elevation.

---

## 5. Host Feasibility Verdict

| Evaluation Criteria | Verdict | Justification |
| :--- | :--- | :--- |
| **Hardware Virtualization Support** | **QUALIFIED** | AMD-V and SLAT verified active via running hypervisor. |
| **Host OS Edition Compatibility** | **QUALIFIED FOR WHPX** | Windows 11 Home supports user-mode WHPX via Windows Hypervisor Platform. Pro-only Hyper-V management tools are not required. |
| **Privilege Model Compliance** | **QUALIFIED** | Portable QEMU execution requires zero administrator elevation. |
| **Memory Capacity Feasibility** | **FEASIBLE WITH CONSTRAINTS** | 7.34 GB total RAM requires lightweight guest profiles ($\le 1$ GB RAM) and serialized ($N = 1$) execution. |
| **Storage Capacity Feasibility** | **FEASIBLE WITH CONSTRAINTS** | 31.08 GB free disk space supports compact Linux guest base images (1-2 GB); full Windows guest images (20 GB) are discouraged. |
| **Current Implementation Posture** | **FEASIBLE_BUT_UNVALIDATED** | Architecture is mathematically and operationally feasible, but unvalidated on this host until a portable QEMU binary is provisioned and benchmarked. |

**Final Recommendation:** Proceed with Candidate Option C specification targeting a lightweight Linux guest on QEMU-WHPX.
