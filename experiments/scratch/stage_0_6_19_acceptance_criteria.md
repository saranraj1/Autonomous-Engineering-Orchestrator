# AEO Stage 0.6.19 — Security Acceptance Criteria & Evidence Classification

**Date:** November 11, 2026  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.19 — Execution Boundary Corrections & Prototype Readiness Gate  
**Priority:** P0 Security Acceptance Gate  

---

## 1. Evidence Tier Taxonomy

To prevent overclaiming and distinguish model validation from real-world operating system enforcement, all security acceptance criteria are classified into three rigorous evidence tiers:

- **Tier E1 — Specification Evidence:** Validates mathematical models, state machines, protocol schemas, and architectural consistency. Does not prove runtime operating system enforcement.
- **Tier E2 — Component Evidence:** Validates actual programmatic component implementations (parsers, archive sanitizers, cryptographic generators, token validators, atomic recovery routines) against adversarial inputs in unit/integration test harnesses.
- **Tier E3 — Real Boundary Evidence:** Validates physical operating system and kernel security boundaries (live Windows tokens, physical NTFS ACLs, live WHPX hypervisor execution, live guest OS execution, physical network isolation, real hypervisor breakout resilience).

---

## 2. Revised Security Acceptance Criteria Matrix

| Criterion ID | Security Property & Invariant | Test Method | Required Environment | Evidence Tier | Pass / Fail Condition | Current Status |
| :---: | :--- | :--- | :--- | :---: | :--- | :---: |
| **AC-01** | **Host Profile Isolation:** QEMU process cannot read/write user profile or credentials. | Real process execution under restricted token inspecting `C:\Users\tamil`. | Live Windows 11 Home Host with WHPX. | **E3** | Token blocks `C:\Users\tamil` while `WHvCreatePartition` succeeds. | **FAIL (BLOCKED: WHPX returns 0xC0351000 under restricted token)** |
| **AC-02** | **Zero Host Code Execution:** Host orchestrator never executes returned project code. | Two-VM architecture; host performs static analysis only. | Host Orchestrator + Test Suite. | **E1 / E2** | Code executes exclusively inside isolated Validation VM2. | **QUALIFIED (Design & Tests Pass)** |
| **AC-03** | **Host-Authoritative Broker:** Guest cannot forge state transitions or replay frames. | Adversarial frame injection, replayed nonces, out-of-order sequence injection. | Python Broker Component Harness. | **E2** | Replays and out-of-order frames rejected; state machine stays intact. | **QUALIFIED (Verified in test suite)** |
| **AC-04** | **Archive Traversal & Collision Defense:** Output unpacker rejects traversal, hard links, ADS, trailing dots, and collisions. | Synthetic malformed tar/zip archives with hard links, PAX, ADS, case collisions, trailing dots. | Quarantine Sanitizer Component Harness. | **E2** | 100% of malicious archive members rejected before extraction. | **QUALIFIED (Verified in test suite)** |
| **AC-05** | **Fine-Grained Git Metadata Separation:** Allows `.gitignore`/`.gitattributes`, blocks `.git/` and `.gitmodules`. | Ingestion of repositories with `.gitignore` and `.git/hooks`. | Quarantine Sanitizer Component Harness. | **E2** | `.gitignore` admitted as text; `.git/` and `.gitmodules` rejected. | **QUALIFIED (Verified in test suite)** |
| **AC-06** | **Zero-Network Default:** Guest executes with zero network interfaces (loopback only). | QEMU launch parameter inspection and guest socket connection attempts. | Host Orchestrator Configuration + QEMU. | **E1 / E3** | `-net none` present; guest socket connect raises `ENETUNREACH`. | **QUALIFIED FOR SPECIFICATION (E1); PENDING VM PROTOTYPE (E3)** |
| **AC-07** | **Host Memory Admission Control:** VM startup blocked if available RAM $< 1.5$ GB. | Memory admission evaluator against synthetic and measured host RAM. | Host Runtime Component. | **E2** | VM launch refused when host available RAM is below threshold. | **QUALIFIED (Verified in test suite)** |
| **AC-08** | **Host Physical Disk Quota:** Overlay growth bounded to $\le 5$ GB physical disk usage. | Host file monitor inspecting overlay file expansion during write burst. | Host QEMU Watchdog Component. | **E2** | QEMU terminated if overlay exceeds 5,120 MB on host NTFS. | **QUALIFIED (Verified in test suite)** |
| **AC-09** | **PID Reuse & Process Identity Verification:** Crash recovery terminates only verified QEMU instances. | Crash recovery simulator with reused PID, mismatched creation time, and wrong image name. | Crash Recovery Engine Harness. | **E2** | Non-matching PIDs are skipped; matching QEMU instances terminated. | **QUALIFIED (Verified in test suite)** |
| **AC-10** | **Diff-Bound Human Approval Token:** Canonical integration requires single-use token bound to exact diff SHA-256. | Token validation against modified diff, expired TTL, and replayed nonce. | Authority Token Validator Harness. | **E2** | Modified diff fails hash check; replayed nonce rejected. | **QUALIFIED (Verified in test suite)** |
| **AC-11** | **WHPX Kernel Capability:** WHPX API accessible to unprivileged standard user. | Direct C-API calls to `WHvGetCapability` and `WHvCreatePartition`. | Windows 11 Home (Live Host). | **E3** | `WHvCreatePartition` returns `0x0` and valid handle without elevation. | **QUALIFIED ON HOST (Level 4 Verified)** |
| **AC-12** | **QEMU Process Tree Containment:** Closing orchestrator terminates all QEMU processes. | Win32 Job Object `kill_on_close` with child process tree. | Windows Process Subsystem. | **E2 / E3** | QEMU process terminated immediately upon Job handle closure. | **QUALIFIED (Verified in test suite)** |
| **AC-13** | **Immutable Base Image Integrity:** Base image SHA-256 verified and marked read-only. | Bit-flip corruption detection and write attempt to backing image. | Host Filesystem & Preflight Engine. | **E2** | Corrupted base image fails preflight; write to `attrib +R` denied. | **QUALIFIED (Verified in test suite)** |
| **AC-14** | **Live QEMU Guest WHPX Boot:** QEMU boots minimal Linux guest using `-accel whpx`. | Live execution of portable QEMU binary with Alpine/Debian image. | Windows 11 Home with QEMU Binary. | **E3** | Guest kernel boots and establishes virtio-serial connection in $< 3$s. | **UNVALIDATED (QEMU Binary not installed on host)** |

---

## 3. Qualification Summary by Evidence Tier

- **Tier E1 (Specification):** 100% of specification criteria qualified.
- **Tier E2 (Component):** 100% of component criteria verified passing in test suite (`tests/test_stage0_6_19_specification_revisions.py`).
- **Tier E3 (Real Boundary):**
  - AC-11 (WHPX C-API unprivileged partition creation): **PASS (QUALIFIED ON HOST)**.
  - AC-14 (Live QEMU guest boot): **UNVALIDATED (Binary absent)**.
  - AC-01 (Host profile isolation from QEMU process): **FAIL (ARCHITECTURAL BLOCKER)**.
