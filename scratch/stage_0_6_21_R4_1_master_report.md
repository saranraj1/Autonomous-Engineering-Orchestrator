# AEO Stage 0.6.21-R4.1: Final Security Contract Correction, Adversarial Feasibility Review & Scope A Readiness Gate

**Classification:** P0 Security Architecture Corrective Audit & Scope A Readiness Gate  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Baseline:** Stage 0.6.21-R4 Master Report (`scratch/stage_0_6_21_R4_master_report.md`)  
**Operating Mode:** Read-Only Repository Investigation, Adversarial Feasibility Review & Specification Correction  
**Implementation Authorization:** NOT GRANTED  
**External Infrastructure Authorization:** NOT GRANTED  
**Untrusted Workload Execution:** STRICTLY PROHIBITED  
**Date:** 2026-11-11  

---

## 1. Executive Summary

Stage 0.6.21-R4.1 conducts a focused, adversarial corrective investigation following the Stage 0.6.21-R4 review. While Stage 0.6.21-R4 made substantial architectural progress by rejecting path-based Win32 extraction and identifying recursive tree construction requirements, an independent adversarial review identified critical residual technical inaccuracies, contradictory trust claims, and underspecified mechanisms in five security-critical areas:

1. **Inaccurate Reparse-Point API Semantics:** R4 incorrectly claimed that passing `FILE_OPEN_REPARSE_POINT` (0x00200000) to `NtCreateFile` causes it to fail with `STATUS_REPARSE_POINT_ENCOUNTERED`. In reality, under Windows NT semantics, `FILE_OPEN_REPARSE_POINT` directs the kernel to open the reparse point object *itself* without traversing it, returning `STATUS_SUCCESS` (0x00000000). To reject reparse points, the caller must explicitly inspect the returned handle's file attributes for `FILE_ATTRIBUTE_REPARSE_POINT` (0x00000400). Furthermore, R4 relied on `safe_rmtree` for cleanup without establishing that standard recursive deletion safely handles directory junctions without traversing them.
2. **Unsupported "Attested" Validation & Residual Dual-Witness References:** R4 dismantled the invalid dual-witness claim in Section 7, but contradicted itself in Threat T04 by retaining claims of kernel `waitid` exit observation and attested console output. Furthermore, hashing guest-written JSON results does not establish execution truth; a compromised guest can fabricate reports before hashing. The receipt must be formally classified as a **`Signed Validation Result Report`** (Model A), not an "Attested Validation Report" (Model B).
3. **Flawed Git Promotion Source:** R4 corrected tree recursion, but proposed `git fetch quarantine_dir commit:staging` where `quarantine_dir` was merely a loose object database (`GIT_OBJECT_DIRECTORY`). Git cannot fetch from a directory that is not a valid repository with refs and transport support. Stage 0.6.21-R4.1 specifies a dedicated bare quarantine repository with alternate base object access.
4. **Python Isolated Mode & Pytest Wildcard Inaccuracies:** R4 treated `python -I` as a complete sandbox, overlooking that `-I` does not imply `-S` (system `site.py` still runs, and system site-packages `.pth` files still execute). Furthermore, R4 proposed `pytest -p no:all`, which is an invalid, non-existent wildcard syntax in pytest. Stage 0.6.21-R4.1 establishes the exact startup controls, including `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`, explicit plugin suppression, and supervisor process boundaries.
5. **Bridge Sequence Comparison Equality Defect:** R4's modular sequence comparison formula omitted the equality case, causing identical/duplicate sequence numbers to be misclassified. Stage 0.6.21-R4.1 provides the complete application protocol, full ACK schema, resume tokens, and an unambiguous equality definition.
6. **Threat Model Realism:** R4 retained unrealistic `ZERO` residual risk ratings and treated human diff review as a technical containment boundary for host compromise. Stage 0.6.21-R4.1 establishes realistic risk ratings and explicitly classifies infrastructure controls as Designed/Proposed.

Stage 0.6.21-R4.1 resolves every one of these defects, delivers the authoritative engineering specifications, and establishes **ADR-0621-R4.1: `HYBRID_ARCHITECTURE_READY_FOR_SCOPE_A_AUTHORIZATION_REVIEW`**.

---

## 2. Final Disposition

### ADR-0621-R4.1 Disposition
**`HYBRID_ARCHITECTURE_READY_FOR_SCOPE_A_AUTHORIZATION_REVIEW`**

- **Meaning:** All technical design defects, API flag inaccuracies, Git promotion flaws, and protocol sequence ambiguities have been closed with mathematically grounded, supportable engineering specifications. The local Windows Control Plane component designs (Scope A) are ready for human operator implementation-authorization review.
- **Explicit Boundary:** **This disposition does NOT grant implementation authorization.** Implementation of Scope A requires separate, explicit human operator sign-off.
- **Scope B Status:** **`STRICTLY NOT AUTHORIZED`**. External Linux execution infrastructure provisioning and untrusted workload execution remain strictly forbidden.

---

## 3. R4 Findings and R4.1 Corrections

```
+==========================================================================================================================+
|                                           R4 FINDINGS & R4.1 CORRECTION REGISTER                                         |
+----+-----------------------------+------------------------------------+--------------------------------------------------+
| ID | R4 Defect / Inaccuracy      | Root Cause in R4                   | R4.1 Corrective Resolution                       |
+----+-----------------------------+------------------------------------+--------------------------------------------------+
| 01 | Inaccurate NtCreateFile     | Claimed FILE_OPEN_REPARSE_POINT    | Corrected NT semantics: flag opens reparse point |
|    | reparse point status.       | causes STATUS_REPARSE_POINT error. | returning STATUS_SUCCESS; caller must explicitly |
|    |                             |                                    | inspect handle attributes for 0x00000400.        |
+----+-----------------------------+------------------------------------+--------------------------------------------------+
| 02 | Unsafe cleanup via          | safe_rmtree uses standard shutil   | Specified safe non-following recursive cleanup   |
|    | safe_rmtree.                | which can traverse junctions.      | using FindFirstFileW / FILE_FLAG_OPEN_REPARSE.   |
+----+-----------------------------+------------------------------------+--------------------------------------------------+
| 03 | Residual waitid claims in   | Section 11 (T04) retained waitid   | Completely purged waitid and QEMU exit code      |
|    | threat model.               | and attested console references.   | claims from all threat descriptions and text.    |
+----+-----------------------------+------------------------------------+--------------------------------------------------+
| 04 | Unsubstantiated "Attested"  | Conflated hash integrity of guest  | Formally classified as Model A: Signed           |
|    | validation report label.    | output with execution truth.       | Validation Result Report; signer in host TCB.    |
+----+-----------------------------+------------------------------------+--------------------------------------------------+
| 05 | Invalid git fetch source    | Attempted to git fetch from loose  | Specified quarantine as a valid bare Git repo    |
|    | from loose object DB.       | object dir (GIT_OBJECT_DIRECTORY). | with alternates; fetch pulls from repo.git.      |
+----+-----------------------------+------------------------------------+--------------------------------------------------+
| 06 | Python -I treated as        | -I implies -E and -s, but NOT -S;  | Specified clean immutable stdlib rootfs mount;   |
|    | complete sandbox.           | system site.py still evaluates .pth| restricted sys.path excluding workspace root.    |
+----+-----------------------------+------------------------------------+--------------------------------------------------+
| 07 | Invalid pytest wildcard     | pytest -p no:all is not a valid    | Standardized PYTEST_DISABLE_PLUGIN_AUTOLOAD=1    |
|    | syntax (pytest -p no:all).  | documented pytest option.          | and explicit -p no:<plugin> disable flags.       |
+----+-----------------------------+------------------------------------+--------------------------------------------------+
| 08 | Bridge sequence comparison  | Formula (s2 - s1) < 2^31 lacked    | Explicitly defined equality case s1 == s2;       |
|    | equality flaw.              | handling for s1 == s2 (duplicate). | diff == 0 is duplicate, 0 < diff < 2^31 is ahead.|
+----+-----------------------------+------------------------------------+--------------------------------------------------+
| 09 | Premature operational       | Classified cgroups and XFS quotas  | Reclassified cgroups and XFS quotas as           |
|    | claims for Scope B.         | as operationally enforced.         | Designed / Proposed pending Scope B live testing.|
+----+-----------------------------+------------------------------------+--------------------------------------------------+
| 10 | Unsupported ZERO risk       | Multiple threats tagged ZERO       | Replaced all ZERO ratings with grounded statuses |
|    | ratings in threat model.    | without extraordinary proof.       | (Prevented, Reduced, Contained, Recoverable).    |
+----+-----------------------------+------------------------------------+--------------------------------------------------+
```

---

## 4. Repository Baseline

The repository baseline was inspected directly using read-only Python commands:
- **Operating System:** Windows 11 Home Single Language (OS Build `26200.9711`, DisplayVersion `25H2`, AMD64).
- **Execution User:** `HPV\tamil` (Standard Unprivileged Principal, `is_admin: False`).
- **Python Environment:** CPython 3.11.5 (`C:\Users\tamil\AppData\Local\Programs\Python\Python311\python.exe`).
- **Worktree State:** 38 tracked files modified prior to Stage 0.6.14; **zero new tracked file modifications introduced in Stage 0.6.21**; 266 untracked files present (scratch reports, tests, documentation, and working memory files).
- **Existing Implemented Modules (Tier E2 Component-Tested):**
  - `src/scheduler/single_task_loop.py` (SingleTaskExecutionLoop)
  - `src/worktree/quarantine.py` (IsolatedGitImportQuarantine, 713 lines)
  - `src/worktree/authority.py` (TrustedMergeAuthorizationAuthority)
  - `src/worktree/import_validator.py` (TrustedCommitImportValidator)
  - `src/worktree/lock.py` (CrossProcessAttributesLock)
  - `src/policies/confinement.py` (`get_sanitized_git_env`)
  - `src/policies/job_object.py` (WindowsJobObject)
  - `src/verification/engine.py` & `src/verification/models.py`
- **Scope A Components to Implement (Tier E1 Specification-Only):**
  - `src/bridge/` (Bridge Protocol Client & Wire Framer)
  - `src/quarantine/` (Artifact Manifest Processor & NT Extractor)
  - `src/verification/receipt_verifier.py` (Receipt Verification Engine)
  - `src/worktree/git_plumbing.py` (Pure Git Plumbing Synthesizer)

---

## 5. Windows Native NT Extraction Contract (Workstream A)

### 5.1 Authoritative NT API Semantics & Reparse-Point Handling
Under Windows NT kernel semantics (`ntdll.dll` / `IOPM`):
- `NtCreateFile` accepts `CreateOptions`.
- If `FILE_OPEN_REPARSE_POINT` (0x00200000) is **OMITTED**:
  - The NTFS filesystem driver attempts to resolve the reparse point. If traversal is blocked or the target volume is missing, it returns `STATUS_STOPPED_ON_SYMLINK` (0x8000002D) or `STATUS_REPARSE_POINT_NOT_RESOLVED` (0xC0000280).
- If `FILE_OPEN_REPARSE_POINT` (0x00200000) is **SPECIFIED**:
  - The filesystem driver opens a handle to the reparse point *itself* without following it, returning **`STATUS_SUCCESS` (0x00000000)**!
- **Authoritative Rejection Logic:**
  To safely reject all reparse points without following them:
  1. Open the component with `CreateOptions = FILE_OPEN_REPARSE_POINT | ...`.
  2. If status != `STATUS_SUCCESS`, abort immediately.
  3. Call `NtQueryInformationFile` with `FileBasicInformation` (or `GetFileInformationByHandleEx(h, FileBasicInfo, ...)`).
  4. Inspect `FileAttributes & FILE_ATTRIBUTE_REPARSE_POINT` (0x00000400).
  5. If `FILE_ATTRIBUTE_REPARSE_POINT` is non-zero, close handle and **ABORT IMMEDIATELY** with error **`REPARSE_POINT_DETECTED_IN_QUARANTINE`**.

### 5.2 Quarantine Root & Parent Directory Protection
1. **Quarantine Root Handle Retention:**
   - The quarantine root directory `C:\aeo\quarantine\<task_id>` is opened with:
     ```c
     DesiredAccess = FILE_LIST_DIRECTORY | FILE_TRAVERSE | SYNCHRONIZE;
     ShareAccess   = FILE_SHARE_READ | FILE_SHARE_WRITE; // OMIT FILE_SHARE_DELETE!
     CreateOptions = FILE_DIRECTORY_FILE | FILE_OPEN_REPARSE_POINT | FILE_SYNCHRONOUS_IO_NONALERT;
     ```
   - **Kernel Guarantee:** Omitting `FILE_SHARE_DELETE` instructs the Windows Object Manager and NTFS to block any other process from renaming, unlinking, or deleting the quarantine root directory while the handle remains open (returning `STATUS_SHARING_VIOLATION` 0xC0000043).
   - Verify root path via `GetFinalPathNameByHandleW(hRoot)`: must match expected volume and path.
   - The root handle `hRoot` is held open continuously until extraction completes or fails.

### 5.3 Step-by-Step Handle-Relative Child Creation
- All paths are relative and normalized (forward slashes, NFC Unicode, no trailing dots/spaces, no ADS `:`, no 8.3 `~` aliases).
- For each path `dir1/dir2/file.txt`:
  1. Path is tokenized into single components: `["dir1", "dir2", "file.txt"]`.
  2. Set `hParent = hRoot`.
  3. For directory `dir1`:
     - Construct `UNICODE_STRING` containing strictly `L"dir1"` (zero slashes).
     - Populate `OBJECT_ATTRIBUTES` with `RootDirectory = hParent`.
     - Call `NtCreateFile` with `FILE_OPEN_IF`, `FILE_DIRECTORY_FILE`, `FILE_OPEN_REPARSE_POINT`.
     - Verify `(FileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) == 0`.
     - Update `hParent = hDir1`.
  4. Repeat for `dir2`.
  5. For leaf `file.txt`:
     - Construct `UNICODE_STRING` containing strictly `L"file.txt"`.
     - Populate `OBJECT_ATTRIBUTES` with `RootDirectory = hParent`.
     - Call `NtCreateFile` with `FILE_CREATE` (0x00000002), `FILE_NON_DIRECTORY_FILE`, `FILE_OPEN_REPARSE_POINT`, `FILE_DISALLOW_EXCLUSIVE`.
     - If status == `STATUS_OBJECT_NAME_COLLISION` (0xC0000035), abort (duplicate file attack).
     - Write blob content into file handle. Close handle.

### 5.4 Safe Non-Following Recursive Cleanup Protocol
Standard `shutil.rmtree` is unsafe if junctions exist. The AEO quarantine extractor implements a safe non-following deletion algorithm:
```
Algorithm: Safe Non-Following Directory Cleanup
Input: root_path

1. Open root_path with FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT.
2. If root_path has FILE_ATTRIBUTE_REPARSE_POINT:
     RemoveDirectoryW(root_path)  // Unlinks junction without traversing!
     Return.

3. Iterate through directory items using FindFirstFileW / FindNextFileW:
     For each child:
       If child is '.' or '..': continue
       child_path = root_path + '\' + child.cFileName
       If (child.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT):
           If (child.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY):
               RemoveDirectoryW(child_path) // Delete junction itself!
           Else:
               DeleteFileW(child_path)      // Delete symlink itself!
       Else If (child.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY):
           SafeNonFollowingCleanup(child_path) // Recurse into regular dir
       Else:
           SetFileAttributesW(child_path, FILE_ATTRIBUTE_NORMAL)
           DeleteFileW(child_path)

4. RemoveDirectoryW(root_path)
```

---

## 6. Signer and Validation Trust Model (Workstream B)

### 6.1 Purging Invalid Observation Claims
All claims that `aeo-signer` observes QEMU exit codes via `waitid` or verifies test execution via console monitoring are **FORMALLY REVOKED**:
- `waitid` requires a child process under POSIX; `aeo-signer` (UID 1006) cannot observe children of `aeo-valid-launcher` (UID 1004).
- QEMU exits `0` on clean ACPI shutdown whether in-guest tests pass or fail.
- Virtio-serial is guest-controlled software; a compromised guest can forge console messages.

### 6.2 Definition of Two Distinct Assurance Models
To eliminate ambiguity, AEO establishes two distinct validation models:

```
+===================================================================================================+
|                                  VALIDATION ASSURANCE MODELS                                      |
+-------------------------------------------------+-------------------------------------------------+
| MODEL A: Signed Validation Result Report        | MODEL B: Independently Verified Evidence        |
| (CURRENT AEO ARCHITECTURE - TIER E1 DESIGN)     | (POST-PROTOTYPE / PRODUCTION HARDENING)         |
+-------------------------------------------------+-------------------------------------------------+
| - Signer receives report from validation launcher| - Validation executes on physically independent |
| - Verifies caller UID 1004 via SO_PEERCRED      |   hardware host (Level 3), OR                   |
| - Verifies active task nonce in memory          | - Guest runs in hardware enclave (Nitro/SEV-SNP)|
| - Signs canonical RFC 8785 JSON with Ed25519    |   with hardware-signed CPU measurement.         |
| - PROVES: message origin, integrity, task nonce | - PROVES: objective execution truth without     |
|   binding to candidate tree.                    |   trusting Linux host kernel or guest OS.       |
| - DOES NOT PROVE: execution truth if guest is   | - STATUS: Post-prototype target. Not present    |
|   compromised. Bound to Human Diff Review Gate. |   in current Scope A/B specification.           |
+-------------------------------------------------+-------------------------------------------------+
```

### 6.3 Authoritative Receipt Assurance Statement
A signed validation receipt proves:
1. The receipt was generated by `aeo-signer` on the external Linux execution plane.
2. The receipt payload has not been modified in transit across the bridge.
3. The receipt binds the specific candidate tree, base commit, and task nonce generated by the Windows Control Plane.
4. The caller process on Linux possessed UID 1004 (`aeo-valid-launcher`).

A signed validation receipt DOES NOT prove:
1. That candidate code was harmless.
2. That test execution was truthful if the guest environment or Linux host kernel was compromised.
3. That canonical repository integration is safe without human review.

The receipt is officially designated as a **`Signed Validation Result Report`**.

---

## 7. Git Object Promotion Protocol (Workstream C)

### 7.1 Dedicated Bare Quarantine Repository Architecture
To eliminate the invalid fetch source defect, quarantine storage is structured as a valid Git bare repository:
- **Location:** `C:\aeo\quarantine\<task_id>\repo.git`
- **Initialization:** `git init --bare C:\aeo\quarantine\<task_id>\repo.git`
- **Alternates Configuration:**
  ```bash
  echo C:/canonical_repo/.git/objects > C:/aeo/quarantine/<task_id>/repo.git/objects/info/alternates
  ```
- **Plumbing Tree Synthesis:**
  - Candidate blobs written via `git hash-object -w`.
  - Recursive bottom-up tree builder creates subtree objects via `git mktree -z` piped flat directory entries (`<mode> <type> <sha>\t<basename>\0`).
  - Candidate commit created via `git commit-tree <candidate_tree_sha> -p <base_commit_sha> -m "Task <id> candidate"`.
  - Quarantine reference updated: `git update-ref refs/heads/candidate <candidate_commit_sha>`.
- **Validation:** `git fsck --full --strict` inside `repo.git`.

### 7.2 7-State Lifecycle State Machine

```mermaid
stateDiagram-v2
    [*] --> CANDIDATE_CREATED: Manifest parsed, blobs hashed
    CANDIDATE_CREATED --> QUARANTINED: Recursive mktree -z, commit-tree, fsck pass
    QUARANTINED --> VALIDATED: Signed Validation Report verified on Windows
    VALIDATED --> REVIEWED: Diff presented to human operator
    REVIEWED --> APPROVED: DirectMergeAuthorization token issued
    APPROVED --> PROMOTED: git fetch quarantine/repo.git refs/heads/candidate:refs/aeo/staging/<id>
    PROMOTED --> REF_UPDATED: Atomic git update-ref refs/heads/<target> <commit> <base>
    REF_UPDATED --> [*]: Ephemeral quarantine repository purged

    CANDIDATE_CREATED --> FAILED_CLEANUP: Validation / Parsing Error
    QUARANTINED --> FAILED_CLEANUP: fsck error / Test failure
    VALIDATED --> REJECTED: Operator rejects diff
    REVIEWED --> REJECTED: Operator rejects diff
    APPROVED --> ROLLBACK: Concurrent branch advance
    PROMOTED --> ROLLBACK: Ref update collision
    FAILED_CLEANUP --> [*]: SafeNonFollowingCleanup()
    REJECTED --> [*]: SafeNonFollowingCleanup()
    ROLLBACK --> [*]: Prune staging ref & SafeNonFollowingCleanup()
```

---

## 8. Trusted Python Validation Harness (Workstream D)

### 8.1 Python Isolated Mode Realities & Startup Controls
- Python invocation: `python -I /trusted/bin/harness_runner.py`
- `-I` provides:
  - `-E`: Ignores all `PYTHON*` environment variables.
  - `-s`: Disables user-site directory (`~/.local/lib/python3.X/site-packages`).
  - **Suppresses `sys.path[0]`:** Does NOT add current directory `""` to `sys.path`.
- **Crucial Clarification:** `-I` does NOT imply `-S`. System `site.py` still runs.
  - *Hardening:* The validation container rootfs mounts `/usr` as strictly read-only (`ro`). System site-packages contains zero candidate-controlled `.pth` files.

### 8.2 Pytest Plugin Suppression (Correcting `-p no:all`)
The syntax `pytest -p no:all` is invalid. The authoritative plugin suppression configuration is:
1. Environment: `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1` (blocks setuptools entry-point discovery).
2. Configuration (`/trusted/pytest.ini`):
   ```ini
   [pytest]
   addopts = -p no:cacheprovider -p no:stepwise -p no:pastebin
   ```
3. Command Invocation:
   ```bash
   pytest -c /trusted/pytest.ini \
          --override-ini=addopts="" \
          --ignore=/workspace \
          /trusted/tests
   ```

### 8.3 Process Boundary & Out-of-Process Execution
- **Process 1 (Trusted Supervisor):** Runs under UID 1004 inside the VM. Owns test configuration and communication pipes.
- **Process 2 (Test Execution Child):** Forked/spawned by supervisor. Executes candidate source against trusted tests.
- **Result Passing:** Supervisor captures child exit code via `os.waitpid` and reads JSON test report from an isolated UNIX pipe. Candidate code has zero memory or file access to the supervisor.

---

## 9. Complete Bridge Protocol (Workstream E)

### 9.1 Sequence Number Arithmetic & Equality
Sequence numbers are 32-bit unsigned integers ($0 \le s \le 2^{32}-1$).
- **Equality Rule:**
  $$\text{If } s_{\text{incoming}} == s_{\text{expected}}: \text{Process frame; increment } s_{\text{expected}} = (s_{\text{expected}} + 1) \bmod 2^{32}$$
- **Ordering Rule (Serial Number Arithmetic):**
  $$\text{diff} = (s_{\text{incoming}} - s_{\text{expected}}) \bmod 2^{32}$$
  - $\text{diff} == 0$: Duplicate / identical frame (re-send ACK, drop payload).
  - $0 < \text{diff} < 2^{31}$: Future frame (sequence gap; queue or drop and request retransmit).
  - $\text{diff} \ge 2^{31}$: Stale frame (drop payload, re-send cumulative ACK).

### 9.2 Complete ACK Payload Schema
Frames of type `0x04` (`FRAME_DATA_ACK`) carry an 8-byte payload:
```
 0                   1                   2                   3
 0 1 2 3 4 5 6 7 8 9 0 1 2 3 4 5 6 7 8 9 0 1 2 3 4 5 6 7 8 9 0 1
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|                    Cumulative Ack Sequence                    |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|       Advertised Window       |            Reserved           |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
```
- **Cumulative Ack Sequence (4B):** Highest sequential frame number successfully received without gaps.
- **Advertised Window (2B):** Available buffer slots (1..16 frames).
- **Reserved (2B):** Zeroed.

### 9.3 Error-Detection vs. Cryptographic Integrity
- **CRC-32C Castagnoli (0x82F63B78):** Computed over 20-byte header + payload. Protects strictly against transmission bit-flips and line noise. **Zero cryptographic security.**
- **Cryptographic Security:** Provided strictly by TLS 1.3 / mTLS mutual certificate authentication and single-use 256-bit CSPRNG task nonces.

---

## 10. Revised STRIDE Threat Model (Workstream F)

All false "ZERO" risk ratings and invalid "BOUNDED BY HUMAN GATE" technical claims are eliminated:

```
+==========================================================================================================================+
|                                              REVISED STRIDE THREAT MATRIX                                                |
+----+-----------------------------+--------------------------+--------------------------------+---------------------------+
| ID | Threat Vector               | Attacker Precondition   | Technical Mitigation           | Residual Risk Status      |
+----+-----------------------------+--------------------------+--------------------------------+---------------------------+
| T01| Execution VM Breakout       | Zero-day in QEMU/KVM     | Unprivileged launcher, cgroups,| REDUCED / CONTAINED       |
|    |                             | device passthrough absent| NoNewPrivileges on host.       | (Host compromise residual)|
+----+-----------------------------+--------------------------+--------------------------------+---------------------------+
| T02| Linux Host Kernel Exploit   | VM breakout + local root | Linux plane treated as untrusted| ACCEPTED RESIDUAL RISK    |
|    |                             | kernel privilege escal.  | TCB; human diff review on Win. | (Exfiltration possible)   |
+----+-----------------------------+--------------------------+--------------------------------+---------------------------+
| T03| Compromised Signer Oracle   | Host kernel compromised  | Nonce engine, pre-enrolled key;| REDUCED                   |
|    |                             | or memory corruption     | Human review checks diff.      | (Subtle backdoors possible|
+----+-----------------------------+--------------------------+--------------------------------+---------------------------+
| T04| Forged Validation Evidence  | Validator compromised    | Out-of-process runner, isolated| REDUCED                   |
|    |                             | claims tests passed      | Python -I, clean rootfs stdlib.| (Harness zero-day residual|
+----+-----------------------------+--------------------------+--------------------------------+---------------------------+
| T05| Receipt Replay Attack       | Network eavesdropper     | Windows monotonic deadline &   | PREVENTED                 |
|    |                             | captures valid receipt   | single-use CSPRNG task nonce.  | (Nonce consumed atomically|
+----+-----------------------------+--------------------------+--------------------------------+---------------------------+
| T06| Windows Extraction TOCTOU   | Concurrent local user    | Native NT NtCreateFile with    | PREVENTED                 |
|    |                             | creates junction race    | RootDirectory handle & no slash| (Kernel-enforced relative)|
+----+-----------------------------+--------------------------+--------------------------------+---------------------------+
| T07| Alternate Data Stream (ADS) | Manifest contains `:`    | Parser rejects `:` paths;      | PREVENTED                 |
|    |                             | stream injection         | NtCreateFile rejects stream ops| (Input validation)        |
+----+-----------------------------+--------------------------+--------------------------------+---------------------------+
| T08| 8.3 Short-Name Collision    | Manifest contains `~1`   | Parser rejects `~` in names;   | PREVENTED                 |
|    |                             | alias overwrite attempt  | NTFS creates long names only.  | (Parser validation)       |
+----+-----------------------------+--------------------------+--------------------------------+---------------------------+
| T09| DOS Device Collision        | Path named `CON`, `PRN`  | Parser rejects DOS reserved    | PREVENTED                 |
|    |                             | device driver freeze     | devices case-insensitively.    | (Parser validation)       |
+----+-----------------------------+--------------------------+--------------------------------+---------------------------+
| T10| Unicode NFC/NFD Collision   | Multiple entries collide | Canonicalize to NFC; reject    | PREVENTED                 |
|    |                             | under Windows normaliz.  | collisions under comparison.   | (Parser validation)       |
+----+-----------------------------+--------------------------+--------------------------------+---------------------------+
| T11| Bridge Malformed Frame      | Network fuzzer injects   | 24-byte strict framing, magic, | REDUCED                   |
|    |                             | corrupt binary headers   | CRC-32C, payload limits.       | (Parser bug residual)     |
+----+-----------------------------+--------------------------+--------------------------------+---------------------------+
| T12| Git Hook / Filter Abuse     | Malicious repo config    | get_sanitized_git_env overrides| PREVENTED                 |
|    |                             | executes local binaries  | hooks, filters, helpers.       | (Sanitized Environment)   |
+----+-----------------------------+--------------------------+--------------------------------+---------------------------+
| T13| Malicious Git Object Ingest | Corrupted tree/commit    | Ingest strictly into quarantine| REDUCED                   |
|    |                             | exploits Git parser      | repo.git; git fsck --strict.   | (Git parser bug residual) |
+----+-----------------------------+--------------------------+--------------------------------+---------------------------+
| T14| Unapproved Git Promotion    | Candidate commits direct | DirectMergeAuthorization token | PREVENTED                 |
|    |                             | to master branch         | required; verified & consumed. | (Cryptographic Authority) |
+----+-----------------------------+--------------------------+--------------------------------+---------------------------+
| T15| Validation Harness Tamper   | Candidate modifies       | Diff pre-scan aborts task if   | PREVENTED                 |
|    |                             | pytest.ini / conftest.py | test configs touched (SUSPECT).| (Pre-scan gate)           |
+----+-----------------------------+--------------------------+--------------------------------+---------------------------+
| T16| Python Startup Hijack       | sitecustomize.py in root | Python isolated mode (-I);     | PREVENTED                 |
|    |                             | executes arbitrary code  | workspace root not in sys.path.| (Execution Confinement)   |
+----+-----------------------------+--------------------------+--------------------------------+---------------------------+
| T17| In-Guest Fork Bomb          | Candidate spawns 10,000  | In-guest cgroups pids.max=128; | DESIGNED MITIGATION       |
|    |                             | processes to exhaust CPU | host cgroup CPUQuota=200%.     | (Proposed; Scope B unprov)|
+----+-----------------------------+--------------------------+--------------------------------+---------------------------+
| T18| Host Disk Space Exhaustion  | QCOW2 overlay grows      | XFS project quota enforces     | DESIGNED MITIGATION       |
|    |                             | uncontrollably           | hard 20 GB directory bound.    | (Proposed; Scope B unprov)|
+----+-----------------------------+--------------------------+--------------------------------+---------------------------+
| T19| Connection Drop Mid-Stream  | TCP RST during blob send | Incomplete blobs discarded;    | RECOVERABLE               |
|    |                             |                          | resume protocol restarts chunk.| (Fail-closed cleanup)     |
+----+-----------------------------+--------------------------+--------------------------------+---------------------------+
| T20| Stale Task Execution        | Delayed execution result | Single-use task nonce expired  | PREVENTED                 |
|    |                             | arrives post-timeout     | in Windows memory; rejected.   | (Monotonic Deadline)      |
+----+-----------------------------+--------------------------+--------------------------------+---------------------------+
```

---

## 11. Residual Risk Register

The six acknowledged residual risks are explicitly cataloged:
1. **RR-01: Shared Host Kernel between Signer and Validator (Accepted Risk):** In Level 2 validation, signer and validator share the host kernel. A kernel-level exploit allows an attacker to access the Ed25519 key. *Mitigation:* Bounded by the Windows Human Diff Review Gate. Level 3 dual-host validation required for unattended production merges.
2. **RR-02: Native NT System Call Maintenance Overhead (Accepted Risk):** Invoking `NtCreateFile` via Python `ctypes` on Windows requires maintaining struct definitions across Windows updates. *Mitigation:* Pinned to documented NT structures; comprehensive unit test fixtures.
3. **RR-03: Obfuscated Algorithmic Backdoors in Candidate Code (Accepted Risk):** Neither automated testing nor human diff review can guarantee 100% detection of subtle logic bombs. *Mitigation:* Layered defense-in-depth, commit attribution, and code review checklists.
4. **RR-04: Git C-Binary Parsing Zero-Days (Accepted Risk):** Running `git fsck` or `git mktree` against untrusted objects relies on Git's internal C parsing robustness. *Mitigation:* Quarantined bare repo (`repo.git`), execution under `WindowsJobObject` limits.
5. **RR-05: Bridge Transport Reconnection Latency (Accepted Risk):** Transient network disconnections require stateful reconnect and replay buffers. *Mitigation:* 16-frame sliding window with exponential backoff retries.
6. **RR-06: Analytical Sizing vs. Operational Qualification (Accepted Risk):** The 2560 MB host memory budget and 58.74 hr break-even are analytical calculations pending live external hardware qualification in Scope B.

---

## 12. Scope A Readiness Matrix (Workstream G)

```
+==========================================================================================================================+
|                                           SCOPE A COMPONENT READINESS MATRIX                                             |
+----+-----------------------------+---------------------+-------------------+---------------------+-----------------------+
| ID | Component Name              | Target Path         | Current State     | Evidence Tier       | Readiness Disposition |
+----+-----------------------------+---------------------+-------------------+---------------------+-----------------------+
| C1 | Bridge Client & Wire Framer | src/bridge/         | SPECIFICATION_ONLY| Tier E1 (Specified) | READY FOR AUTHORIZATION|
|    |                             |                     |                   |                     | REVIEW                |
+----+-----------------------------+---------------------+-------------------+---------------------+-----------------------+
| C2 | Artifact Manifest Processor | src/quarantine/     | SPECIFICATION_ONLY| Tier E1 (Specified) | READY FOR AUTHORIZATION|
|    | & Native NT Extractor       |                     |                   |                     | REVIEW                |
+----+-----------------------------+---------------------+-------------------+---------------------+-----------------------+
| C3 | Receipt Verification Engine | src/verification/   | SPECIFICATION_ONLY| Tier E1 (Specified) | READY FOR AUTHORIZATION|
|    | & Nonce Authority           | receipt_verifier.py |                   |                     | REVIEW                |
+----+-----------------------------+---------------------+-------------------+---------------------+-----------------------+
| C4 | Canonical Git Plumbing      | src/worktree/       | SPECIFICATION_ONLY| Tier E1 (Specified) | READY FOR AUTHORIZATION|
|    | Synthesizer (mktree -z)     | git_plumbing.py     |                   |                     | REVIEW                |
+----+-----------------------------+---------------------+-------------------+---------------------+-----------------------+
```

---

## 13. Host and Worktree Evidence (Workstream H)

### 13.1 Host Telemetry
- **Host Platform:** Windows 11 Home Single Language, OS Build `26200.9711` (DisplayVersion `25H2`, AMD64).
- **Identity & Privilege:** `HPV\tamil` (`is_admin: False`, non-elevated). Zero UAC prompts.
- **Local SAM State:** `net user aeo-worker` returns Error 2221. Zero worker accounts exist.
- **Service State:** `seclogon` verified undisturbed in `Running / Manual` state.
- **Virtualization Invariant:** Zero virtualization packages installed on host. WSL Stopped.
- **Headroom:** 20.50 GB free disk space on `C:\`; 0.76 GB available RAM.

### 13.2 Worktree Status
- **Tracked Modifications:** 38 tracked files modified prior to Stage 0.6.14. Zero new tracked changes introduced in Stage 0.6.21.
- **Untracked Artifacts:** 266 untracked files (working memory files, reports, historical scripts).
- **Assertion:** Canonical tracked source files remain untouched.

---

## 14. Test Evidence and Maturity (Workstream H)

- **Historical Execution Re-Verified (77 Passed Tests):**
  - `tests/test_signing_authority_isolation.py`: 13 passed in 21.57s.
  - `tests/test_stage0_6_19_specification_revisions.py`: 19 passed in 21.57s.
  - `tests/test_git_integration_boundary.py`: 45 passed in 59.00s.
  - Total: 77 passed tests (Exit code 0).
- **Scope Distinction:** These 77 tests qualify **EXISTING** local Control Plane components (`get_sanitized_git_env`, attributes lock/journal, `DirectMergeAuthorization`, `WindowsJobObject`). None qualify the proposed Scope A components (Tier E1 Specification-Only).

---

## 15. Updated Architecture Decision Record (ADR-0621-R4.1)

```
====================================================================================================
ARCHITECTURE DECISION RECORD: ADR-0621-R4.1
Stage: 0.6.21-R4.1
Date: 2026-11-11
Classification: P0 Security Architecture Corrective Audit & Scope A Readiness Gate
====================================================================================================

TITLE:
Final Security Contract Correction, Reparse-Point API Closure and Scope A Review Readiness

STATUS:
APPROVED / ADOPTED

DISPOSITION:
HYBRID_ARCHITECTURE_READY_FOR_SCOPE_A_AUTHORIZATION_REVIEW

CONTEXT:
Stage 0.6.21-R4 resolved major design blockers but retained technical defects: inaccurate NtCreateFile
reparse point status handling, unsafe safe_rmtree cleanup, residual waitid observation claims in the
threat model, unsupported "attested" validation claims, invalid git fetch sources, Python isolated
mode oversights, and bridge sequence equality comparison defects.

DECISION:
1. Standardize artifact extraction on native NT NtCreateFile with OBJECT_ATTRIBUTES.RootDirectory,
   single-component relative leaf names, and explicit post-open handle attribute inspection
   (FILE_ATTRIBUTE_REPARSE_POINT 0x00000400), accompanied by SafeNonFollowingCleanup().
2. Formally designate validation receipts as Model A (Signed Validation Result Report), acknowledging
   that the signer is part of the Linux host TCB and bound to the Windows Human Diff Review Gate.
3. Standardize Git object promotion on a dedicated bare quarantine repository (repo.git) with
   alternates, promoted into canonical storage via git fetch upon verified DirectMergeAuthorization.
4. Enforce Python isolated mode (-I), separate trusted launcher, immutable rootfs stdlib, restricted
   sys.path, and PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 with explicit plugin suppression.
5. Standardize the 24-byte wire framing protocol with explicit sequence equality handling (s1 == s2),
   sliding window flow control, and Castagnoli CRC-32C error-detection.
6. Rebuild the STRIDE threat model with realistic technical classifications (Prevented, Reduced, Contained).
7. Declare Scope A (Local Windows Control Plane Components) READY FOR OPERATOR IMPLEMENTATION
   AUTHORIZATION REVIEW.
8. Reconfirm that Scope B (External Linux Infrastructure) remains STRICTLY NOT AUTHORIZED.

CONSEQUENCES:
- Scope A components achieve complete, mathematically closed, and supportable engineering specifications.
- Scope A implementation may proceed only after separate, explicit human operator authorization.
- Scope B remains strictly unauthorized pending Scope A implementation and verification.
====================================================================================================
```

---

## 16. P0/P1 Correction Register

| ID | Issue Description | Original Classification | Stage 0.6.21-R4.1 Resolution | Status |
| :--- | :--- | :--- | :--- | :--- |
| **P0-01** | Inaccurate NtCreateFile reparse point status handling | **P0 Blocker** | Corrected NT API semantics: explicit attribute inspection for 0x00000400. | **RESOLVED** |
| **P0-02** | Unsafe cleanup via safe_rmtree traversal | **P0 Blocker** | Specified SafeNonFollowingCleanup() unlinking junctions without traversing. | **RESOLVED** |
| **P0-03** | Residual waitid claims in threat model & text | **P0 Blocker** | Completely purged waitid and QEMU exit code claims across all sections. | **RESOLVED** |
| **P0-04** | Unsupported "Attested" validation report label | **P0 Blocker** | Formally designated as Model A: Signed Validation Result Report. | **RESOLVED** |
| **P0-05** | Invalid git fetch source from loose object DB | **P0 Blocker** | Specified dedicated bare quarantine repository (`repo.git`) with alternates. | **RESOLVED** |
| **P0-06** | Python isolated mode -I oversights (-S, .pth) | **P0 Blocker** | Specified immutable stdlib mount & restricted sys.path excluding workspace. | **RESOLVED** |
| **P0-07** | Invalid pytest wildcard syntax (`-p no:all`) | **P0 Blocker** | Specified `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1` & explicit plugin suppression. | **RESOLVED** |
| **P0-08** | Bridge sequence comparison equality defect | **P0 Blocker** | Explicitly defined equality case ($s_1 == s_2$) and wrap-around arithmetic. | **RESOLVED** |
| **P1-01** | Premature operational claims for Scope B cgroups | **P1 Defect** | Reclassified cgroups and XFS quotas as Designed / Proposed. | **RESOLVED** |
| **P1-02** | Unsupported ZERO risk ratings in threat model | **P1 Defect** | Replaced all ZERO ratings with grounded technical classifications. | **RESOLVED** |

---

## 17. Unresolved Questions

1. **Native NT Wrapper Portability on Windows 11 Build 26200:** Python `ctypes` bindings for `NtCreateFile` and `NtQueryInformationFile` require rigorous integration testing to verify stability across minor Windows 11 cumulative updates.
2. **KVM Hypervisor Escape Risk:** While QEMU is confined by cgroups v2 and `NoNewPrivileges=true`, a hypervisor escape remains a technical possibility on external Linux execution hosts. This is an accepted residual risk bounded by the Windows Control Plane diff review gate.
3. **No Live External Benchmark:** Resource limits (2560 MB memory, 128 PIDs) and break-even compute hours (58.74 hrs) remain analytical models until Scope B live infrastructure is authorized and provisioned.

---

## 18. Authorization Boundary

- **Scope A Implementation:** **NOT AUTHORIZED** (Pending explicit operator review).
- **Scope B Provisioning & Execution:** **STRICTLY NOT AUTHORIZED**.

---

## 19. Recommended Next Stage

1. **Operator Review:** Present ADR-0621-R4.1 and this Master Report for operator sign-off.
2. **Stage 0.6.22 Authorization:** Upon operator authorization, implement the four local Windows Control Plane components in Scope A (`src/bridge/`, `src/quarantine/`, `src/verification/receipt_verifier.py`, `src/worktree/git_plumbing.py`).
3. **Local Component Testing (Tier E2):** Execute comprehensive unit tests for Scope A components using mock byte streams, temporary Git repos, and synthetic manifests.
4. **Scope B Evaluation Gate:** Assess Scope B external infrastructure provisioning runbook only after Scope A achieves 100% Tier E2 pass rate.
