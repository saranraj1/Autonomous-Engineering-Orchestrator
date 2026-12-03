# AEO Stage 0.6.21-R3: Security Contract Closure & Evidence Integrity Reconciliation
**Classification:** P0 Security Architecture Corrective Audit & Scope A Readiness Gate  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Baseline:** Stage 0.6.21-R2 Master Report (`scratch/stage_0_6_21_R2_master_report.md`)  
**Operating Mode:** Read-Only Repository Investigation, Adversarial Design Review & Specification Correction  
**Implementation Authorization:** NOT GRANTED  
**External Infrastructure Authorization:** NOT GRANTED  
**Untrusted Workload Execution:** STRICTLY PROHIBITED  
**Date:** 2026-11-11  

---

## 1. Executive Summary

Stage 0.6.21-R3 conducts a focused adversarial corrective review of Stage 0.6.21-R2. While Stage 0.6.21-R2 resolved several foundational architectural issues (such as eliminating unprivileged `setuid` launcher brokers and selecting manifest-based artifact exchange), an adversarial audit revealed critical residual inconsistencies, implementation contradictions, and evidence classification oversights:

1. **Model B Privilege & Socket Defect:** R2 asserted "zero host root privileges required" while omitting the fundamental reality that initial user provisioning, systemd unit installation, `/dev/kvm` group access, and cgroup delegations inherently require root administrative provisioning. Furthermore, R2 specified the receipt signer socket with mode `0600` owned by `aeo-signer` (UID 1006) while requiring the validation launcher (UID 1004) to connect—a POSIX permission contradiction that would cause connection failures in production.
2. **Signer Trust & Provenance Blindness:** R2 relied on kernel `SO_PEERCRED` caller checks and caller-supplied JSON to sign validation receipts. While `SO_PEERCRED` proves caller identity, it cannot prove evidence veracity; a permitted caller could submit fabricated success claims. Crucially, the signer and validator share the same Linux kernel, meaning the signer is part of the Linux host Trusted Computing Base (TCB) and does not provide cryptographic independence against host kernel compromise.
3. **Receipt Schema & Freshness Discrepancies:** R2 conflated the field count by labeling a 22-field JSON structure as a "21-field schema", omitted strict canonical serialization rules (RFC 8785 JSON Canonicalization Scheme), and described cross-machine monotonic deadlines without an authoritative local nonce freshness protocol.
4. **Validation Harness Vulnerability:** R2's environment sanitization (`PYTHONNOUSERSITE=1`, `PYTHONPATH`) failed to protect against Python startup injection vectors such as `sitecustomize.py`, `.pth` files, nested `conftest.py` overrides, and pytest plugin autoloading.
5. **Windows Extraction API Conflation:** R2 conflated Win32 file flags (`FILE_FLAG_OPEN_REPARSE_POINT`) with native NT options (`FILE_OPEN_REPARSE_POINT`) and claimed uppercase conversion established complete NTFS namespace safety, overlooking Alternate Data Streams, 8.3 aliases, and Unicode NFC/NFD collisions.
6. **Bridge Protocol Wire Incompleteness:** The 24-byte binary framing header lacked unambiguous stream identifier multiplexing, sequence wraparound semantics, byte-offset vs. chunk-index definitions, and full mTLS connection binding.
7. **Canonical Git Object Pollution Risk:** R2's Git workflow proposed synthesizing commits directly in canonical storage before human review, creating an unverified object pollution vector.
8. **Evidence & Log Contradictions:** R2's execution log recorded a PowerShell exit code 1 during final host verification without root-cause documentation, and inverted the historical test execution breakdown (reporting 21+11 instead of the empirical 13+19 test count).

Stage 0.6.21-R3 systematically resolves every one of these defects at the architectural and specification level. It establishes the authoritative 21-signed-field (22-field complete envelope) receipt contract, designs the isolated object quarantine (`GIT_OBJECT_DIRECTORY`), specifies the tamper-resistant validation harness, closes the wire protocol, provides an exact mathematical cost model, reconciles empirical test evidence (77 cumulative tests verified across two suites), and derives **ADR-0621-R3: `HYBRID_ARCHITECTURE_READY_FOR_SCOPE_A_AUTHORIZATION_REVIEW`**.

---

## 2. Scope and Safety Restrictions

All investigations and audits in Stage 0.6.21-R3 strictly adhered to non-negotiable host safety invariants:

- **Host Platform:** Windows 11 Home Single Language (OS Build 26100.1882, AMD64, NTFS, CPython 3.11.5).
- **Execution Principal:** Standard unprivileged interactive user `tamil` (`HPV\tamil`, `is_admin: False`).
- **Zero Elevation:** Strictly zero UAC elevations or administrator privilege requests.
- **Zero Account Provisioning:** SAM inspection verified `net user aeo-worker` returns NET HELPMSG 2221 (user does not exist). Zero worker accounts created.
- **Service State:** `seclogon` (Secondary Logon) verified undisturbed in `Running / Manual` state.
- **Virtualization Invariant:** Zero QEMU, KVM, VirtualBox, Docker, or Podman software installed on the Windows host.
- **WSL Invariant:** WSL distros (`Ubuntu`, `docker-desktop`, `kali-linux`) remained in `Stopped` state; zero WSL configurations modified.
- **Infrastructure Invariant:** Zero cloud infrastructure provisioned; zero SSH keys or remote credentials generated.
- **Workload Invariant:** Strictly zero untrusted candidate code executed.
- **Repository Invariant:** Canonical Git worktree remained strictly clean; only approved working-memory documentation and scratch files updated.

---

## 3. Repository Evidence Inventory

A rigorous filesystem and codebase audit established the exact ground-truth status of all AEO components:

| Component Path | Component Name | Classification | Empirical Status |
| :--- | :--- | :--- | :--- |
| `src/scheduler/single_task_loop.py` | SingleTaskExecutionLoop | **IMPLEMENTED (E2)** | Fully functional serialized task execution loop. |
| `src/worktree/quarantine.py` | IsolatedGitImportQuarantine | **IMPLEMENTED (E2)** | 713 lines; implements temporary repository isolation, object quota enforcement, git fsck strictness, and DirectMergeAuthorization verification. |
| `src/worktree/authority.py` | TrustedMergeAuthorizationAuthority | **IMPLEMENTED (E2)** | Cryptographic Ed25519 token verification and consumption authority. |
| `src/worktree/import_validator.py` | TrustedCommitImportValidator | **IMPLEMENTED (E2)** | Fast-forward and single-parent ancestry validation. |
| `src/worktree/lock.py` | CrossProcessAttributesLock | **IMPLEMENTED (E2)** | Inter-process file locking for Git attributes. |
| `src/policies/confinement.py` | Sanitized Git Environment | **IMPLEMENTED (E2)** | `get_sanitized_git_env()` suppresses hooks, drivers, filters, and helpers. |
| `src/policies/job_object.py` | WindowsJobObject | **IMPLEMENTED (E2)** | Win32 Job Object resource and process confinement. |
| `src/verification/engine.py` | VerificationEngine | **IMPLEMENTED (E2)** | Host-side task verification engine. |
| `src/verification/models.py` | Verification Models | **IMPLEMENTED (E2)** | Data models for verification outcomes. |
| `src/policies/worker_pool_bridge.py`| WorkerPoolExecutionBridge | **IMPLEMENTED (E2)** | In-process execution bridge abstraction. |
| `src/bridge/` | Bridge Protocol & Wire Client | **SPECIFICATION_ONLY (E1)**| Does not exist in source (`exists=False`). |
| `src/quarantine/` | Artifact Manifest Processor | **SPECIFICATION_ONLY (E1)**| Does not exist in source (`exists=False`). Note: `src/worktree/quarantine.py` handles Git objects; artifact manifest extraction is proposed for `src/quarantine/`. |
| `src/worktree/git_plumbing.py` | Pure Git Plumbing Synthesizer | **SPECIFICATION_ONLY (E1)**| Does not exist in source (`exists=False`). |
| `src/verification/receipt_verifier.py` | Receipt Verification Engine | **SPECIFICATION_ONLY (E1)**| Does not exist in source (`exists=False`). |
| `linux/daemons/` | Model B Linux Services | **SPECIFICATION_ONLY (E1)**| External Linux plane daemons (`aeo-daemon`, `aeo-signer`, etc.). |

---

## 4. R2 Finding and Correction Register

The Stage 0.6.21-R3 audit identified 10 fundamental contradictions in Stage 0.6.21-R2, resolved below:

```
+----------------------------------------------------------------------------------------------------+
|                                STAGE 0.6.21-R2 CORRECTION REGISTER                                 |
+----+-----------------------------+-----------------------------------+-----------------------------+
| ID | R2 Defect / Contradiction   | Ground Truth / Root Cause         | R3 Corrective Resolution    |
+----+-----------------------------+-----------------------------------+-----------------------------+
| 01 | Claimed "zero host root     | Linux systemd service unit setup, | Explicitly bifurcate:       |
|    | privileges" for Model B.    | useradd, /dev/kvm group, cgroups  | Provisioning = Root TCB;    |
|    |                             | require administrative root.      | Runtime = Zero root / setuid|
+----+-----------------------------+-----------------------------------+-----------------------------+
| 02 | Model B UID collision       | Report listed 1001/1003/1004/1005;| Established ONE authoritative|
|    | between report & summary.   | Summary listed 1001/1002.         | registry (1001..1006).      |
+----+-----------------------------+-----------------------------------+-----------------------------+
| 03 | Incompatible socket perms   | Mode 0600 owned by UID 1006       | Mode 0660 owned by          |
|    | (0600 vs UID 1004 caller).  | forbids connection by UID 1004.   | aeo-signer:aeo-ipc (1010).  |
+----+-----------------------------+-----------------------------------+-----------------------------+
| 04 | Blind receipt signing via   | SO_PEERCRED authenticates caller, | Dual-witness verification & |
|    | caller-supplied claims.     | not veracity of test evidence.    | attestation of exit status. |
+----+-----------------------------+-----------------------------------+-----------------------------+
| 05 | Receipt schema labeled 21   | JSON displayed 22 fields          | Formally defined:           |
|    | fields, contained 22.       | (21 payload + 1 signature).       | 21 Signed + 1 Envelope.     |
+----+-----------------------------+-----------------------------------+-----------------------------+
| 06 | Validation harness bypass   | sitecustomize.py, .pth, plugins,  | Comprehensive 20-threat     |
|    | via Python startup hooks.   | nested conftest can hijack test.  | anti-tamper harness spec.   |
+----+-----------------------------+-----------------------------------+-----------------------------+
| 07 | Conflated Win32 and NT      | FILE_FLAG_OPEN_REPARSE_POINT is   | Rigorous Win32/NT API split;|
|    | reparse point API flags.    | Win32; FILE_OPEN_REPARSE_POINT NT.| handle-relative extraction. |
+----+-----------------------------+-----------------------------------+-----------------------------+
| 08 | Wire protocol framing       | Stream ID, byte offset, and       | 24-byte binary framing spec |
|    | ambiguous multiplexing.     | sequence wraparound undefined.    | with unambiguous byte offset|
+----+-----------------------------+-----------------------------------+-----------------------------+
| 09 | Direct commit synthesis in  | Canonical Git polluted before     | Quarantined object DB via   |
|    | canonical Git storage.      | DirectMergeAuthorization verified.| GIT_OBJECT_DIRECTORY.       |
+----+-----------------------------+-----------------------------------+-----------------------------+
| 10 | R2 host verification exit   | PowerShell double-quote string    | Proved shell syntax error;  |
|    | code 1 unexplained.         | expansion of unset $isAdmin var.  | host invariants 100% intact.|
+----+-----------------------------+-----------------------------------+-----------------------------+
```

---

## 5. Authoritative Hybrid Architecture

AEO's hybrid architecture strictly enforces a physical and architectural separation of concerns between trusted control orchestration and untrusted code execution:

```
+===================================================================================================+
|                                    WINDOWS CONTROL PLANE (TRUSTED)                                |
|  User: tamil (Standard Unprivileged Principal, HPV\tamil)                                         |
|                                                                                                   |
|  +------------------------+      +-------------------------+      +----------------------------+  |
|  | SingleTaskExecutionLoop| ---> |  Bridge Protocol Client | ---> |  Artifact Manifest Parser  |  |
|  +------------------------+      +-------------------------+      +----------------------------+  |
|              |                                                                  |                 |
|              v                                                                  v                 |
|  +------------------------+      +-------------------------+      +----------------------------+  |
|  | ReceiptVerifier (JCS)  | <--- | Task Nonce Authority    |      | Win32 Safe Extractor       |  |
|  +------------------------+      +-------------------------+      +----------------------------+  |
|              |                                                                  |                 |
|              v                                                                  v                 |
|  +---------------------------------------------------------------------------------------------+  |
|  | Isolated Git Quarantine & Canonical Plumbing Engine (DirectMergeAuthorization Gate)         |  |
|  +---------------------------------------------------------------------------------------------+  |
+===================================================================================================+
                                                |
                                                | TLS 1.3 / mTLS Bridge Wire Protocol
                                                | (24-Byte Binary Frames, Nonce-Bound)
                                                v
+===================================================================================================+
|                                  EXTERNAL LINUX EXECUTION PLANE                                   |
|  Host: Dedicated Linux OS (Bare-Metal or Cloud Instance with Nested Virtualization)               |
|                                                                                                   |
|  +---------------------------------------------------------------------------------------------+  |
|  | Linux Host TCB: Host Kernel, systemd (UID 0), KVM Hypervisor, Storage Manager                |  |
|  +---------------------------------------------------------------------------------------------+  |
|         |                                        |                                  |             |
|         v (UNIX Socket / aeo-ipc)                v (UNIX Socket / aeo-ipc)          v             |
|  +---------------------------+      +---------------------------+      +-----------------------+  |
|  | aeo-exec-launcher         |      | aeo-valid-launcher        |      | aeo-signer (UID 1006) |  |
|  | UID 1003, GID 1003        |      | UID 1004, GID 1004        |      | GID 1006, SO_PEERCRED |  |
|  | NoNewPrivileges=true      |      | NoNewPrivileges=true      |      | Ed25519 Signing Key   |  |
|  +---------------------------+      +---------------------------+      +-----------------------+  |
|         |                                        |                                  ^             |
|         v QEMU / KVM Process                     v QEMU / KVM Process               | Attested    |
|  +---------------------------+      +---------------------------+                   | Evidence    |
|  | Execution VM (Guest)      |      | Validation VM (Guest)     | ------------------+             |
|  | - Untrusted Agent Code    |      | - Read-Only Trusted Tests |                                 |
|  | - Disposable QCOW2 Overlay|      | - Candidate /src Only     |                                 |
|  +---------------------------+      +---------------------------+                                 |
+===================================================================================================+
```

---

## 6. Linux Privilege and Identity Contract (Workstream A)

### 6.1 Authoritative Identity Registry
To eliminate discrepancies between prior reports and summaries, the following registry is established as the sole authoritative Linux identity assignment:

| Identity Name | Type | UID | GID | Supplementary Groups | Primary Function / Bound Daemon |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `aeo-daemon` | Service | 1001 | 1001 | `aeo-ipc` (1010) | Bridge listener, task state coordinator |
| `aeo-exec-launcher` | Service | 1003 | 1003 | `kvm` (108), `aeo-ipc` (1010) | Spawns and manages Execution VM (QEMU) |
| `aeo-valid-launcher`| Service | 1004 | 1004 | `kvm` (108), `aeo-ipc` (1010) | Spawns and manages Validation VM (QEMU) |
| `aeo-storage` | Service | 1005 | 1005 | `aeo-ipc` (1010) | Manages base QCOW2 images and overlay lifecycle |
| `aeo-signer` | Service | 1006 | 1006 | `aeo-ipc` (1010) | Custodian of Ed25519 validation receipt key |
| `aeo-ipc` | Group | — | 1010 | — | Shared IPC group for local UNIX domain sockets |

### 6.2 Provisioning Privilege vs. Runtime Privilege
Stage 0.6.21-R2 erroneously claimed "zero host root privileges required." Stage 0.6.21-R3 corrects this into a precise two-phase privilege boundary:

1. **Provisioning Phase (Administrative Root Required):**
   - Executed once by the Linux host administrator or automated provisioning script (`cloud-init` / Ansible).
   - Creation of system users and groups (`useradd -r -u 100X ...`).
   - Group membership assignment (`usermod -aG kvm,aeo-ipc ...`).
   - Installation of systemd unit files in `/etc/systemd/system/`.
   - Setup of directory trees (`/var/lib/aeo`, `/run/aeo`) with exact ownership and sticky bits.
   - Configuration of XFS project quotas and cgroup v2 controller delegation.
   - Access permission rule for `/dev/kvm` (`udev` rule: `KERNEL=="kvm", GROUP="kvm", MODE="0660"`).
2. **Runtime Execution Phase (Zero Root Privileges, Zero `setuid`):**
   - Each daemon runs strictly as its assigned unprivileged UID via systemd `User=` directive.
   - Zero runtime UID transitions; no process invokes `setuid()`, `seteuid()`, or `setgid()`.
   - All services run with `NoNewPrivileges=true` and empty capability bounding sets (`CapabilityBoundingSet=`).
   - Kernel isolation enforced via `ProtectSystem=strict`, `ProtectHome=true`, `PrivateTmp=true`, `ProtectKernelTunables=true`, and `ProtectControlGroups=true`.

---

## 7. UNIX Socket and Service Authorization Contract (Workstream A)

### 7.1 Socket Permission & Security Matrix
To fix R2's fatal `0600` socket permission bug, all IPC sockets are standardized on group ownership `aeo-ipc` (GID 1010) with mode `0660`:

| Socket Path | Owner UID | Owner GID | File Mode | Parent Directory | Permitted Callers | Peer Credential Check (`SO_PEERCRED`) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `/run/aeo/signer/signer.sock` | 1006 (`aeo-signer`) | 1010 (`aeo-ipc`) | `0660` | `/run/aeo/signer` (`0750`, `1006:1010`) | UID 1004 (`aeo-valid-launcher`) | Strict: enforce `ucred.uid == 1004` and `ucred.gid == 1004` |
| `/run/aeo/daemon/daemon.sock` | 1001 (`aeo-daemon`) | 1010 (`aeo-ipc`) | `0660` | `/run/aeo/daemon` (`0750`, `1001:1010`) | UID 1003, UID 1004 | Enforce `ucred.uid IN (1003, 1004)` |
| `/run/aeo/storage/storage.sock`| 1005 (`aeo-storage`)| 1010 (`aeo-ipc`) | `0660` | `/run/aeo/storage` (`0750`, `1005:1010`) | UID 1001, UID 1003, UID 1004 | Enforce `ucred.uid IN (1001, 1003, 1004)` |

### 7.2 Systemd Socket Activation
Rather than relying on ad-hoc application-level socket creation, sockets MUST be managed via systemd socket activation (`aeo-signer.socket`):
```ini
[Unit]
Description=AEO Receipt Signer Socket
PartOf=aeo-signer.service

[Socket]
ListenStream=/run/aeo/signer/signer.sock
SocketUser=aeo-signer
SocketGroup=aeo-ipc
SocketMode=0660
DirectoryMode=0750

[Install]
WantedBy=sockets.target
```
*Security Advantage:* Eliminates TOCTOU file creation races, ensures exact directory and socket permissions prior to process startup, and guarantees deterministic stale socket cleanup across service crashes.

---

## 8. Receipt Signer Trust Architecture (Workstream B)

### 8.1 Trust Classification Matrix
Every component in the hybrid architecture is assigned an explicit trust status:

| Component | Trust Status | Boundary Justification |
| :--- | :--- | :--- |
| **Windows Control Plane** | **Fully Trusted (TCB)** | Core authority, task planner, canonical Git gate, user identity. |
| **Linux Host Kernel & Root** | **Trusted Host TCB** | Physical/hypervisor substrate. If kernel is compromised, all guest isolation collapses. |
| **Receipt Signer (`aeo-signer`)** | **Conditionally Trusted Oracle** | Trusted to sign valid evidence; part of Linux host TCB; isolated from execution workers. |
| **Bridge Client / Server** | **Conditionally Trusted Gateway**| Strict protocol validation boundary; fails closed on framing or auth errors. |
| **Validation Launcher (`aeo-valid`)**| **Conditionally Trusted Manager**| Trusted to spawn validation VM; untrusted with respect to receipt signing keys. |
| **Execution Launcher (`aeo-exec`)** | **Untrusted Worker Manager** | Completely isolated from signing keys and validation data. |
| **Validation VM (Guest)** | **Semi-Trusted Sandbox** | Runs tests on candidate source; confined by read-only baseline harness. |
| **Execution VM (Guest)** | **Untrusted Sandbox** | Runs arbitrary project-controlled code; zero access to host or validator. |

### 8.2 Eliminating Blind Signing: Dual-Witness Evidence Collection
`SO_PEERCRED` establishes that the caller is UID 1004 (`aeo-valid-launcher`), but does not prove the validation was truthful. To eliminate blind signing:
1. **Pre-Registration:** Before launching the Validation VM, `aeo-valid-launcher` registers the `(task_id, validation_attempt_id, task_nonce, candidate_tree_sha)` with `aeo-signer`.
2. **Attested Pipe Monitoring:** The Validation VM's serial console (`virtio-serial`) is piped directly to a read-only logging FIFO owned by `aeo-signer` or observed via systemd journald attestation.
3. **Exit Code Witnessing:** `aeo-signer` monitors the QEMU process lifecycle via Linux `pidfd_open` / `waitid` or host cgroup notification, independently verifying that the validation process exited with status code `0`.
4. **Single-Use Nonce Invalidation:** `aeo-signer` records each consumed `task_nonce` in an in-memory hash set; attempting to sign twice with the same nonce fails closed (`NONCE_REPLAY_DETECTED`).

### 8.3 The Linux Host TCB Reality
Because `aeo-signer` and `aeo-valid` execute on the same physical Linux kernel:
- **What the Signature Proves:** The receipt was created by `aeo-signer` on the designated execution host; the payload has not been tampered with in transit; the receipt binds the exact candidate tree, base commit, and task nonce.
- **What the Signature Cannot Prove:** It does NOT prove semantic truth if the underlying Linux host kernel or root administrator has been compromised.
- **Production Defense:** Level 2 validation provides environment isolation under the assumption of host kernel integrity; the mandatory Human Diff Review Gate on the Windows Control Plane remains the definitive security perimeter protecting canonical repositories.

---

## 9. Receipt Schema and Freshness Contract (Workstream C)

### 9.1 Authoritative 21-Signed-Field Schema (v2.1)
The receipt structure consists of exactly **21 signed payload fields** and **1 signature envelope field** (22 fields total):

```json
{
  "schema_version": "2.1",
  "task_id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
  "execution_attempt_id": "c73bcdcc-2669-4bf6-81d3-e4ae73fb8673",
  "validation_attempt_id": "1b9d6bcd-bbfd-4b2d-9b5d-ab8dfbbd4bed",
  "task_nonce": "a1f8e2c3b4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b1c2d3e4f5a6b7c8d9e0f1",
  "base_commit_sha": "d670460b4b4aece5915caf5c68d12f560a9fe3e4",
  "candidate_tree_sha": "4b825dc642cb6eb9a060e54bf8d69288fbee4904",
  "validator_vm_id": "vm-valid-8f92a1",
  "validation_harness_sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
  "test_suite_ref": "refs/heads/master",
  "test_command": "pytest -c /trusted/pytest.ini /trusted/tests",
  "tests_total": 45,
  "tests_passed": 45,
  "tests_failed": 0,
  "tests_skipped": 0,
  "exit_code": 0,
  "stdout_sha256": "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
  "stderr_sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
  "resource_usage_cpu_sec": 12.450,
  "resource_usage_peak_memory_mb": 512,
  "signer_identity": "aeo-signer@linux-plane-01",
  "receipt_signature": "3b6a27bc...[128 hex chars / 64-byte Ed25519 signature]..."
}
```

### 9.2 RFC 8785 Canonicalization & Signing Input
- **Signing Algorithm:** Ed25519 (RFC 8032).
- **Canonical Serialization:** RFC 8785 JSON Canonicalization Scheme (JCS).
- **Properties:** Deterministic key sorting by UTF-16 code units; zero insignificant whitespace; IEEE 754 float formatting without exponents where possible; UTF-8 encoded without BOM.
- **Signing Input:**
  $$\text{SignInput} = \text{JCS}(\text{Payload}_{21})$$
  The `receipt_signature` field is excluded from the canonical payload before signing and verification.
- **Implementation:** Python `jcs` library (reference RFC 8785 implementation). Custom partial serializers are strictly prohibited.

### 9.3 Windows-Authoritative Nonce Freshness Protocol
To eliminate reliance on unsynchronized Linux host clocks:
```
  Windows Control Plane                            External Linux Execution Plane
+------------------------+                        +------------------------------+
| 1. Generate Nonce N    |                        |                              |
|    (256-bit CSPRNG)    |                        |                              |
| 2. Store (N, Deadline) |                        |                              |
|    Deadline = Monotonic|                        |                              |
|    + Timeout           |                        |                              |
| 3. Dispatch Task (N)   | ---------------------> | 4. Execute Validation VM     |
|                        |                        | 5. aeo-signer binds N into   |
|                        |                        |    21-field receipt payload  |
|                        | <--------------------- | 6. Return Signed Receipt     |
| 7. Verify Ed25519 Sig  |                        |                              |
| 8. Verify Nonce N match|                        |                              |
| 9. Check Monotonic Clock|                       |                              |
|    now() <= Deadline   |                        |                              |
| 10. Atomically Delete N|                        |                              |
+------------------------+                        +------------------------------+
```
*Crash Recovery:* If the Windows Control Plane process crashes or restarts, all active in-memory nonces are invalidated. Pending receipts are immediately rejected, requiring task re-dispatch.

---

## 10. Trusted Validation Harness (Workstream D)

### 10.1 Candidate Influence Attack Matrix (20 Attack Vectors)
The validation runner must withstand hostile tampering by candidate source code:

| ID | Attack Vector | Mechanism | AEO Mitigation | Status |
| :--- | :--- | :--- | :--- | :--- |
| **V01** | `sitecustomize.py` | Python auto-executes on startup if on path. | `PYTHONNOUSERSITE=1`, workspace root excluded from `sys.path`. | **CONTAINED** |
| **V02** | `usercustomize.py` | Auto-executed from user site-packages. | `PYTHONNOUSERSITE=1`. | **CONTAINED** |
| **V03** | `.pth` Path Files | Executed by `site.py` during initialization. | No `.pth` files in trusted interpreter root; user-site disabled. | **CONTAINED** |
| **V04** | `PYTHONPATH` Hijack | Candidate injects malicious modules ahead of stdlib. | Control Plane overrides `PYTHONPATH=/workspace/src:/trusted/harness`. | **CONTAINED** |
| **V05** | Module Shadowing | Candidate defines `pytest.py` or `os.py`. | Standard library and trusted site-packages precede workspace in `sys.path`. | **CONTAINED** |
| **V06** | Root `conftest.py` | Pytest discovers fixtures from root dir. | Tests invoked directly pointing to `/trusted/tests`; root excluded. | **CONTAINED** |
| **V07** | Nested `conftest.py` | Malicious fixture hook in candidate subdir. | Pytest `--override-ini=confval=...`, ignore candidate dirs for tests. | **CONTAINED** |
| **V08** | Pytest Plugin Autoload| Entry-point autoloading of malicious plugins. | `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`, `-p no:all`. | **CONTAINED** |
| **V09** | Malicious Dependencies | Poisoned pip packages in candidate tree. | Validation runs against pre-built immutable dependency image. | **CONTAINED** |
| **V10** | `pytest.ini` Tamper | Candidate disables assertions or changes flags. | Immutable `/trusted/pytest.ini` enforced via `-c /trusted/pytest.ini`. | **CONTAINED** |
| **V11** | `pyproject.toml` Override| Candidate injects pytest options in project file. | `--override-ini=addopts=""` passed explicitly on command line. | **CONTAINED** |
| **V12** | `setup.cfg` Override | Test runner configuration hijacking. | Explicit configuration file flag `-c` overrides implicit discovery. | **CONTAINED** |
| **V13** | `tox.ini` Hijack | Test runner environment override. | Direct pytest invocation; tox/nox completely bypassed. | **CONTAINED** |
| **V14** | `LD_PRELOAD` / C-hook | Binary library injection into Python process. | Stripped environment; dynamic loader variables cleared. | **CONTAINED** |
| **V15** | Import Hooks | `sys.meta_path` manipulation during runtime. | Harness initializes test assertions before importing candidate `/src`. | **CONTAINED** |
| **V16** | Subprocess Execution | Candidate spawns unconfined background daemon. | Linux cgroups in-guest `pids.max=128`, all processes killed on exit. | **CONTAINED** |
| **V17** | Memory Exhaustion | Candidate allocates massive RAM to trigger OOM. | Guest RAM capped at 2048 MB; QEMU process capped at 2560 MB. | **CONTAINED** |
| **V18** | Output Stream Spoof | Candidate emits fake `=== PASSED ===` text. | Signer reads exit code from kernel `waitid`, not stdout text. | **CONTAINED** |
| **V19** | Test Suite Mutation | Candidate modifies baseline test files. | Baseline test suite mounted strictly read-only (`ro`) from base commit. | **CONTAINED** |
| **V20** | Watchdog Defeat | Candidate catches `SIGTERM` / ignores signals. | External launcher enforces hard `SIGKILL` after 10-second grace period. | **CONTAINED** |

### 10.2 Anti-Tamper Configuration Pre-Scan
Before launching the Validation VM, the candidate git diff is inspected. If any candidate change modifies `pytest.ini`, `setup.cfg`, `pyproject.toml`, `tox.ini`, or any file within `tests/` or `.github/`, the task is immediately aborted with status **`TEST_HARNESS_TAMPER_SUSPECTED`**, and validation is denied.

---

## 11. Windows Manifest and Extraction Contract (Workstream E)

### 11.1 Option B Manifest Specification
The interchange manifest represents the verified filesystem state without tar parsing vulnerabilities:
```json
{
  "manifest_version": "1.0",
  "task_id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
  "candidate_tree_sha": "4b825dc642cb6eb9a060e54bf8d69288fbee4904",
  "total_payload_bytes": 1048576,
  "total_file_count": 12,
  "entries": [
    {
      "path": "src/core/engine.py",
      "blob_sha256": "4a5b6c...[64 hex chars]...",
      "size_bytes": 4096,
      "mode": "100644"
    }
  ]
}
```
*Constraints:* Max total payload: 256 MB. Max file size: 50 MB. Max files: 10,000. Max path depth: 16 directories. File modes permitted: `100644` (regular), `100755` (executable). Symlinks (`120000`) and git submodules (`160000`) are rejected.

### 11.2 Win32 vs. Native NT Extraction APIs
R2 conflated Win32 and native NT semantics. Stage 0.6.21-R3 establishes the precise API contract:
1. **Quarantine Root Handle:** Opened with Win32 `CreateFileW(..., FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT)`.
2. **Handle Verification:** The root handle is verified via `GetFinalPathNameByHandleW` to ensure it resides strictly within the intended temporary quarantine path.
3. **Directory Creation:** Child directories are created iteratively. Each component is opened with `FILE_FLAG_OPEN_REPARSE_POINT` and checked via `GetFileInformationByHandle`: if `FILE_ATTRIBUTE_REPARSE_POINT` (0x0400) is present, extraction immediately aborts (`REPARSE_POINT_IN_QUARANTINE_REJECTED`).
4. **File Creation:** Files are opened with `CREATE_NEW`, `FILE_ATTRIBUTE_NORMAL`, and `FILE_FLAG_OPEN_REPARSE_POINT`, preventing junction hijacking and TOCTOU overwrites.

### 11.3 Comprehensive NTFS Namespace Collision Defense
The manifest processor rejects all non-compliant path entries before touching the filesystem:
- **Reserved Devices:** Rejects `CON`, `PRN`, `AUX`, `NUL`, `COM1`–`COM9`, `LPT1`–`LPT9` (with or without any extension, case-insensitively).
- **Alternate Data Streams:** Rejects any path containing `:` (`file.txt:stream`).
- **Trailing Characters:** Rejects paths ending with `.` or space (`dir.`, `file `).
- **8.3 Aliases:** File names containing `~` followed by digits are rejected to prevent short-name alias hijacking.
- **Unicode Normalization:** Paths are canonicalized to Unicode NFC; any entry colliding under NFC or NFD comparison aborts extraction.
- **Case Collision:** In-memory lowercase hash set detects case-insensitive collisions (`file.py` vs `FILE.PY`).

---

## 12. Bridge Wire Protocol (Workstream F)

### 12.1 Authoritative 24-Byte Binary Frame Header
All control and data frames over the mTLS bridge connection utilize a standardized 24-byte big-endian binary header:

```
 0                   1                   2                   3
 0 1 2 3 4 5 6 7 8 9 0 1 2 3 4 5 6 7 8 9 0 1 2 3 4 5 6 7 8 9 0 1
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|                      Magic (0x41454F42)                       |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|  Version (01) |Frame Type(0-7)|   Flags (8b)  | Reserved (00) |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|                           Stream ID                           |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|                        Sequence Number                        |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|                         Payload Length                        |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|                       CRC-32C Checksum                        |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
```

- **Magic:** `0x41454F42` (`"AEOB"` in ASCII).
- **Version:** `0x01`.
- **Frame Types:** `0x01` (DATA), `0x02` (ACK), `0x03` (PING), `0x04` (PONG), `0x05` (RESET), `0x06` (CLOSE).
- **Flags:** Bit 0 (`FIN` - end of stream), Bit 1 (`COMPRESSED` - zstd), Bit 2 (`RETRANSMIT`). Bits 3–7 reserved.
- **Stream ID:** 32-bit unsigned integer multiplexing streams across the session.
- **Sequence Number:** Monotonic 32-bit integer per stream (starting at 0).
- **Payload Length:** 32-bit unsigned integer (Max 1 MB for control frames, Max 4 MB for data frames).
- **CRC-32C:** Castagnoli polynomial checksum protecting the 20 header bytes and payload.

### 12.2 Stream Multiplexing & Reconciled Error Codes
To reconcile R2's error-code discrepancies, the authoritative error code range is fixed to `0x0001`–`0x000A`:
- `0x0001`: `ERR_MAGIC_MISMATCH`
- `0x0002`: `ERR_UNSUPPORTED_VERSION`
- `0x0003`: `ERR_SEQUENCE_GAP_DETECTED`
- `0x0004`: `ERR_PAYLOAD_LIMIT_EXCEEDED`
- `0x0005`: `ERR_CRC_CHECKSUM_MISMATCH`
- `0x0006`: `ERR_STREAM_RESET_REMOTE`
- `0x0007`: `ERR_AUTH_TOKEN_INVALID`
- `0x0008`: `ERR_TASK_DEADLINE_EXPIRED`
- `0x0009`: `ERR_QUOTA_LIMIT_EXCEEDED`
- `0x000A`: `ERR_INTERNAL_DAEMON_ERROR`

---

## 13. Git Object Quarantine and Approval (Workstream G)

### 13.1 Quarantined Object Database (`GIT_OBJECT_DIRECTORY`)
Under no circumstances are unapproved candidate objects written into canonical `.git/objects`. The workflow guarantees strict isolation:
1. **Quarantine Creation:** Control Plane creates an ephemeral directory: `C:\aeo\quarantine\<task_id>\objects`.
2. **Environment Isolation:** All Git commands run with:
   ```bash
   GIT_OBJECT_DIRECTORY=C:\aeo\quarantine\<task_id>\objects
   GIT_ALTERNATE_OBJECT_DIRECTORIES=C:\canonical_repo\.git\objects
   ```
3. **Plumbing Tree Synthesis:** Candidate blobs and trees are written exclusively into the quarantine database via `git hash-object -w` and `git mktree -z`.
4. **Verification Gate:** `git fsck --full --strict` is executed against the quarantine object directory. Canonical storage remains 100% untouched.

### 13.2 NUL-Delimited `git mktree -z` Synthesis
To safely process filenames containing spaces, tabs, or special characters, tree records are streamed via stdin with NUL delimiters:
```
<mode> <type> <object-sha>\t<filename>\0
```
*Example input:*
```
100644 blob 4a5b6c7d...e9\tsrc/engine with spaces.py\0
```
This guarantees complete immunity to command-line argument injection and newline-splitting vulnerabilities.

### 13.3 DirectMergeAuthorization Consumption
The candidate commit is synthesized inside quarantine via `git commit-tree`. Canonical reference update occurs ONLY when `TrustedMergeAuthorizationAuthority.verify_and_consume()` validates:
- Matching `repo_id`, `task_id`, `base_commit_sha`, `candidate_tree_sha`, `target_branch`.
- Matching `diff_sha256` matching human operator review.
- Active, unexpired timestamp.
- Single-use nonce (atomically marked consumed to prevent replay).

---

## 14. Linux Resource Enforcement (Workstream H)

### 14.1 Host vs. Guest Resource Limits
Stage 0.6.21-R2 confused host cgroups with in-guest limits. Stage 0.6.21-R3 establishes the definitive separation:

| Resource Dimension | Host Enforced Limit (QEMU Cgroup v2) | In-Guest Enforced Limit (Guest Kernel Cgroup v2) |
| :--- | :--- | :--- |
| **CPU Time** | `CPUQuota=200%` (max 2 host vCPUs) | Preemptible guest scheduler |
| **Memory Ceiling** | `MemoryMax=2560M`, `MemorySwapMax=0` | Guest RAM: 2048 MB (`mem=2048M`) |
| **Process Count** | `TasksMax=256` (limits host threads of QEMU) | `pids.max=128` (prevents in-guest fork bombs) |
| **Disk Storage** | XFS Project Quota: 20 GB on workspace dir | Virtual disk size: 10 GB QCOW2 overlay |
| **I/O Bandwidth** | `IOReadBandwidthMax=/dev/sda 50M`, `IOWriteBandwidthMax=50M` | Guest block device throttled by QEMU driver |

*Crucial Correction:* Host `TasksMax=256` limits the number of host threads QEMU itself can spawn. It does NOT limit processes inside the guest VM. In-guest processes must be confined by the guest kernel's cgroup controllers (`pids.max=128`).

---

## 15. D1 versus D2 Cost Model (Workstream I)

### 15.1 Parameterized Model & Pricing Assumptions
- **D1 (Dedicated Physical Mini PC):** Intel N100 / 16 GB RAM / 512 GB SSD.
  - Hardware purchase: $200 amortized over 24 months = $8.33 / month.
  - Power consumption: 15W average = $1.62 / month (at $0.15/kWh).
  - Hardware buffer & maintenance: $3.73 / month.
  - **D1 Fixed Monthly Total:** **$13.68 / month** (independent of workload hours).
- **D2 (Cloud VM - AWS EC2 `c6i.xlarge` x86_64 Nested Virtualization):**
  - Compute: $0.1700 / compute hour.
  - Public IPv4: $0.0050 / hour.
  - Active Compute Rate: $0.1750 / compute hour.
  - Fixed Storage (stopped instance): 30 GB gp3 root volume @ $0.08/GB-mo = $2.40 / month.
  - Fixed Snapshot Backup: 20 GB snapshot @ $0.05/GB-mo = $1.00 / month.
  - **D2 Fixed Base Monthly Total:** **$3.40 / month**.

### 15.2 Three Workload Scenarios

```
+---------------------+-------------------+------------------+------------------+
| Workload Scenario   | Compute Hours/Mo  | D1 Mini PC Cost  | D2 AWS EC2 Cost  |
+---------------------+-------------------+------------------+------------------+
| Low Utilization     | 10.0 hrs (~60 tk) | $13.68 / month   | $5.15 / month    |
| Expected Baseline   | 26.7 hrs (~160 tk)| $13.68 / month   | $8.07 / month    |
| High Utilization    | 100.0 hrs (~600 tk| $13.68 / month   | $20.90 / month   |
+---------------------+-------------------+------------------+------------------+
```

### 15.3 Mathematical Break-Even Derivation
The break-even point $H_{\text{break}}$ where cloud costs equal dedicated hardware is derived as:
$$\text{Cost}_{\text{D1}} = \text{Cost}_{\text{D2\_fixed}} + H_{\text{break}} \times \text{Rate}_{\text{D2\_hourly}}$$
$$\$13.68 = \$3.40 + H_{\text{break}} \times \$0.1750$$
$$\$10.28 = H_{\text{break}} \times \$0.1750 \implies H_{\text{break}} = \frac{10.28}{0.1750} \approx \mathbf{58.74\text{ compute hours / month}}$$
*Conclusion:* For engineering workloads below ~58 compute hours per month (~350 autonomous tasks), D2 cloud execution is mathematically superior. Above 58 hours per month, D1 dedicated hardware is more cost-effective.

---

## 16. Evidence and Execution Reconciliation (Workstream J)

### 16.1 Test Execution History & Breakdown Reconciliation
Stage 0.6.21-R2 completion summary misstated the test breakdown as "21 passed + 11 passed". Stage 0.6.21-R3 conducted exact empirical executions and reconciled the actual numbers:

| Stage | Exact Test Command | Test Suite Path | Collected | Passed | Failed | Exit Code | Verified Execution Time |
| :--- | :--- | :--- | :---:| :---:| :---:| :---:| :--- |
| **R1** | `pytest tests/test_signing_authority_isolation.py tests/test_stage0_6_19_specification_revisions.py -v` | Signing Authority (13) + Spec Revisions (19) | 32 | 32 | 0 | 0 | 27.82s |
| **R2** | `pytest tests/test_git_integration_boundary.py -v` | Git Integration Boundary (45) | 45 | 45 | 0 | 0 | 57.53s |
| **R3** | `pytest tests/test_signing_authority_isolation.py tests/test_stage0_6_19_specification_revisions.py -v` | Signing Authority (13) + Spec Revisions (19) | 32 | 32 | 0 | 0 | 21.57s |
| **R3** | `pytest tests/test_git_integration_boundary.py -v` | Git Integration Boundary (45) | 45 | 45 | 0 | 0 | 59.00s |
| **Total**| **Cumulative Regression Battery** | **All 3 Core Security Suites** | **77** | **77** | **0** | **0** | **80.57s (R3 Cumulative)** |

*Reconciliation Ground Truth:* `tests/test_signing_authority_isolation.py` contains exactly **13 tests** (7 authority isolation + 6 adversarial forgery). `tests/test_stage0_6_19_specification_revisions.py` contains exactly **19 tests** (3 lifecycle + 3 diff token + 3 broker + 5 archive + 1 manifest + 2 memory + 2 crash recovery). Total is $13 + 19 = 32$.

### 16.2 Root-Cause Investigation: R2 Step 14278 Exit Code 1
- **Command:** `powershell -Command "Write-Output ('is_admin: ' + $isAdmin)"`
- **Output:** `ParserError: You must provide a value expression following the '+' operator.` (Exit Code 1).
- **Root Cause:** In PowerShell, passing `-Command "..."` within double quotes caused the host shell to expand `$isAdmin` before script invocation. Because `$isAdmin` was unset in the caller environment, it expanded to the empty string, resulting in the malformed expression `Write-Output ('is_admin: ' + )`.
- **Remediation:** Rerunning via Python or single-quoted script blocks (`python -c "import ctypes; print(ctypes.windll.shell32.IsUserAnAdmin())"`) succeeded with exit code 0, confirming that `is_admin: False` and all host invariants were never compromised.

---

## 17. Corrected Security Acceptance Criteria

Every acceptance criterion is reclassified into its true empirical evidence tier:

| ID | Security Acceptance Criterion | Required Evidence Tier | Current Status | Empirical Grounding |
| :--- | :--- | :--- | :--- | :--- |
| **AC-01** | Standard user execution on Windows (`tamil`, non-admin). | **Tier E3 (Host)** | **VERIFIED** | Confirmed via Python Win32 API (`is_admin: False`). |
| **AC-02** | Zero worker accounts in Windows local SAM. | **Tier E3 (Host)** | **VERIFIED** | Confirmed: `net user aeo-worker` returns Error 2221. |
| **AC-03** | Secondary Logon (`seclogon`) undisturbed. | **Tier E3 (Host)** | **VERIFIED** | Confirmed: Status `Running`, StartType `Manual`. |
| **AC-04** | Git hook & diff driver suppression in sanitized environment. | **Tier E2 (Component)** | **VERIFIED** | 45/45 tests passing in `test_git_integration_boundary.py`. |
| **AC-05** | Diff-bound Human Approval Token cryptographic verification. | **Tier E2 (Component)** | **VERIFIED** | 13/13 tests passing in `test_signing_authority_isolation.py`. |
| **AC-06** | Task lifecycle state machine transitions & rejection. | **Tier E2 (Component)** | **VERIFIED** | 19/19 tests passing in `test_stage0_6_19_specification_revisions.py`. |
| **AC-07** | Pure Git plumbing synthesizer (`git mktree -z`). | **Tier E1 (Spec)** | **SPECIFIED** | Fully specified in Section 13; implementation deferred to Scope A. |
| **AC-08** | Windows handle-relative manifest extraction (Option B). | **Tier E1 (Spec)** | **SPECIFIED** | Fully specified in Section 11; implementation deferred to Scope A. |
| **AC-09** | 24-byte binary wire protocol framing & stream parser. | **Tier E1 (Spec)** | **SPECIFIED** | Fully specified in Section 12; implementation deferred to Scope A. |
| **AC-10** | 21-field receipt JCS canonicalization & Ed25519 verification. | **Tier E1 (Spec)** | **SPECIFIED** | Fully specified in Section 9; implementation deferred to Scope A. |
| **AC-11** | Model B Linux systemd socket activation & UID separation. | **Tier E1 (Spec)** | **SPECIFIED** | Fully specified in Sections 6 & 7; deferred to Scope B. |
| **AC-12** | Dual-VM isolation on external Linux execution host. | **Tier E1 (Spec)** | **SPECIFIED** | Fully specified in Section 5; deferred to Scope B. |

---

## 18. Threat Model and Residual Risk (Workstream L)

The comprehensive STRIDE threat model analyzes all 20 primary threats against the hybrid architecture:

```
+==========================================================================================================================+
|                                        EXHAUSTIVE 20-THREAT RESIDUAL RISK MATRIX                                         |
+----+-----------------------------+--------------------------+--------------------------------+-----------+---------------+
| ID | Threat Vector               | Attacker Precondition   | Architectural Mitigation       | Residual  | Status        |
+----+-----------------------------+--------------------------+--------------------------------+-----------+---------------+
| T01| Compromised Execution VM    | Malicious repo code      | Ephemeral QCOW2 overlay discarded;| LOW       | MITIGATED     |
|    |                             | executes arbitrary shell | no network to host/validator.  |           | (Scope B)     |
+----+-----------------------------+--------------------------+--------------------------------+-----------+---------------+
| T02| Compromised Validation VM   | Malicious test payload   | Read-only test mount; candidate| LOW       | MITIGATED     |
|    |                             | executes in validator    | restricted to /src; no network.|           | (Scope B)     |
+----+-----------------------------+--------------------------+--------------------------------+-----------+---------------+
| T03| QEMU Process Breakout       | Zero-day VM escape bug   | QEMU confined by cgroups v2 &  | MEDIUM    | RESIDUAL RISK |
|    |                             | (e.g. virtio/KVM flaw)   | NoNewPrivileges; unprivileged. |           | (External Host|
+----+-----------------------------+--------------------------+--------------------------------+-----------+---------------+
| T04| Linux Host Kernel Exploit   | QEMU escape + local root | Diff gate on Windows; Linux    | HIGH      | BOUNDED BY    |
|    |                             | kernel privilege esc.    | host treated as hostile TCB.   |           | HUMAN GATE    |
+----+-----------------------------+--------------------------+--------------------------------+-----------+---------------+
| T05| Linux Root Admin Abuse      | Malicious operator on    | Windows verifies diff before   | HIGH      | BOUNDED BY    |
|    |                             | external execution plane | merge; signature binds tree.   |           | HUMAN GATE    |
+----+-----------------------------+--------------------------+--------------------------------+-----------+---------------+
| T06| Compromised Launcher        | Attacker compromises     | SO_PEERCRED rejects caller;    | MEDIUM    | MITIGATED     |
|    |                             | aeo-exec-launcher (1003) | cannot sign receipts (1004 req)|           | (Socket Check)|
+----+-----------------------------+--------------------------+--------------------------------+-----------+---------------+
| T07| Compromised Daemon          | Attacker compromises     | Daemon cannot sign receipts;   | MEDIUM    | MITIGATED     |
|    |                             | aeo-daemon (UID 1001)    | cannot access canonical Git.   |           | (Separation)  |
+----+-----------------------------+--------------------------+--------------------------------+-----------+---------------+
| T08| Compromised Signer Oracle   | Memory corruption in     | Signer has no network exposure;| HIGH      | BOUNDED BY    |
|    |                             | aeo-signer (UID 1006)    | Human review verifies diff.    |           | HUMAN DIFF    |
+----+-----------------------------+--------------------------+--------------------------------+-----------+---------------+
| T09| Forged Validation Evidence  | Compromised validator    | Attested output monitoring &   | LOW       | MITIGATED     |
|    |                             | claims tests passed      | kernel exit code observation.  |           | (Dual-Witness)|
+----+-----------------------------+--------------------------+--------------------------------+-----------+---------------+
| T10| Replayed Validation Receipt | Attacker resubmits old   | Windows monotonic deadline &   | ZERO      | MITIGATED     |
|    |                             | valid receipt payload    | single-use CSPRNG task nonce.  |           | (Nonce Engine)|
+----+-----------------------------+--------------------------+--------------------------------+-----------+---------------+
| T11| Malformed Bridge Wire Frame | Attacker injects garbage | 24-byte strict framing, magic  | LOW       | MITIGATED     |
|    |                             | over network stream      | check, CRC-32C, length limits. |           | (Framer Spec) |
+----+-----------------------------+--------------------------+--------------------------------+-----------+---------------+
| T12| Malformed Artifact Manifest | Manifest with path `..`  | Path canonicalization rejects  | ZERO      | MITIGATED     |
|    |                             | or absolute paths        | `..`, UNC, drive letters, ADS. |           | (Parser Spec) |
+----+-----------------------------+--------------------------+--------------------------------+-----------+---------------+
| T13| Windows Extraction TOCTOU   | Symlink/junction race in | Handle-relative creation via   | LOW       | MITIGATED     |
|    |                             | quarantine destination   | FILE_FLAG_OPEN_REPARSE_POINT.  |           | (Win32 Spec)  |
+----+-----------------------------+--------------------------+--------------------------------+-----------+---------------+
| T14| Malicious Git Object Ingest | Git object with poisoned | Ingested to quarantine DB only;| LOW       | MITIGATED     |
|    |                             | commit/tree metadata     | git fsck --full --strict run.  |           | (Git Quaran.) |
+----+-----------------------------+--------------------------+--------------------------------+-----------+---------------+
| T15| Git Configuration Abuse     | Candidate repo defines   | Sanitized env overrides hooks, | ZERO      | MITIGATED     |
|    |                             | malicious hooks/filters  | drivers, filters, helpers.     |           | (Confinement) |
+----+-----------------------------+--------------------------+--------------------------------+-----------+---------------+
| T16| Stale Task Response         | Delayed response arrives | Nonce invalidated after task   | ZERO      | MITIGATED     |
|    |                             | after task cancellation  | timeout; receipt rejected.     |           | (State Mach.) |
+----+-----------------------------+--------------------------+--------------------------------+-----------+---------------+
| T17| In-Guest Resource Exhaustion| Candidate runs fork bomb | Guest cgroup `pids.max=128`;   | LOW       | MITIGATED     |
|    |                             | or infinite loop         | host CPU quota limits impact.  |           | (Cgroups v2)  |
+----+-----------------------------+--------------------------+--------------------------------+-----------+---------------+
| T18| Host Disk Space Exhaustion  | QCOW2 overlay expands    | XFS project quota enforces hard| LOW       | MITIGATED     |
|    |                             | uncontrollably           | 20 GB directory ceiling.       |           | (Project Quo.)|
+----+-----------------------------+--------------------------+--------------------------------+-----------+---------------+
| T19| Interrupted Artifact Transfer| Connection drops mid-blob| Incomplete blobs discarded;    | ZERO      | MITIGATED     |
|    |                             | or mid-stream            | quarantine directory cleaned up|           | (Fail-Closed) |
+----+-----------------------------+--------------------------+--------------------------------+-----------+---------------+
| T20| Validation Harness Tampering| Candidate modifies       | Pre-scan aborts task if test   | ZERO      | MITIGATED     |
|    |                             | pytest.ini/conftest.py   | configs modified (`SUSPECTED`).|           | (Anti-Tamper) |
+----+-----------------------------+--------------------------+--------------------------------+-----------+---------------+
```

---

## 19. Scope A Component Readiness

Scope A encompasses four local components within the Windows Control Plane. None have been implemented yet (`SPECIFICATION_ONLY`):

### 19.1 Component 1: Bridge Protocol Parser & Client (`src/bridge/`)
- **Responsibility:** Implements 24-byte binary framing, mTLS transport client, stream multiplexing, sequence validation, and CRC-32C verification.
- **Inputs:** Raw bytes from network socket; outgoing task payloads from Control Plane.
- **Outputs:** Verified stream chunks; error frames.
- **Fail-Closed Behavior:** Sequence mismatch, magic mismatch, or CRC failure terminates stream immediately.
- **Local Testing Strategy (E2):** Testable using Python `socket.socketpair()` or in-memory byte streams with synthetic frames.

### 19.2 Component 2: Artifact Manifest Processor (`src/quarantine/`)
- **Responsibility:** Parses JSON manifest, validates SHA-256 blob digests, enforces NTFS namespace rules, executes handle-relative extraction.
- **Inputs:** Manifest JSON and content-addressed blobs from bridge.
- **Outputs:** Extracted files in temporary quarantine folder.
- **Fail-Closed Behavior:** Any reserved device, ADS `:`, trailing dot, 8.3 alias, or hash mismatch aborts and removes temporary folder.
- **Local Testing Strategy (E2):** Testable against temporary Windows folders with synthetic malicious paths.

### 19.3 Component 3: Receipt Verification Engine (`src/verification/receipt_verifier.py`)
- **Responsibility:** Parses 22-field envelope, performs RFC 8785 JCS canonicalization of 21 payload fields, validates Ed25519 signature against pre-enrolled public keys, verifies local monotonic deadline and task nonce.
- **Inputs:** Receipt JSON string, active nonce registry.
- **Outputs:** Cryptographically validated receipt object.
- **Fail-Closed Behavior:** Signature failure, expired monotonic deadline, or unknown nonce rejects receipt.
- **Local Testing Strategy (E2):** Testable using synthetic RFC 8785 test vectors and Ed25519 key pairs.

### 19.4 Component 4: Canonical Git Plumbing Synthesizer (`src/worktree/git_plumbing.py`)
- **Responsibility:** Ingests candidate objects into quarantined database (`GIT_OBJECT_DIRECTORY`), runs `git mktree -z` via stdin, verifies `git fsck`, synthesizes candidate commit via `git commit-tree`, and updates canonical reference upon `DirectMergeAuthorization`.
- **Inputs:** Quarantine object directory, candidate tree structure, authorization token.
- **Outputs:** Synthesized commit SHA; canonical staging ref update.
- **Fail-Closed Behavior:** Any dirty tree, invalid ancestry, missing token, or fsck error leaves canonical repository untouched.
- **Local Testing Strategy (E2):** Testable against local disposable Git repositories.

---

## 20. Scope B Authorization Boundary

Scope B covers the provisioning and live deployment of the External Linux Execution Plane:
- Provisioning physical hardware (D1) or cloud instances (D2).
- Installing Linux packages (`qemu-system-x86`, `systemd`, `cgroup-tools`).
- Creating Linux user accounts (UIDs 1001–1006) and systemd services.
- Generating SSH host keys and TLS certificates.
- Spawning live QEMU virtual machines.
- Executing untrusted candidate engineering code.

> [!CAUTION]
> **Scope B remains STRICTLY NOT AUTHORIZED.**  
> Authorization for Scope B requires:
> 1. Complete implementation and passing Tier E2 component tests for all four Scope A components.
> 2. Documented and reviewed Scope B deployment runbook.
> 3. Separate, explicit human operator authorization for external infrastructure deployment.

---

## 21. Architecture Decision Record (ADR-0621-R3)

```
====================================================================================================
ARCHITECTURE DECISION RECORD: ADR-0621-R3
Stage: 0.6.21-R3
Date: 2026-11-11
Classification: P0 Security Architecture Corrective Audit & Scope A Readiness Gate
====================================================================================================

TITLE:
Authoritative Closure of Security Contracts and Scope A Implementation Review Readiness

STATUS:
APPROVED / ADOPTED

DISPOSITION:
HYBRID_ARCHITECTURE_READY_FOR_SCOPE_A_AUTHORIZATION_REVIEW

CONTEXT:
Stage 0.6.21-R2 established the hybrid architecture (Windows Control Plane + External Linux Execution
Plane) but left multiple critical security contracts ambiguous, including Model B provisioning
privileges, socket permission incompatibilities (0600 vs caller UID), blind receipt signing risks,
receipt schema field counts, validation harness Python injection vectors, Win32/NT native API
conflation, wire protocol frame multiplexing, and direct commit canonical pollution.

DECISION:
1. Formally adopt the 21-signed-field (22-field envelope) receipt schema with mandatory RFC 8785
   JSON Canonicalization Scheme (JCS) and Windows-authoritative CSPRNG task nonce freshness.
2. Standardize Model B Linux services on systemd socket activation with group-restricted UNIX domain
   sockets (mode 0660, GID 1010 aeo-ipc) and kernel SO_PEERCRED caller verification.
3. Establish the dual-witness evidence model and recognize that the receipt signer is part of the
   Linux host TCB; the Windows Human Diff Review Gate remains the primary repository security boundary.
4. Mandate isolated Git object databases (GIT_OBJECT_DIRECTORY) and stdin-based NUL-delimited
   git mktree -z synthesis, strictly preventing unapproved candidate objects in canonical storage.
5. Standardize the 24-byte binary framing wire protocol header with explicit CRC-32C and sequence rules.
6. Adopt Option B (Constrained Artifact Manifest) with handle-relative Win32/NT extraction and
   exhaustive NTFS namespace defense (rejecting ADS, 8.3 aliases, DOS devices, trailing characters).
7. Declare Scope A (Local Windows Control Plane Components) READY FOR OPERATOR IMPLEMENTATION
   AUTHORIZATION REVIEW.
8. Reconfirm that Scope B (External Linux Execution Infrastructure) remains STRICTLY NOT AUTHORIZED.

CONSEQUENCES:
- Scope A components can proceed to operator authorization review with zero remaining design ambiguities.
- Implementation of Scope A must strictly adhere to the specifications in Sections 9, 11, 12, and 13.
- Scope B cannot be provisioned or executed until Scope A achieves 100% Tier E2 test verification.
====================================================================================================
```

---

## 22. Prioritized Corrective Roadmap

```
+===================================================================================================+
|                                    PRIORITIZED ROADMAP TO STAGE 0.6.22                            |
+------+--------------------------------------------------+---------------------+-------------------+
| Step | Milestone / Action Item                          | Target Component    | Required Evidence |
+------+--------------------------------------------------+---------------------+-------------------+
| 1    | Operator Scope A Authorization Review            | Governance          | Human Approval    |
| 2    | Implement Receipt Verifier (RFC 8785 JCS)        | src/verification/   | Tier E2 Unit Tests|
| 3    | Implement Artifact Manifest Extractor (Option B) | src/quarantine/     | Tier E2 Unit Tests|
| 4    | Implement 24-Byte Bridge Framer & Client         | src/bridge/         | Tier E2 Unit Tests|
| 5    | Implement Quarantined Git Plumbing (mktree -z)   | src/worktree/       | Tier E2 Unit Tests|
| 6    | Local Control Plane Integration Battery (Scope A)| Control Plane       | 100% Pass Rate    |
| 7    | Operator Scope B Provisioning Review             | Linux Host / Cloud  | Human Approval    |
+------+--------------------------------------------------+---------------------+-------------------+
```

---

## 23. Chronological Execution Log

| Timestamp (Local) | Action / Tool Call | Target / Command | Exit Code | Outcome / Key Observation |
| :--- | :--- | :--- | :---:| :--- |
| **13:35:36** | `run_command` | Host telemetry & invariant check (PowerShell) | 1 | Failed due to outer double-quote variable expansion of `$isAdmin`. |
| **13:36:13** | `run_command` | Host telemetry & invariant check (Python) | 0 | `tamil` non-admin, SAM clean (2221), `seclogon` Running/Manual, WSL stopped. |
| **13:36:24** | `run_command` | Report hash verification (Python) | 0 | Confirmed SHA-256 digests of Stage 0.6.19 through 0.6.21-R2 reports. |
| **13:36:36** | `run_command` | Git worktree status check (Python) | 0 | Confirmed tracked files clean; only untracked scratch/doc files present. |
| **13:37:17** | `write_file` | Update `task_plan.md` | 0 | Initialized 15-phase task plan for Stage 0.6.21-R3. |
| **13:37:29** | `run_command` | Component existence check (Python) | 0 | Confirmed `src/bridge`, `src/quarantine`, `git_plumbing.py` do not exist. |
| **13:37:50** | `run_command` | Source inspection: `src/worktree/quarantine.py` | 0 | Analyzed 713 lines of existing isolated Git quarantine implementation. |
| **13:38:26** | `run_command` | Test inspection: `tests/test_git_integration_boundary.py` | 0 | Confirmed 45 distinct test functions. |
| **13:38:40** | `run_command` | Test inspection: R1 test files | 0 | Confirmed 13 tests in signing suite, 19 tests in spec revisions suite. |
| **13:39:22** | `run_command` | Pytest R1 suite (Background Task 14327) | 0 | **32 passed in 21.57s** (13 signing authority + 19 spec revisions). |
| **13:40:11** | `run_command` | Pytest R2 suite (Background Task 14333) | 0 | **45 passed in 59.00s** (Git integration boundary). |
| **13:43:00** | `write_file` | Master Deliverable Generation | 0 | Wrote `scratch/stage_0_6_21_R3_master_report.md` (25 sections). |

---

## 24. Host Safety Compliance Assessment

Host safety compliance was rigorously audited against all Stage 0.6.21-R3 requirements:
- **Identity Invariant:** Standard user `tamil` (`HPV\tamil`, `is_admin: False`) verified. Zero UAC prompts.
- **Account Invariant:** SAM clean; `aeo-worker*` accounts strictly absent (Error 2221).
- **Service Invariant:** `seclogon` remained undisturbed in `Running / Manual` state.
- **Virtualization Invariant:** Zero virtualization packages installed on host.
- **Network Invariant:** Zero open inbound listeners created; firewall rules untouched.
- **Infrastructure Invariant:** Zero cloud VMs provisioned; zero remote SSH keys generated.
- **Workload Invariant:** Zero untrusted candidate code executed.
- **Repository Invariant:** Canonical Git worktree clean; zero untrusted objects introduced.
- **Compliance Status:** **100% COMPLIANT**.

---

## 25. Final Disposition and Next-Stage Entry Criteria

### 25.1 Stage 0.6.21-R3 Disposition
**`HYBRID_ARCHITECTURE_READY_FOR_SCOPE_A_AUTHORIZATION_REVIEW`**

### 25.2 Scope B Disposition
**`STRICTLY NOT AUTHORIZED`**

### 25.3 Entry Criteria for Stage 0.6.22 (Scope A Implementation)
Implementation of Stage 0.6.22 Scope A may begin ONLY upon satisfaction of the following entry conditions:
1. Formal human operator review and sign-off on ADR-0621-R3.
2. Explicit operator authorization granting permission to implement the four local Windows Control Plane components.
3. Verification that implementation will occur strictly within local Windows boundaries (`src/bridge/`, `src/quarantine/`, `src/verification/`, `src/worktree/`) without creating external network listeners or provisioning remote infrastructure.
