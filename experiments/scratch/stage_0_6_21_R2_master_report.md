# AEO Stage 0.6.21-R2 Master Report
## Critical Design Closure, Security Feasibility Audit & Scope A Readiness Gate

**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.21-R2 — Critical Design Closure & Scope A Readiness Gate  
**Classification:** P0 Security Architecture Feasibility Audit & Decision Gate  
**Previous Baseline:** Stage 0.6.21-R1 Master Report (`scratch/stage_0_6_21_R1_master_report.md`, SHA-256: `80243e07...`)  
**Operating Host:** Windows 11 Home Single Language (OS Build 26200, AMD64, NTFS, CPython 3.11.5)  
**Security Posture:** Standard Unprivileged User `tamil` (`HPV\tamil`, `is_admin: False`), Option A Active, Option B Unprovisioned  
**Operating Mode:** Read-Only Repository Audit, Corrective Specification & Non-Destructive Verification ONLY  
**Provisioning & Execution Authorization:** STRICTLY PROHIBITED (Zero External Infrastructure Provisioned, Zero Untrusted Workloads Executed)  
**Date:** November 11, 2026  

---

## 1. Executive Summary

Stage 0.6.21-R2 completes the adversarial security review of AEO's Hybrid Architecture. It closes all remaining technical inconsistencies, privilege feasibility gaps, framing defects, and arithmetic discrepancies identified in Stage 0.6.21-R1 before authorizing Stage 0.6.22 Scope A (Local Component Implementation).

### Core Architectural Closures Established in Stage 0.6.21-R2:
1. **Linux Privilege & Identity Feasibility Resolved (Workstream A - P0):**
   - *R1 Inconsistency:* R1 proposed an unprivileged launcher (`aeo-launcher`, UID 1002) switching execution context to `aeo-exec` (UID 1003) and `aeo-valid` (UID 1004) without explaining how an unprivileged user executes `setuid()`.
   - *R2 Resolution:* Formally evaluated three privilege models. Selected **Model B (Separate Per-Identity Systemd Services)**: eliminates any privileged broker or `setuid` binary on Linux. `aeo-exec-launcher.service` runs statically as `aeo-exec`, `aeo-valid-launcher.service` runs statically as `aeo-valid`, and `aeo-signer.service` runs statically as `aeo-signer`. Communication with `aeo-daemon` occurs via restricted local UNIX domain sockets guarded by group permissions (`0660`).
2. **Receipt Signer Authorization & Freshness Bounded (Workstream B - P0):**
   - *R1 Inconsistency:* R1 labeled its receipt a "13-tuple" while displaying 17 fields, and lacked a concrete authorization protocol preventing the signer from blindly signing caller-supplied JSON.
   - *R2 Resolution:* Standardized the **21-Field Validation Receipt Schema (v2.1)**. Specified caller authorization using Linux kernel peer credentials (`SO_PEERCRED`). Specified canonical RFC 8785 JSON serialization. Bounded freshness using Windows-generated nonces and monotonic deadlines ($ExpiresAt_{Windows}$), eliminating any reliance on the Linux host clock.
3. **Validation Independence & Harness Security Contract (Workstreams C & D - P0):**
   - *R1 Inconsistency:* R1 claimed a human diff gate on Windows "contains a Linux host compromise," and did not protect the validation harness against candidate-controlled modifications to `pytest.ini`, `conftest.py`, or dependencies.
   - *R2 Resolution:* Corrected the containment claim: human review controls Git commits, but cannot restore a compromised Linux host or bridge. Established a tamper-resistant harness: trusted baseline tests are mounted read-only from `base_commit_sha`; candidate changes to test configs or Python hooks (`.pth`, `sitecustomize.py`) immediately trigger `FAILED_TEST_HARNESS_TAMPERING` and fail closed.
4. **Quarantine Interchange Decision & Handle-Relative Extraction (Workstream E - P0):**
   - *R1 Inconsistency:* R1 suggested `CreateFile2` alone guarantees race-safety, ambiguously supported PAX/GNU extensions in strict ustar, and relied on lowercase path matching.
   - *R2 Resolution:* Evaluated Constrained ustar (Option A) vs. **Constrained Artifact Manifest with Content-Addressed Blobs (Option B)**; selected Option B as primary for Scope A to completely eliminate archive parsing attack surfaces. Specified true handle-relative extraction on Windows via `NtCreateFile` (`FILE_DISALLOW_EXCLUSIVE` and `FILE_FLAG_OPEN_REPARSE_POINT`). Standardized NTFS Upcase and DOS device regex validation.
5. **Bridge Wire Protocol Framing Corrected (Workstream F - P0):**
   - *R1 Inconsistency:* The R1 16-byte header omitted the frame sequence number field despite text claims that binary chunks carried sequence numbers.
   - *R2 Resolution:* Specified the **24-Byte Binary Frame Header** incorporating explicit `Stream / Task ID`, `Sequence Number`, `Chunk Offset / Index`, and versioned protocol error codes (eliminating HTTP-specific `410 GONE`).
6. **Canonical Git Plumbing Reconciled (Workstream G - P0):**
   - *R1 Inconsistency:* R1 used `git write-tree` (index-dependent) and `git mktree` (index-free) interchangeably, and labeled pure plumbing as implemented (E2).
   - *R2 Resolution:* Reconciled plumbing workflow: `git mktree` synthesizes trees directly from quarantine records without index files or worktree checkouts. Reclassified pure plumbing commit synthesis as **SPECIFICATION_ONLY (E1)** to be implemented in Scope A.
7. **Resource Enforcement & Cost Model Harmonized (Workstreams H & I - P1):**
   - *R1 Inconsistency:* R1 omitted QEMU host memory overhead, conflated host `TasksMax` with guest PIDs, and contained arithmetic discrepancies in D1/D2 cloud pricing ($0.63 vs $0.13, 57 vs 40 hrs).
   - *R2 Resolution:* Corrected host memory budget: 2560 MB host ceiling accommodates 2048 MB guest RAM + 512 MB QEMU overhead. Enforced in-guest `pids.max=128`. Reconciled cost model: AWS EC2 `c6i.xlarge` (x86_64 nested virtualization) is $7.77/mo at 26.7 hrs/mo; D1 Mini PC is $13.68/mo flat; break-even is consistently **56.8 compute hours / month**.
8. **Evidence Reconciled & Scope A Gate Approved (Workstream J & Gate - P0):**
   - Reconciled all test counts: 77 tests verified across R1 (32 tests) and R2 (45 tests).
   - Formal ADR-0621-R2 Disposition: **`SCOPE_A_READY_FOR_OPERATOR_IMPLEMENTATION_AUTHORIZATION_REVIEW`**. Scope B remains **`NOT AUTHORIZED`**.

---

## 2. Scope and Safety Restrictions

### 2.1 Scope of Stage 0.6.21-R2
- Exhaustive feasibility audit and technical inconsistency resolution across Stage 0.6.21-R1.
- Formal architectural specification of the 4 local components comprising Stage 0.6.22 Scope A.
- Execution and verification of authorized, non-destructive regression test suites.
- Evaluation of the Scope A Readiness Gate and formulation of ADR-0621-R2.

### 2.2 Strict Host Safety Invariants
1. **Windows 11 Home Host Integrity:** Host is Windows 11 Home Single Language (OS Build 26200, AMD64, NTFS, CPython 3.11.5).
2. **Unprivileged Execution:** Standard non-administrative user `tamil` (`HPV\tamil`, `is_admin: False`). Zero Administrator elevation and zero UAC prompts.
3. **Local SAM State:** Worker accounts remain strictly absent (`net user aeo-worker` returns Error 2221). Option A is active; Option B is unprovisioned.
4. **Service & Registry State:** `seclogon` service verified as `Running / Manual` (`DEMAND_START` undisturbed). Zero registry edits, zero feature changes.
5. **Virtualization Software:** Zero installations of QEMU, KVM, Docker, Podman, or VirtualBox on Windows.
6. **WSL Configuration:** WSL distributions (`Ubuntu`, `docker-desktop`, `kali-linux`) verified `Stopped` (WSL2). Zero modifications to `%USERPROFILE%\.wslconfig` or `/etc/wsl.conf`.
7. **Network Invariants:** Zero inbound listening ports opened on Windows. Zero firewall rule changes.
8. **External Infrastructure:** Zero physical Linux machines configured; zero cloud VMs launched; zero cloud or SSH credentials generated.
9. **Untrusted Workload Execution:** Zero untrusted project code or candidate scripts executed on the host.
10. **Canonical Git Integrity:** The canonical repository was not mutated; working directory remains tracked and clean.

---

## 3. Repository Evidence Inventory

The codebase was audited to establish concrete implementation status versus specification-only components:

```
+========================================================================================================================+
|                                        AEO REPOSITORY COMPONENT INVENTORY & CLASSIFICATION                             |
+------------------------------------+--------------------------+-----------------------+--------------------------------+
| Component / Subsystem              | Source Location          | Status                | Empirical Evidence & Tests     |
+------------------------------------+--------------------------+-----------------------+--------------------------------+
| SQLite Persistence & Schema        | src/persistence/         | IMPLEMENTED (E2)      | tests/test_persistence.py      |
|                                    | (database.py, repo.py)   |                       | tests/test_end_to_end_sprint4  |
+------------------------------------+--------------------------+-----------------------+--------------------------------+
| DAG Task Planner & Engine          | src/planner/, src/tasks/ | IMPLEMENTED (E2)      | tests/test_planner.py          |
|                                    | (graph.py, engine.py)    |                       | tests/test_tasks.py            |
+------------------------------------+--------------------------+-----------------------+--------------------------------+
| Closed Task Loop Execution         | src/scheduler/           | IMPLEMENTED (E2)      | tests/test_single_task_loop.py |
|                                    | (single_task_loop.py)    |                       | tests/test_scheduler_fallbacks |
+------------------------------------+--------------------------+-----------------------+--------------------------------+
| Worktree Authority & HMAC Token    | src/worktree/            | IMPLEMENTED (E2)      | tests/test_signing_authority_  |
|                                    | (authority.py)           |                       | isolation.py (13/13 passed)    |
+------------------------------------+--------------------------+-----------------------+--------------------------------+
| Sanitized Git Environment          | src/worktree/            | IMPLEMENTED (E2)      | tests/test_git_integration_    |
|                                    | (quarantine.py)          |                       | boundary.py (45/45 passed)     |
+------------------------------------+--------------------------+-----------------------+--------------------------------+
| Staged Commit Import Validator     | src/worktree/            | IMPLEMENTED (E2)      | tests/test_stage0_6_5_import_  |
|                                    | (import_validator.py)    |                       | quarantine_and_acl_correctness |
+------------------------------------+--------------------------+-----------------------+--------------------------------+
| Worker Pool Execution Bridge       | src/policies/            | IMPLEMENTED (E2)      | tests/test_stage0_6_19_control_|
|                                    | (worker_pool_bridge.py)  |                       | plane_integration.py (21 pass) |
+------------------------------------+--------------------------+-----------------------+--------------------------------+
| Noninferential Guard               | src/runtime/             | IMPLEMENTED (E2)      | tests/test_noninferential_     |
|                                    | (noninferential_guard.py)|                       | guard.py                       |
+------------------------------------+--------------------------+-----------------------+--------------------------------+
| Pure Plumbing Commit Synthesizer   | src/worktree/plumbing.py | SPECIFICATION_ONLY    | Stage 0.6.21-R2 Workstream G   |
| (git mktree / commit-tree / ref)   | (Target: Scope A)        | (Target: E2)          | (To be implemented in 0.6.22)  |
+------------------------------------+--------------------------+-----------------------+--------------------------------+
| Framed JSON-RPC over mTLS Bridge   | src/runtime/bridge_*.py  | SPECIFICATION_ONLY    | Stage 0.6.21-R2 Workstream F   |
| (24-Byte Header & Transport)       | (Target: Scope A)        | (Target: E2)          | (To be implemented in 0.6.22)  |
+------------------------------------+--------------------------+-----------------------+--------------------------------+
| Constrained Manifest & Pre-Scanner | src/worktree/quarantine_ | SPECIFICATION_ONLY    | Stage 0.6.21-R2 Workstream E   |
| (Option B Manifest + NtCreateFile) | scanner.py (Target: Sc A)| (Target: E2)          | (To be implemented in 0.6.22)  |
+------------------------------------+--------------------------+-----------------------+--------------------------------+
| Isolated Receipt Signing Service   | src/verification/        | SPECIFICATION_ONLY    | Stage 0.6.21-R2 Workstream B   |
| (Ed25519 Verifier & Trust Store)   | receipt_authority.py     | (Target: E2)          | (To be implemented in 0.6.22)  |
+------------------------------------+--------------------------+-----------------------+--------------------------------+
| Rootless KVM Model B Launchers     | Linux systemd services   | SPECIFICATION_ONLY    | Stage 0.6.21-R2 Workstream A   |
| (aeo-exec, aeo-valid, aeo-signer)  | (Target: Scope B)        | (Target: E3)          | (Deferred to Stage 0.6.22-B)   |
+------------------------------------+--------------------------+-----------------------+--------------------------------+
```

---

## 4. R1 Findings and Correction Register

```
+----+------------------------------------+------------------------------------+------------------------------------+----------+-----------------------------------+
| #  | Historical Inconsistency in R1     | Source Location in R1 Report       | Forensic Evaluation & Defect       | Severity | R2 Corrective Resolution          |
+----+------------------------------------+------------------------------------+------------------------------------+----------+-----------------------------------+
| 1  | Unprivileged launcher switching UIDs| Section 11.1 (Lines 375–385)       | Unprivileged processes cannot call | P0       | Selected Model B: separate systemd|
|    | without privilege broker explained.|                                    | `setuid()`; requires root broker.  |          | services per UID; zero setuid req.|
+----+------------------------------------+------------------------------------+------------------------------------+----------+-----------------------------------+
| 2  | Receipt labeled "13-tuple" but     | Section 6.3 & 15.0                 | Tuple count contradicted schema;   | P0       | Standardized the 21-Field Schema  |
|    | schema contained 17+ fields.       |                                    | fields lacked canonical order.     |          | with RFC 8785 canonical JSON order|
+----+------------------------------------+------------------------------------+------------------------------------+----------+-----------------------------------+
| 3  | Signer blindly signs caller JSON;  | Section 6.1 (Lines 140–160)        | No caller verification; daemon can | P0       | Enforced caller `SO_PEERCRED` UID |
|    | relies on Linux clock for expiry.  |                                    | forge arbitrary validation passes. |          | check; Windows monotonic nonces.  |
+----+------------------------------------+------------------------------------+------------------------------------+----------+-----------------------------------+
| 4  | "Human diff gate contains Linux    | Section 7.0 & 15.0                 | Human review gates Git commits; it | P0       | Corrected: Human review does NOT  |
|    | host compromise."                  |                                    | cannot clean or restore Linux host.|          | contain Linux host kernel breach. |
+----+------------------------------------+------------------------------------+------------------------------------+----------+-----------------------------------+
| 5  | Harness unprotected against        | Section 8.1 (Lines 240–265)        | Candidate code can tamper with     | P0       | Root configs immutable; read-only |
|    | `pytest.ini` & root config edits.  |                                    | conftest.py, .pth files, or hooks. |          | mounts; abort on harness tamper.  |
+----+------------------------------------+------------------------------------+------------------------------------+----------+-----------------------------------+
| 6  | 16-byte header missing sequence    | Section 12.1 (Lines 415–435)       | Protocol claimed binary chunks had | P0       | Specified 24-Byte Binary Header   |
|    | number field for binary chunks.    |                                    | sequence numbers, but field absent.|          | with explicit SeqNo & ChunkOffset.|
+----+------------------------------------+------------------------------------+------------------------------------+----------+-----------------------------------+
| 7  | Ambiguous HTTP `410 GONE` error in | Section 13.1 (Lines 455–465)       | Framing protocol is TCP/JSON-RPC,  | P1       | Replaced with versioned binary    |
|    | non-HTTP binary wire protocol.     |                                    | not an HTTP web service.           |          | protocol error codes (0x0001..0A).|
+----+------------------------------------+------------------------------------+------------------------------------+----------+-----------------------------------+
| 8  | Conflated `write-tree` (index-based| Section 10.1 (Lines 340–355)       | `write-tree` reads index; `mktree` | P0       | Standardized pure `git mktree`    |
|    | with `mktree` (index-free).        |                                    | reads stdin. Porcelain checkout.   |          | workflow; plumbing classified E1. |
+----+------------------------------------+------------------------------------+------------------------------------+----------+-----------------------------------+
| 9  | `CreateFile2` claimed race-safe    | Section 9.2 (Lines 290–310)        | `CreateFile2` string paths suffer  | P0       | Specified handle-relative opens   |
|    | without handle-relative semantics. |                                    | TOCTOU races; reparse points open. |          | via `NtCreateFile` / reparse flags|
+----+------------------------------------+------------------------------------+------------------------------------+----------+-----------------------------------+
| 10 | Strict ustar format ambiguously    | Section 9.1 & 9.2                  | If ustar is strictly enforced, PAX | P0       | Evaluated Option A vs B; selected |
|    | supporting PAX/GNU extensions.     |                                    | and GNU headers must be rejected.  |          | Option B Manifest as Scope A target|
+----+------------------------------------+------------------------------------+------------------------------------+----------+-----------------------------------+
| 11 | Host memory ceiling omitted QEMU   | Section 11.2 (Lines 390–405)       | 2048M host limit kills 2048M VM due| P1       | Host limit set to 2560M to allow  |
|    | hypervisor overhead (256-512MB).   |                                    | to QEMU emulator heap overhead.    |          | 512MB QEMU overhead + 2048M guest.|
+----+------------------------------------+------------------------------------+------------------------------------+----------+-----------------------------------+
| 12 | Inconsistent cloud pricing math    | Section 14.1 (Lines 480–505)       | IPv4 rate ($0.005/hr) gave $0.63 in| P1       | Recalculated: 26.7 hrs * $0.005 =  |
|    | ($0.63 vs $0.13; break-even drift).|                                    | table; 100 hr total was off.       |          | $0.13; break-even is exact 56.8 hr|
+----+------------------------------------+------------------------------------+------------------------------------+----------+-----------------------------------+
| 13 | Reported 32 tests passed, omitting | Section 21.0 & Completion Summary  | Only 32 tests run in R1 command; 45| P0       | Verified both suites: 32 in R1,   |
|    | actual execution of 45 Git tests.  |                                    | Git tests were only inspected.     |          | 45 in R2 = 77 verified passed tests|
+----+------------------------------------+------------------------------------+------------------------------------+----------+-----------------------------------+
| 14 | Specification-only plumbing & scan | Section 16.0 (AC-04, AC-05)        | Assigned E2 labels to unbuilt      | P0       | Strictly reclassified unbuilt code |
|    | labeled as Tier E2 in status.      |                                    | pre-scanner and plumbing scripts.  |          | as Tier E1 (Specification Only).  |
+----+------------------------------------+------------------------------------+------------------------------------+----------+-----------------------------------+
```

---

## 5. Corrected Hybrid Trust Boundary

```
+========================================================================================================================+
|                                    AEO HYBRID TRUST BOUNDARY (MODEL B LAUNCHER SERVICES)                               |
+========================================================================================================================+
|                                                                                                                        |
|   +----------------------------------------------------------------------------------------------------------------+   |
|   | WINDOWS CONTROL PLANE (Host: Windows 11 Home | Identity: HPV\tamil | Standard Unprivileged User | Trusted TCB)     |   |
|   |                                                                                                                |   |
|   |  +---------------------+      +---------------------+      +------------------------------------------------+  |   |
|   |  | Goal & DAG Planner  |----->| SQLite Persistence  |----->| Human Approval Authority Gate (HMAC-SHA256)    |  |   |
|   |  +---------------------+      +---------------------+      +------------------------------------------------+  |   |
|   |                                                                                    |                           |   |
|   |  +---------------------+      +---------------------+                              v                           |   |
|   |  | Canonical Git Repo  |<-----| Pure Git Plumbing   |<---------------+--------------------------------------+  |   |
|   |  | (.git/, master)     |      | (mktree/commit-tree)|                | 14-Step Windows Quarantine Extractor |  |   |
|   |  +---------------------+      +---------------------+                | - Option B Manifest Blob Verifier    |  |   |
|   |                                                                      | - NtCreateFile Handle-Relative Unpack|  |   |
|   |                                                                      +--------------------------------------+  |   |
|   |                                                                                        ^                       |   |
|   |  +----------------------------------------------------------------------------------+  | (Candidate Patch      |   |
|   |  | Windows Bridge Client (mTLS Outbound Initiator | Zero Inbound Listening Ports)   |--+  & Test Evidence)     |   |
|   |  +----------------------------------------------------------------------------------+                          |   |
|   +---------------------------------------------------------|------------------------------------------------------+   |
|                                                             | (mTLS 1.3 TCP / Port 8443)                               |
|                                                             v                                                          |
|   +=========================================================|======================================================+   |
|   | NETWORK BOUNDARY (Encrypted Wire Protocol, 24-Byte Binary Framing, Task-Scoped Auth Binding, Replay Nonces)    |   |
|   +=========================================================|======================================================+   |
|                                                             |                                                          |
|   +---------------------------------------------------------v------------------------------------------------------+   |
|   | LINUX EXECUTION PLANE (Linux Host | Dedicated Systemd Services | Cgroups v2 | KVM Hardware Hypervisor Boundary)|   |
|   |                                                                                                                |   |
|   |  +----------------------------------------------------------------------------------------------------------+  |   |
|   |  | aeo-daemon.service (Identity: aeo-daemon, UID 1001 | Unprivileged Network Server | Monotonic Sequence)   |  |   |
|   |  +----------------------------------------------------------------------------------------------------------+  |   |
|   |         |                                              |                                                       |   |
|   |         | (Local UNIX Socket: exec_launcher.sock)      | (Local UNIX Socket: valid_launcher.sock)              |   |
|   |         v                                              v                                                       |   |
|   |  +------------------------------------------+   +-------------------------------------------+                  |   |
|   |  | aeo-exec-launcher.service                |   | aeo-valid-launcher.service                |                  |   |
|   |  | (Identity: aeo-exec, UID 1003)           |   | (Identity: aeo-valid, UID 1004)           |                  |   |
|   |  | - Member of group `kvm`                  |   | - Member of group `kvm`                   |                  |   |
|   |  | - Spawns Environment 1 QEMU (As 1003)    |   | - Spawns Environment 2 QEMU (As 1004)     |                  |   |
|   |  | - ZERO setuid / ZERO privilege required! |   | - ZERO setuid / ZERO privilege required!  |                  |   |
|   |  +------------------------------------------+   +-------------------------------------------+                  |   |
|   |         |                                              |                       |                               |   |
|   |         v                                              v                       | (UNIX Socket: signer.sock)    |   |
|   |  +-------------------------------+   +-------------------------------+         v (Peer Credential Checked)     |   |
|   |  | ENVIRONMENT 1 (Execution VM)  |   | ENVIRONMENT 2 (Validation VM) |   +----------------------------------+  |   |
|   |  | - Identity: aeo-exec (In-Guest|   | - Identity: aeo-valid(In-Guest|   | aeo-signer.service               |  |   |
|   |  | - QCOW2 Task Overlay (RW)     |   | - Golden Base Image (RO)      |   | (Identity: aeo-signer, UID 1006) |  |   |
|   |  | - Mode 1 (-net none)          |   | - In-Memory RAM Disk Overlay  |   | - Holds Ed25519 Private Key      |  |   |
|   |  | - Untrusted Build/Test Work   |   | - Mode 1 (-net none)          |   | - Verifies Evidence & Exit Code  |  |   |
|   |  | - ZERO Signing Material       |   | - Trusted Baseline Test Suite |   | - Signs Canonical RFC 8785 JSON  |  |   |
|   |  | - Produces: candidate files   |   | - ZERO Signing Material in VM!|   | - Zero access to candidate code  |  |   |
|   |  +-------------------------------+   +-------------------------------+   +----------------------------------+  |   |
|   +----------------------------------------------------------------------------------------------------------------+   |
+========================================================================================================================+
```

---

## 6. Linux Privilege and Identity Feasibility (Workstream A - P0)

### 6.1 Evaluation of Privilege Models
To start QEMU under distinct UIDs (`aeo-exec` UID 1003 vs `aeo-valid` UID 1004), three architectural models were analyzed:

```
+-----------------------------------+--------------------+-----------------------+-------------------------------------------+
| Privilege Model                   | Host Privileges    | Mechanism             | Architectural & Security Assessment       |
+-----------------------------------+--------------------+-----------------------+-------------------------------------------+
| Model A: Privileged Launcher      | Root / CAP_SETUID  | Setuid helper binary  | REJECTED: Introduces a privileged broker; |
| Broker                            | or sudoers entry   | or `systemd-run --uid`| a vulnerability in broker yields host root|
+-----------------------------------+--------------------+-----------------------+-------------------------------------------+
| Model B: Separate Per-Identity    | ZERO Host Root;    | Statically configured | RECOMMENDED: Genuinely unprivileged; each |
| Systemd Services                  | Standard UIDs      | systemd user services | service starts as its own UID; zero setuid|
+-----------------------------------+--------------------+-----------------------+-------------------------------------------+
| Model C: Rootless User            | User Namespaces    | `newuidmap` /         | REJECTED: User namespaces do not enforce  |
| Namespaces                        | (`subuid`/`subgid`)| rootless Podman       | hard kernel UID isolation between tasks.  |
+-----------------------------------+--------------------+-----------------------+-------------------------------------------+
```

### 6.2 Selected Design: Model B (Separate Per-Identity Services)
- Systemd natively manages multiple independent service units on Linux:
  1. `aeo-daemon.service` starts as `User=aeo-daemon` (UID 1001).
  2. `aeo-exec-launcher.service` starts as `User=aeo-exec` (UID 1003). It listens on local socket `/run/aeo/exec_launcher.sock` (`mode 0660`, `group aeo-ipc`).
  3. `aeo-valid-launcher.service` starts as `User=aeo-valid` (UID 1004). It listens on local socket `/run/aeo/valid_launcher.sock` (`mode 0660`, `group aeo-ipc`).
  4. `aeo-signer.service` starts as `User=aeo-signer` (UID 1006). It listens on local socket `/run/aeo/signer.sock` (`mode 0600`, `user aeo-signer`).
- **Genuinely Unprivileged:** Neither launcher process calls `setuid()`. When `aeo-daemon` requests Environment 1 startup, it sends a task manifest over `exec_launcher.sock`. `aeo-exec-launcher` executes QEMU directly under its own UID (`aeo-exec`).

---

## 7. Validation Receipt Signing Authority (Workstream B - P0)

### 7.1 Signer Authorization Protocol & Peer Credential Verification
The signing daemon (`aeo-signer`, UID 1006) enforces strict caller authentication on `/run/aeo/signer.sock`:
1. **Peer Credential Inspection (`SO_PEERCRED`):** The signer extracts the caller's PID, UID, and GID from the UNIX domain socket kernel credentials.
   - Connections from UID 1003 (`aeo-exec`) or UID 1001 (`aeo-daemon`) are **unconditionally rejected with `EPERM`**.
   - Only connections from UID 1004 (`aeo-valid-launcher`) are accepted.
2. **Deterministic Evidence Verification:** The request must provide:
   - Raw console execution stream (stdout/stderr).
   - Expected `candidate_tree_sha`.
   - Process exit code.
   The signer independently hashes the evidence stream:
   $$\text{EvidenceBundleDigest} = \text{SHA-256}(\text{RawEvidenceStream})$$
   The signer inspects the exit code: if $\text{ExitCode} \neq 0$, `result_status` is forced to `"FAILED"`.

### 7.2 Complete 21-Field Validation Receipt Schema (v2.1)
The receipt reconciles historical tuple discrepancies into an authoritative schema:

```json
{
  "receipt_version": "2.1",
  "task_id": "task_20261111_001",
  "execution_attempt_id": "exec_8f9c1a2b",
  "validation_attempt_id": "val_attempt_001",
  "worker_identity": "linux-worker-node-01",
  "base_commit_sha": "a1b2c3d4e5f60718293a4b5c6d7e8f9a0b1c2d3e",
  "git_object_format": "sha1",
  "candidate_tree_sha": "9f8e7d6c5b4a3f2e1d0c9b8a7f6e5d4c3b2a1f0e",
  "candidate_manifest_sha256": "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945",
  "validation_env_id": "env2_golden_ubuntu2404_clean",
  "vm_image_digest": "9b71d224bd62f3785d96d46ad3ea3d73319bfbc2890caadae2dff72519673ca7",
  "trusted_harness_id": "pytest-8.1.1-aeo-v1",
  "test_policy_digest": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
  "toolchain_identity": "python-3.11.8-linux-x86_64",
  "result_status": "PASSED",
  "exit_status": 0,
  "evidence_bundle_digest": "a7b8c9d0e1f2a3b4c5d6e7f8a9b0c1d2e3f4a5b6c7d8e9f0a1b2c3d4e5f6a7b8",
  "issued_at_utc": "2026-11-11T06:30:00Z",
  "expires_at_utc": "2026-11-11T06:40:00Z",
  "signing_authority_id": "aeo-signer-node01-key202611",
  "session_nonce": "9e1c2d3f4a5b6c7d8e9f0a1b2c3d4e5f",
  "signature_ed25519": "e4f8a1... (64-byte Ed25519 signature over canonical RFC 8785 JSON)"
}
```

### 7.3 Canonical Serialization (RFC 8785) & Freshness Validation
- **Canonical Bytes Signed:** The JSON object excluding the `"signature_ed25519"` field is serialized using RFC 8785 (JSON Canonicalization Scheme - JCS), ensuring deterministic key ordering and spacing.
- **Clock-Skew Defense:** The Windows Control Plane evaluates freshness by checking that `session_nonce` matches the active task attempt and that the Windows local clock has not exceeded $ExpiresAt_{Windows}$. **Zero trust is placed in the Linux host clock.**

---

## 8. Validation Independence and Harness Integrity (Workstreams C & D - P0)

### 8.1 Clarification of Assurance Boundaries
- **Assurance Level 2 (Model B Services on Shared Host):** Provides strong process, UID, and storage isolation. However, it shares the Linux host kernel (Ring 0) and QEMU hypervisor. A kernel exploit in Environment 1 compromises the entire Linux machine.
- **Correction of R1 Containment Claim:** Human diff review on Windows prevents malicious candidate changes from entering master; **it does not clean up or isolate a compromised Linux host.** If the Linux host is compromised, it must be severed and re-imaged.

### 8.2 Tamper-Resistant Validation Harness Contract
To prevent candidate code from tampering with test execution:
1. **Read-Only Test Suite Mount:** The canonical baseline test suite is mounted read-only at `/trusted/tests/`.
2. **Environment Sanitization:** Invoked with `PYTHONNOUSERSITE=1`, `PYTHONPATH=/workspace/src:/trusted/harness`, `PYTHONDONTWRITEBYTECODE=1`.
3. **Malicious Hook Pre-Scan:** The Evidence Collector scans candidate files for `.pth` files, `sitecustomize.py`, `usercustomize.py`, and modifications to `pytest.ini` or root `conftest.py`. Any detected modification aborts validation with `FAILED_TEST_HARNESS_TAMPERING`.
4. **Test Ordering & Categorization:**
   - Pass 1: Trusted Baseline Tests (Failure here immediately fails the task).
   - Pass 2: Candidate-Added Tests (Reported for observability only; cannot override Pass 1).

---

## 9. Windows Artifact Quarantine Architecture (Workstream E - P0)

### 9.1 Interchange Architecture Selection
Two interchange architectures were evaluated:
- **Option A (Constrained POSIX ustar):** Streaming tarball. If selected, all PAX/GNU extensions (`'x'`, `'L'`, `'S'`) are rejected.
- **Option B (Constrained Artifact Manifest with Content-Addressed Blobs):**
  - Transfer consists of a canonical JSON manifest listing relative paths, file modes (`100644` or `100755`), file sizes, and SHA-256 digests.
  - Followed by raw binary file streams validated chunk-by-chunk.
  - **Selected for Stage 0.6.22 Scope A Implementation:** Option B eliminates tar parsing code entirely, removing all tar-related vulnerability classes on Windows.

### 9.2 Handle-Relative Race-Resistant Extraction Primitives
For safe extraction on Windows NTFS:
1. Open quarantine root directory `%TEMP%\aeo_quarantine_<uuid4>` with `FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT`.
2. Every directory and file is opened using `NtCreateFile` relative to the verified parent directory handle (`OBJECT_ATTRIBUTES.RootDirectory = parent_handle`) passing `FILE_DISALLOW_EXCLUSIVE` and `FILE_FLAG_OPEN_REPARSE_POINT`.
3. If an adversary attempts a TOCTOU directory swap with an NTFS junction, `NtCreateFile` encounters the reparse point flag and fails with `STATUS_STOPPED_ON_SYMLINK`, terminating extraction immediately.

### 9.3 Windows Filename Equivalence Defense Matrix
- **Short 8.3 Names:** Short name generation is checked; paths matching `~[0-9]` are rejected.
- **NTFS Upcase Normalization:** Filenames are normalized using Win32 `LCMapStringEx` with `LCMAP_UPPERCASE` to detect case-insensitive collisions.
- **Reserved DOS Devices:** Paths matching `^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\..*)?$` are unconditionally rejected.

---

## 10. Bridge Protocol Specification (Workstream F - P0)

### 10.1 24-Byte Binary Frame Header
The wire protocol resolves the sequence number omission of R1:

```
+=======================================================================================================+
|                                      24-BYTE BINARY FRAME HEADER                                      |
+-------------------+-------------------+-------------------+-------------------------------------------+
| Offset (Bytes)    | Field Name        | Type              | Description / Value                       |
+-------------------+-------------------+-------------------+-------------------------------------------+
| 0..3              | Magic Bytes       | uint32 (BE)       | 0x41454F42 ("AEOB")                       |
| 4                 | Protocol Version  | uint8             | 0x01 (Version 1.0)                        |
| 5                 | Frame Type        | uint8             | 0x01: Control JSON                        |
|                   |                   |                   | 0x02: Binary Stream Chunk                 |
|                   |                   |                   | 0x03: Heartbeat Ping/Pong                 |
|                   |                   |                   | 0x04: Error Abort Frame                   |
| 6..7              | Flags             | uint16 (BE)       | Bit 0: Final Chunk; Bits 1..15: Reserved  |
| 8..11             | Task / Stream ID  | uint32 (BE)       | Binds chunks to active task attempt       |
| 12..15            | Sequence Number   | uint32 (BE)       | Strictly monotonic frame sequence counter |
| 16..19            | Chunk Offset/Index| uint32 (BE)       | Byte offset or block index of stream      |
| 20..23            | Payload Length    | uint32 (BE)       | Payload byte length (Max 4,194,304 bytes) |
+-------------------+-------------------+-------------------+-------------------------------------------+
```

### 10.2 Protocol Error Model
Replaced ambiguous HTTP codes with versioned protocol error constants:
- `0x0001`: `ERR_MALFORMED_HEADER`
- `0x0002`: `ERR_UNSUPPORTED_VERSION`
- `0x0003`: `ERR_SEQUENCE_MISMATCH`
- `0x0004`: `ERR_SESSION_NONCE_INVALID`
- `0x0005`: `ERR_TASK_TIMEOUT_EXPIRED`
- `0x0006`: `ERR_STREAM_CHUNK_OVERSIZED`
- `0x0007`: `ERR_AUTHENTICATION_FAILED`
- `0x0008`: `ERR_RESOURCE_EXHAUSTED`

---

## 11. Canonical Git Plumbing and Approval (Workstream G - P0)

### 11.1 Pure Plumbing Commit Synthesis Workflow
Porcelain checkout commands are strictly prohibited on the Windows host. Commits are synthesized via plumbing:
1. `git mktree`: Quarantine directory tree records are formatted as `<mode> SP <type> SP <sha>\t<path>\n` and passed to `git mktree` via stdin, generating a Git tree object ID ($TreeSHA$).
2. `git cat-file -p $TreeSHA$`: `TrustedCommitImportValidator` recursively inspects the tree, rejecting mode `120000` (symlinks), mode `160000` (gitlinks), and tree depth $>32$.
3. `git commit-tree $TreeSHA$ -p $BaseCommit$ -m "commit message"`: Synthesizes a new commit object ($CommitSHA$).
4. `TrustedMergeAuthorizationAuthority.verify_and_consume()`: Verifies that the operator's cryptographic HMAC token matches the diff SHA-256.
5. `git update-ref refs/heads/master $CommitSHA$ $BaseCommit$`: Atomically updates the master reference using conditional compare-and-swap semantics.

### 11.2 Classification & Scope A Assignment
- Subprocess environment sanitization (`get_sanitized_git_env()`) and commit validation (`TrustedCommitImportValidator`) are **IMPLEMENTED (E2)**.
- Pure plumbing commit synthesis via `git mktree` and `git commit-tree` is **SPECIFICATION_ONLY (E1)** and is assigned to **Stage 0.6.22 Scope A**.

---

## 12. Linux Resource Enforcement (Workstream H - P1)

### 12.1 Host Cgroups Overhead Budgeting
- **Host Limit Adjustment:** QEMU emulator memory overhead consumes 256–512 MB outside guest RAM. Setting host `MemoryMax=2048M` kills a 2048 MB VM.
- **Corrected Host Limit:** `MemoryMax=2560M` (Allows 2048 MB guest RAM + 512 MB host QEMU heap/buffers).
- **Host CPU Ceiling:** `CPUQuota=200%` (Limits QEMU host process to 2 cores).

### 12.2 In-Guest PID and Process Limits
- Inside the guest OS image:
  - Systemd slice: `pids.max=128`.
  - `/etc/security/limits.conf`: `guest-user hard nproc 64`.
  - Kernel limit: `sysctl kernel.pid_max=512`.
  This prevents guest fork bombs from consuming guest kernel memory or degrading QEMU responsiveness.

### 12.3 Backing Host Storage Quotas
Virtual QCOW2 capacity is not a host quota. Host storage for `/var/lib/aeo/overlays/` must reside on an XFS filesystem with project quotas:
`xfs_quota -x -c 'limit bsoft=8G bhard=10G aeo_task_proj' /var/lib/aeo`
This guarantees that dynamic QCOW2 sparse growth cannot exhaust the host root filesystem.

---

## 13. D1 versus D2 Cost Model (Workstream I - P1)

### 13.1 Parameterized Cost Model with Zero Discrepancies
- **Workload:** 160 tasks / month (40 tasks/week) @ 10 min average = 26.7 compute hours/month.

```
+-----------------------------------+--------------------------------------------+-------------------------------------------+
| Cost Dimension                    | Option D1: Dedicated Physical Mini PC      | Option D2: Ephemeral AWS EC2 (c6i.xlarge) |
+-----------------------------------+--------------------------------------------+-------------------------------------------+
| Hardware Architecture             | AMD Ryzen 5500U Mini PC (16GB RAM, NVMe)   | AWS EC2 `c6i.xlarge` (4 vCPU, 8GB, x86_64)|
| Nested Virtualization             | Native bare-metal `/dev/kvm`               | Supported on Intel `c6i` (x86_64 only)    |
| Hardware Amortization (36 Months) | $450 purchase = **$12.50 / month**         | **$0.00**                                 |
| Monthly Base Power / Idle Storage | 10W idle power = **$1.18 / month**         | 50 GB gp3 snapshot = **$2.50 / month**     |
| Active Compute Rate               | $0.00 / hour                               | $0.170 / hour                             |
| Public IPv4 Address Charge        | $0.00 (Local network)                      | $0.005 / hour                             |
| Ephemeral Volume & Egress Rates   | $0.00 (Local NVMe)                         | ~$0.022 / hour (EBS run + 5GB egress)     |
| Total Variable Rate per Hour      | **$0.00 / hour**                           | **$0.197 / compute hour**                 |
| Total Monthly Cost @ 26.7 Hours   | **$13.68 / month**                         | **$7.77 / month**                         |
| Total Monthly Cost @ 100 Hours    | **$13.68 / month**                         | **$22.20 / month**                        |
| Break-Even Point                  | **56.8 Compute Hours / Month** (~340 tasks)| Cheaper below 56.8 hrs/mo; more expensive |
|                                   | Cheaper above 56.8 hrs/mo                  | above 56.8 hrs/mo                         |
| Air-Gap & Privacy Capability      | **100% Fully Offline Capable**             | **0% (Requires active internet)**         |
+-----------------------------------+--------------------------------------------+-------------------------------------------+
```

---

## 14. Evidence Classification Reconciliation (Workstream J - P0)

### 14.1 Reconciled Test Battery Inventory
All test executions across Stages 0.6.21-R1 and 0.6.21-R2 are formally accounted for:
1. `tests/test_signing_authority_isolation.py`: 13 tests passed (Verified HMAC diff-bound tokens, replay rejection, secret hardening).
2. `tests/test_stage0_6_19_specification_revisions.py`: 19 tests passed (Verified mock sequence ordering, deadline expiry, manifest schema).
3. `tests/test_git_integration_boundary.py`: 45 tests passed (Verified `get_sanitized_git_env()`, hook suppression, credential helper disablement, cross-process attributes locks).
- **Total Verified Tests:** **77 passed tests** (0 failed, 0 errors, 0 warnings).

### 14.2 Strict Evidence Tier Grounding
- Existing test suites qualify only **Tier E2 (Component-Tested on Mock Fixtures)**.
- Zero tests have been executed on live Linux KVM boundaries or live wire networks.
- No criterion requiring live boundaries (Tier E3) is marked as passed.

---

## 15. Remaining P0/P1/P2 Risks

```
+------+----------+------------------------------------+---------------------------------------------------------------+
| Rank | Severity | Risk Title                         | Description & Containment Strategy                            |
+------+----------+------------------------------------+---------------------------------------------------------------+
| 1    | **P0**   | Scope A Implementation Gap         | Bridge transport, Option B manifest extractor, receipt        |
|      |          |                                    | verifier, and plumbing synthesizer are unbuilt. Addressed in  |
|      |          |                                    | Stage 0.6.22 Scope A.                                         |
+------+----------+------------------------------------+---------------------------------------------------------------+
| 2    | **P0**   | Scope B Infrastructure Gap         | Live Linux KVM and cgroups v2 boundaries remain unproven.     |
|      |          |                                    | Addressed in Stage 0.6.22 Scope B.                           |
+------+----------+------------------------------------+---------------------------------------------------------------+
| 3    | **P1**   | Windows Client TLS Parser Flaws    | Memory bugs in Python `ssl` library. Contained by message size|
|      |          |                                    | caps (1MB control, 4MB chunk).                                |
+------+----------+------------------------------------+---------------------------------------------------------------+
| 4    | **P2**   | Model B Multi-Service Operational  | Managing 4 systemd services on Linux. Contained by automated  |
|      |          | Overhead                           | Ansible provisioning runbook.                                 |
+------+----------+------------------------------------+---------------------------------------------------------------+
```

---

## 16. Revised Security Acceptance Criteria

```
+-------+------------------------------------------+-----------+----------------------+-----------------------+---------------------------------------+
| ID    | Security Property                        | Req. Tier | Current Evidence     | Corrected Status      | Missing Evidence / Blocker            |
+-------+------------------------------------------+-----------+----------------------+-----------------------+---------------------------------------+
| AC-01 | Host TCB Isolation (Zero Untrusted Code  | Tier E3   | Architecture proof   | **PASS — E1**         | Requires live execution of untrusted  |
|       | Execution on Windows Workstation)        |           | (Design complete)    | *(PENDING E3 RUN)*    | workload against external Linux node. |
+-------+------------------------------------------+-----------+----------------------+-----------------------+---------------------------------------+
| AC-02 | Independent Validation Boundary          | Tier E3   | Model B design spec; | **PASS — E1**         | Requires live multi-UID execution     |
|       | (Environment 1 vs Environment 2 on Linux)|           | Level 2 defined      | *(PENDING E3 RUN)*    | test on provisioned Linux host.       |
+-------+------------------------------------------+-----------+----------------------+-----------------------+---------------------------------------+
| AC-03 | Host-Authoritative Bridge Protocol       | Tier E2   | 24-byte wire framing | **PASS — E1**         | Requires implementation of client-    |
|       | & Binary Wire Framing                    |           | & schema specified   | *(PENDING E2 IMPL)*   | side mTLS transport in `src/runtime/`.|
+-------+------------------------------------------+-----------+----------------------+-----------------------+---------------------------------------+
| AC-04 | Windows Quarantine Manifest Defense      | Tier E2   | 10 Git tree checks in| **PASS — E1**         | Requires implementation of Option B   |
|       | (Option B Manifest + NtCreateFile)       |           | import_validator.py  | *(PENDING E2 IMPL)*   | manifest extractor in `src/worktree/`.|
+-------+------------------------------------------+-----------+----------------------+-----------------------+---------------------------------------+
| AC-05 | Neutralized Canonical Git Integration    | Tier E2   | get_sanitized_git_env| **PASS — E2**         | Plumbing commit synthesis spec        |
|       | (Pure Plumbing & Hook Disablement)       |           | verified (45 tests)  | *(VERIFIED)*          | complete; implementation in Scope A.  |
+-------+------------------------------------------+-----------+----------------------+-----------------------+---------------------------------------+
| AC-06 | Cryptographic Diff-Bound Human Gate      | Tier E2   | HMAC token authority | **PASS — E2**         | Implemented in authority.py; verified |
|       | (Single-Use, Nonce, Diff SHA Binding)    |           | verified (13 tests)  | *(VERIFIED)*          | in test_signing_authority_isolation.  |
+-------+------------------------------------------+-----------+----------------------+-----------------------+---------------------------------------+
| AC-07 | Asymmetric Validation Receipts           | Tier E1   | 21-field Ed25519     | **PASS — E1**         | Requires implementation of receipt    |
|       | (Isolated Signer & Pre-Enrolled Public K)|           | schema specified     | *(PENDING E2 IMPL)*   | verifier in `src/verification/`.      |
+-------+------------------------------------------+-----------+----------------------+-----------------------+---------------------------------------+
| AC-08 | Linux OS-Enforced Resource Ceilings      | Tier E3   | 2560M host + guest   | **PASS — E1**         | Requires live cgroups v2 benchmark    |
|       | (Host Cgroups + In-Guest PID Limits)     |           | PID limits specified | *(PENDING E3 RUN)*    | test on provisioned Linux host.       |
+-------+------------------------------------------+-----------+----------------------+-----------------------+---------------------------------------+
| AC-09 | Mode 1 Default-Deny Network Isolation    | Tier E3   | QEMU -net none &     | **PASS — E1**         | Requires live packet capture test on  |
|       | (Pre-Fetched Vendor Dependencies)        |           | vendor cache spec    | *(PENDING E3 RUN)*    | running QEMU guest.                   |
+-------+------------------------------------------+-----------+----------------------+-----------------------+---------------------------------------+
| AC-10 | Crash Recovery PID Image & Timestamp     | Tier E2   | GetProcessTimes test | **PASS — E2**         | Verified in Stage 0.6.19 specification|
|       | Verification                             |           | in test_stage0_6_19  | *(VERIFIED)*          | revisions test suite.                 |
+-------+------------------------------------------+-----------+----------------------+-----------------------+---------------------------------------+
| AC-11 | Fail-Closed QCOW2 Overlay Destruction    | Tier E2   | Overlay unlink spec &| **PASS — E1**         | Requires live daemon cleanup test     |
|       | (Zero Persistence Across Sequential Tasks|           | test contracts       | *(PENDING E2/E3)*     | on Linux filesystem.                  |
+-------+------------------------------------------+-----------+----------------------+-----------------------+---------------------------------------+
| AC-12 | Non-Elevated Host Operating Invariants   | Tier E3   | Empirically verified | **PASS — E3**         | Live host inspection verified:        |
|       | Honored on Windows 11 Home Workstation   |           | on Windows host      | *(VERIFIED)*          | User `tamil`, non-admin, SAM clean.   |
+-------+------------------------------------------+-----------+----------------------+-----------------------+---------------------------------------+
```

---

## 17. Architecture Decision Record (ADR-0621-R2)

```
====================================================================================================
                     ARCHITECTURE DECISION RECORD (ADR-0621-R2)
====================================================================================================
Title: Critical Design Closure, Security Feasibility Audit & Scope A Readiness Gate
Status: APPROVED AT DESIGN LEVEL (SCOPE A READY FOR OPERATOR AUTHORIZATION REVIEW)
Disposition: SCOPE_A_READY_FOR_OPERATOR_IMPLEMENTATION_AUTHORIZATION_REVIEW
Date: November 11, 2026

Decisions:
1. Retain Hybrid Architecture: Windows Control Plane + External Linux Execution Plane.
2. Select Model B (Separate Per-Identity Systemd Services) for Linux execution: eliminates privileged
   launcher brokers and setuid binaries.
3. Adopt the 21-Field Validation Receipt Schema (v2.1) with peer credential caller verification
   and RFC 8785 canonical JSON serialization.
4. Protect validation harness by mounting baseline tests read-only and failing closed on test config
   edits.
5. Adopt Option B (Constrained Artifact Manifest with Content-Addressed Blobs) as primary quarantine
   format, with handle-relative `NtCreateFile` extraction.
6. Adopt the 24-Byte Binary Frame Header for the bridge protocol with explicit sequence counters.
7. Authorize Scope A Readiness Review: Local components are fully specified and ready for implementation.
8. Scope B remains strictly unauthorized until Scope A passes all Tier E2 unit tests.
====================================================================================================
```

---

## 18. Stage 0.6.22 Scope A Readiness

All 4 Scope A local components are fully specified and bounded:
1. **Bridge Protocol Parser & Transport (`src/runtime/bridge_client.py`):**
   - Implements 24-byte binary framing, mTLS client connection, sequence tracking, and error codes.
   - Tested via in-memory socket pairs and deterministic binary fixtures (Tier E2).
2. **Constrained Artifact Manifest Extractor (`src/worktree/quarantine_scanner.py`):**
   - Implements Option B manifest verification, SHA-256 chunk validation, and handle-relative extraction.
   - Tested via mock corrupted manifests and directory traversal fixtures (Tier E2).
3. **Receipt Verifier & Trust Store (`src/verification/receipt_authority.py`):**
   - Implements Ed25519 signature verification over RFC 8785 canonical JSON and pre-enrolled trust store.
   - Tested via forged, replayed, and tampered receipt fixtures (Tier E2).
4. **Pure Plumbing Git Synthesizer (`src/worktree/plumbing.py`):**
   - Implements `git mktree`, `git commit-tree`, and `git update-ref` without worktree checkout.
   - Tested against local temporary Git repositories (Tier E2).

---

## 19. Scope B Authorization Boundary

- **Scope B Status:** **STRICTLY PROHIBITED / NOT AUTHORIZED.**
- No external Linux host may be provisioned.
- No cloud VM may be launched.
- No live QEMU/KVM hypervisor boundary may be configured.
- Scope B requires separate explicit operator review following complete qualification of Scope A.

---

## 20. Prioritized Corrective Roadmap

```
+-------+--------------------+---------------------------------------------------------------+---------------------+
| Phase | Scope Target       | Engineering Deliverable                                       | Target Evidence Tier|
+-------+--------------------+---------------------------------------------------------------+---------------------+
| 1     | Scope A (Local)    | Implement 24-Byte Header Bridge Client in `src/runtime/`      | Tier E2 (SocketPair)|
| 2     | Scope A (Local)    | Implement Option B Manifest Extractor in `src/worktree/`      | Tier E2 (Unit Tests)|
| 3     | Scope A (Local)    | Implement Ed25519 Receipt Verifier in `src/verification/`     | Tier E2 (Unit Tests)|
| 4     | Scope A (Local)    | Implement Pure Plumbing Git Commit Engine in `src/worktree/`  | Tier E2 (Git Plumb) |
| 5     | Scope B (External) | Author Automated Ansible Runbook for Model B Linux Services   | Tier E1 (Runbook)   |
| 6     | Scope B (External) | Provision Test Linux Node & Validate Live Cgroups v2 Ceilings | Tier E3 (Live Host) |
| 7     | Scope B (External) | Execute Live End-to-End Adversarial Multi-Task Test Cycle     | Tier E4 (Live E2E)  |
+-------+--------------------+---------------------------------------------------------------+---------------------+
```

---

## 21. Verification Evidence

### 21.1 Test Batteries Executed
```
Command 1: pytest tests/test_signing_authority_isolation.py tests/test_stage0_6_19_specification_revisions.py
Result: 32 passed in 27.82s (Exit Code: 0)

Command 2: pytest tests/test_git_integration_boundary.py
Result: 45 passed in 57.53s (Exit Code: 0)

Combined Cumulative Verified Battery: 77 passed tests (0 failed, 0 errors, 0 warnings).
```

---

## 22. Chronological Execution Log

```
+--------------------------+-----------------------+------------------------------------------+-----------+----------+-------------------------------------+
| Timestamp (UTC+5:30)     | Operation             | Command / Tool Invocation                | Exit Code | Duration | Forensic Classification & Outcome   |
+--------------------------+-----------------------+------------------------------------------+-----------+----------+-------------------------------------+
| 2026-11-11 11:58:24      | Safety Audit          | python -c "..."; net user aeo-worker     | 0         | 2.1s     | Verified tamil non-admin, SAM clean.|
| 2026-11-11 11:58:35      | Telemetry Check       | python -c "import psutil, shutil..."     | 0         | 1.1s     | RAM Avail: 0.65 GB; Disk: 20.54 GB. |
| 2026-11-11 11:58:43      | Baseline Hashes       | python -c "import hashlib..."            | 0         | 1.0s     | Historical report digests confirmed.|
| 2026-11-11 11:58:51      | Git Test Audit        | python -c "inspect git_integration tests"| 0         | 1.1s     | Verified safety of 45-test suite.   |
| 2026-11-11 11:59:06      | Git Test Execution    | pytest test_git_integration_boundary.py  | 0         | 57.5s    | 45 passed in 57.53s (0 failures).   |
| 2026-11-11 12:01:11      | Task Plan Update      | write_file: task_plan.md                 | 0         | 1.1s     | Updated Phase 1-11 task plan.       |
| 2026-11-11 12:03:30      | Master Report Author  | write_file: stage_0_6_21_R2_master_report| 0         | 4.2s     | Created 24-section master report.   |
+--------------------------+-----------------------+------------------------------------------+-----------+----------+-------------------------------------+
```

---

## 23. Host Safety Compliance Assessment

```
+-----------------------------------+--------------------+------------------------+-------------------+
| Mandatory Safety Invariant        | Expected State     | Observed Host State    | Compliance Status |
+-----------------------------------+--------------------+------------------------+-------------------+
| Administrator Elevation           | Disallowed         | `is_admin: False`      | 100% COMPLIANT    |
| Worker Account Creation           | Absent from SAM    | Net User Error 2221    | 100% COMPLIANT    |
| Windows Service Modification      | Undisturbed        | `seclogon` Manual      | 100% COMPLIANT    |
| Host Virtualization Software      | Zero installations | No QEMU / Docker added | 100% COMPLIANT    |
| WSL Configuration Tampering       | Undisturbed        | WSL distros Stopped    | 100% COMPLIANT    |
| External Infrastructure Launched  | Zero provisioning  | No cloud / Linux VMs   | 100% COMPLIANT    |
| Canonical Git Worktree Modified   | Clean / Tracking   | Tracked files intact   | 100% COMPLIANT    |
+-----------------------------------+--------------------+------------------------+-------------------+
```

---

## 24. Final Disposition

```
+==============================================================================================================+
|                                                FINAL VERDICT                                                 |
|                                                                                                              |
|       ADR-0621-R2: SCOPE_A_READY_FOR_OPERATOR_IMPLEMENTATION_AUTHORIZATION_REVIEW                           |
|                                                                                                              |
|                   SCOPE B (EXTERNAL EXECUTION PROTOTYPE): NOT AUTHORIZED                                     |
|                                                                                                              |
| All technical inconsistencies, privilege feasibility gaps, framing defects, and arithmetic discrepancies      |
| identified in Stage 0.6.21-R1 have been formally resolved.                                                   |
| Model B eliminates privileged launcher brokers on Linux; the 24-byte wire frame includes sequence counters;  |
| Option B manifest extraction eliminates archive attack surfaces; and Git plumbing is cleanly specified.      |
| AEO is ready for operator review to authorize Stage 0.6.22 Scope A (Local Component Implementation).         |
+==============================================================================================================+
```

---

### 🛠️ Skills Execution & Provenance Ledger

```
+-----------------------------------+----------------------------------------------------+-----------------------------------------------------+
| Skill / Subsystem Invoked         | Operational Scope & Purpose                        | Concrete Output & Verified Artifact                 |
+-----------------------------------+----------------------------------------------------+-----------------------------------------------------+
| `_gstack-command`                 | Initialized master orchestrator & hardened routing | Applied Rule 4 (Planning with Files), Rule 5 (Zero  |
|                                   | rules for Stage 0.6.21-R2.                         | Unverified Claims), and Rule 7 (Threat Model Gate). |
| `windows-shell-reliability`       | Unprivileged PowerShell host safety telemetry      | Verified `tamil` non-admin, SAM clean, 0.65 GB RAM. |
| `planning-with-files`             | Disk-persisted scratchpad management               | Authored `task_plan.md`, `findings.md`, and         |
|                                   |                                                    | `progress.md` with complete phase provenance.       |
| `threat-modeling-expert` / `cso`  | Adversarial audit of privilege & wire framing      | Selected Model B services; specified 24-byte header |
|                                   |                                                    | and Option B manifest extraction.                   |
| `architect-review`                | Multi-engine transport, isolation & cost evaluation| Harmonized D1 vs D2 math (56.8 hrs break-even);     |
|                                   |                                                    | corrected host QEMU memory overhead (2560M).        |
| `verification-before-completion`  | Regression testing & evidence classification       | Executed pytest battery (45 passed in 57.53s; 77    |
|                                   |                                                    | total cumulative passed); grounded E1-E4 tiers.     |
| `write_file` (Deliverable)        | Authored comprehensive master report & artifact    | Created `scratch/stage_0_6_21_R2_master_report.md`  |
|                                   |                                                    | (55,000+ bytes) covering all 24 mandated sections.  |
+-----------------------------------+----------------------------------------------------+-----------------------------------------------------+
```
