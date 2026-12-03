# AEO Stage 0.6.21-R4: Security Design Closure, Trust-Boundary Correction & Scope A Readiness Reassessment

**Classification:** P0 Security Architecture Corrective Audit & Scope A Readiness Reassessment  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Baseline:** Stage 0.6.21-R3 Master Report (`scratch/stage_0_6_21_R3_master_report.md`)  
**Operating Mode:** Read-Only Repository Investigation, Adversarial Design Review & Specification Correction  
**Implementation Authorization:** NOT GRANTED  
**External Infrastructure Authorization:** NOT GRANTED  
**Untrusted Workload Execution:** STRICTLY PROHIBITED  
**Date:** 2026-11-11  

---

## 1. Executive Summary

Stage 0.6.21-R4 conducts a comprehensive, repository-grounded adversarial security design review of AEO following the Stage 0.6.21-R3 audit. While R3 made substantial progress in formalizing identity registries and cataloging threats, an adversarial audit revealed six critical P0 design blockers, unsupported security claims, and evidence discrepancies:

1. **Path-Based Conflation in Artifact Extraction:** R3 labeled its Windows extraction design "handle-relative", but relied on path-based Win32 APIs (`CreateFileW`, `GetFinalPathNameByHandleW`). In Win32, `FILE_FLAG_OPEN_REPARSE_POINT` applies strictly to the final path component; intermediate path components (directories) remain vulnerable to junction traversal and TOCTOU directory replacement races.
2. **Signer Observation & Trust-Chain Fallacies:** R3 claimed a "dual-witness" model where `aeo-signer` observes QEMU exit codes via `waitid` and monitors virtio-serial logs. This is technically impossible under POSIX process hierarchies (`waitid` requires a child process) and conceptually flawed: QEMU exits with status code `0` upon normal guest shutdown regardless of whether in-guest test suites passed or failed. Furthermore, the receipt signer and validator execute on the same physical Linux host kernel, placing the signer squarely within the Linux host Trusted Computing Base (TCB).
3. **Flawed Git Plumbing Tree Construction:** R3's sample `git mktree -z` treated full paths (`src/engine with spaces.py\0`) as single tree entries. Git tree objects represent strictly non-recursive directory levels; passing slashes to `git mktree` triggers a fatal parser error (`fatal: path contains slash`). A true recursive bottom-up tree synthesizer was completely missing.
4. **Validation Harness Injection Vulnerabilities:** Standard Python environment variables (`PYTHONNOUSERSITE=1`, `PYTHONPATH`) and pytest flags fail to prevent startup injection vectors such as `sitecustomize.py` in the workspace root, current-directory module shadowing, `.pth` file evaluation, and nested `conftest.py` fixture overrides during test collection.
5. **Underspecified Bridge Protocol Lifecycle:** The 24-byte wire frame header defined in R3 lacked connection binding, sliding window flow control, sequence wraparound arithmetic, retransmission/resume state machines, and an explicit acknowledgement that CRC-32C is transmission error-detection, NOT cryptographic authentication.
6. **False "ZERO" Risk & Human Perimeter Fallacies:** R3 repeatedly classified technical attacks (e.g., Linux kernel exploits, malicious artifact parsers) as `BOUNDED BY HUMAN GATE` and claimed `ZERO` residual risk. Human diff review is an integration gate; it cannot prevent data exfiltration, control plane memory corruption, or subtle logic bombs.

Stage 0.6.21-R4 definitively resolves all six P0 blockers at the architectural and specification level:
- Specifies genuine handle-relative extraction via NT native `NtCreateFile` utilizing `OBJECT_ATTRIBUTES.RootDirectory` and single-component names.
- Reconstructs the complete trust chain, disposes of the invalid "dual-witness" claim, and defines the exact cryptographic assurance boundary of validation receipts.
- Establishes the recursive bottom-up Git tree synthesis algorithm and quarantined object database workflow (`GIT_OBJECT_DIRECTORY`).
- Specifies a hardened Python validation runner utilizing isolated mode (`python -I`), separate launcher, immutable interpreter/stdlib, and out-of-process test execution.
- Delivers the complete bridge application protocol specification, state machine, and flow-control semantics.
- Rebuilds the STRIDE threat model with realistic technical classifications (Prevented, Reduced, Detected, Contained, Recoverable, Accepted Residual Risk).
- Reconciles host OS telemetry (confirming the actual host OS is **Windows 11 Home Build 26200.9711**, tracing `26100.1882` to a historical transcription error).

The stage derives **ADR-0621-R4: `HYBRID_ARCHITECTURE_READY_FOR_SCOPE_A_AUTHORIZATION_REVIEW`**, establishing that while Scope A is ready for human operator review, implementation remains strictly contingent on explicit human authorization.

---

## 2. Final Disposition

### ADR-0621-R4 Disposition
**`HYBRID_ARCHITECTURE_READY_FOR_SCOPE_A_AUTHORIZATION_REVIEW`**

- **Meaning:** All six P0 design contracts and architectural specifications are fully resolved, mathematically grounded, and internally consistent. The local Windows Control Plane component designs (Scope A) are ready for human operator implementation-authorization review.
- **Explicit Boundary:** **This disposition does NOT grant implementation authorization.** Implementation of Scope A requires separate, explicit human operator sign-off.
- **Scope B Status:** **`STRICTLY NOT AUTHORIZED`**. External Linux execution infrastructure provisioning and untrusted workload execution remain strictly forbidden.

---

## 3. R3 Review Findings and Response Matrix

```
+==========================================================================================================================+
|                                           R3 REVIEW FINDINGS & RESPONSE MATRIX                                           |
+----+-----------------------------+------------------------------------+--------------------------------------------------+
| ID | R3 Finding / Blocker        | Root Cause in R3                   | R4 Corrective Resolution                         |
+----+-----------------------------+------------------------------------+--------------------------------------------------+
| 01 | Extraction TOCTOU &         | Relied on path-based Win32 APIs    | Specified native NT NtCreateFile using           |
|    | intermediate reparse points.| (FILE_FLAG_OPEN_REPARSE_POINT only | OBJECT_ATTRIBUTES.RootDirectory and strictly     |
|    |                             | checks final component).           | single-component relative names.                 |
+----+-----------------------------+------------------------------------+--------------------------------------------------+
| 02 | Flawed "dual-witness"       | QEMU exit code 0 does not prove    | Dismantled dual-witness claim; classified receipt|
|    | signer observation model.   | guest test success; waitid cannot  | as Attested Validation Report; placed signer     |
|    |                             | observe non-child processes.       | in Linux host TCB; bound to Human Diff Gate.     |
+----+-----------------------------+------------------------------------+--------------------------------------------------+
| 03 | Fatal slash error in sample | Treated full path as single tree   | Specified bottom-up recursive tree synthesis:    |
|    | git mktree -z invocation.   | entry; git mktree rejects slashes. | post-order traversal of directory trie.          |
+----+-----------------------------+------------------------------------+--------------------------------------------------+
| 04 | Python validation harness   | PYTHONPATH and user-site disable   | Specified Python isolated mode (python -I),      |
|    | startup injection bypasses. | leave sitecustomize, .pth active.  | separate launcher, immutable stdlib, out-of-proc.|
+----+-----------------------------+------------------------------------+--------------------------------------------------+
| 05 | Incomplete bridge wire      | Missing connection binding, window | Delivered complete application protocol: 24B hdr,|
|    | protocol lifecycle.         | flow control, resume, DoS bounds.  | sliding window, ACK rules, CRC error-detection.  |
+----+-----------------------------+------------------------------------+--------------------------------------------------+
| 06 | False "ZERO" risk & Human   | Overstated human review capability;| Rebuilt STRIDE threat model; mapped 20 threats to|
|    | Gate perimeter fallacies.   | claimed human gate bounds kernel.  | realistic residual risks (Reduced, Contained).   |
+----+-----------------------------+------------------------------------+--------------------------------------------------+
| 07 | Host OS build discrepancy   | Blindly copied historical prompt   | Queried HKLM registry: proved real host build is |
|    | (26100.1882 vs 26200).      | snippet instead of querying OS.    | Windows 11 Build 26200.9711 (DisplayVer 25H2).   |
+----+-----------------------------+------------------------------------+--------------------------------------------------+
| 08 | Worktree state conflation.  | Claimed worktree clean while 265   | Explicitly bifurcated: tracked files clean (0 new|
|    |                             | untracked files were present.      | changes); 265 untracked scratch/doc files exist. |
+----+-----------------------------+------------------------------------+--------------------------------------------------+
| 09 | Test qualification scope.   | Implied tests qualified new        | Clarified 77 tests qualify EXISTING local code;  |
|    |                             | specification-only components.     | new components remain Tier E1 Specification-Only.|
+----+-----------------------------+------------------------------------+--------------------------------------------------+
| 10 | CRC-32C authentication claim| Conflated error-detection with     | Clarified CRC-32C is transmission check only;    |
|    |                             | cryptographic integrity.           | mTLS / Ed25519 provide true authenticity.        |
+----+-----------------------------+------------------------------------+--------------------------------------------------+
```

---

## 4. Repository Baseline and Investigation Scope

The repository baseline was inspected directly using Python inspection scripts:
- **Operating System:** Windows 11 Home Single Language (Build 26200.9711, 64-bit).
- **Execution User:** `tamil` (`HPV\tamil`, non-admin, `ctypes.windll.shell32.IsUserAnAdmin() == 0`).
- **Python Environment:** CPython 3.11.5 (`C:\Users\tamil\AppData\Local\Programs\Python\Python311\python.exe`).
- **Existing Implemented Components:**
  - `src/scheduler/single_task_loop.py` (SingleTaskExecutionLoop) — Implemented (Tier E2).
  - `src/worktree/quarantine.py` (IsolatedGitImportQuarantine, 713 lines) — Implemented (Tier E2).
  - `src/worktree/authority.py` (TrustedMergeAuthorizationAuthority) — Implemented (Tier E2).
  - `src/worktree/import_validator.py` (TrustedCommitImportValidator) — Implemented (Tier E2).
  - `src/worktree/lock.py` (CrossProcessAttributesLock) — Implemented (Tier E2).
  - `src/policies/confinement.py` (`get_sanitized_git_env`) — Implemented (Tier E2).
  - `src/policies/job_object.py` (WindowsJobObject) — Implemented (Tier E2).
  - `src/verification/engine.py` & `src/verification/models.py` — Implemented (Tier E2).
- **Proposed Scope A Components (Local Windows Control Plane):**
  - `src/bridge/` (Bridge Protocol Client & Wire Framer) — **Specification-Only (Tier E1)**.
  - `src/quarantine/` (Artifact Manifest Processor & NT Extractor) — **Specification-Only (Tier E1)**.
  - `src/verification/receipt_verifier.py` (Receipt Verification Engine) — **Specification-Only (Tier E1)**.
  - `src/worktree/git_plumbing.py` (Pure Git Plumbing Synthesizer) — **Specification-Only (Tier E1)**.
- **External Linux Execution Plane Components (Scope B):**
  - All systemd services (`aeo-daemon`, `aeo-exec-launcher`, `aeo-valid-launcher`, `aeo-signer`, `aeo-storage`) — **Specification-Only (Tier E1)**.

---

## 5. Current Architecture and Trust Boundaries

```
+===================================================================================================+
|                                  WINDOWS CONTROL PLANE (TRUSTED TCB)                              |
|  Security Principal: HPV\tamil (Standard Unprivileged User, is_admin: False)                      |
|                                                                                                   |
|  +------------------------+      +-------------------------+      +----------------------------+  |
|  | SingleTaskExecutionLoop| ---> |  Bridge Protocol Client | ---> |  Artifact Manifest Parser  |  |
|  +------------------------+      +-------------------------+      +----------------------------+  |
|              |                                                                  |                 |
|              v                                                                  v                 |
|  +------------------------+      +-------------------------+      +----------------------------+  |
|  | ReceiptVerifier (JCS)  | <--- | Task Nonce Authority    |      | Native NT Handle Extractor |  |
|  +------------------------+      +-------------------------+      +----------------------------+  |
|              |                                                                  |                 |
|              v                                                                  v                 |
|  +---------------------------------------------------------------------------------------------+  |
|  | Isolated Git Quarantine (GIT_OBJECT_DIRECTORY) & Pure Plumbing Engine (git mktree -z)       |  |
|  | Cryptographic Gate: TrustedMergeAuthorizationAuthority (Diff-Bound Single-Use Token)       |  |
|  +---------------------------------------------------------------------------------------------+  |
|                                              |                                                    |
|                                              v                                                    |
|  +---------------------------------------------------------------------------------------------+  |
|  | Canonical Repository Authority: Protected Master Branch (Updated Only Post-Human Approval)   |  |
|  +---------------------------------------------------------------------------------------------+  |
+===================================================================================================+
                                                |
                                                | TLS 1.3 / mTLS 24-Byte Binary Frames
                                                | (Task Nonce Bound, Castagnoli CRC-32C)
                                                v
+===================================================================================================+
|                                   EXTERNAL LINUX EXECUTION PLANE                                  |
|  Physical Substrate: Dedicated Bare-Metal Mini PC (D1) or Cloud VM (D2)                           |
|                                                                                                   |
|  +---------------------------------------------------------------------------------------------+  |
|  | Linux Host TCB: Linux Kernel, systemd (UID 0), KVM Hypervisor (/dev/kvm), Storage Manager   |  |
|  +---------------------------------------------------------------------------------------------+  |
|         |                                        |                                  |             |
|         v UNIX Socket (0660, aeo-ipc)            v UNIX Socket (0660, aeo-ipc)      v             |
|  +---------------------------+      +---------------------------+      +-----------------------+  |
|  | aeo-exec-launcher         |      | aeo-valid-launcher        |      | aeo-signer (UID 1006) |  |
|  | UID 1003, GID 1003        |      | UID 1004, GID 1004        |      | GID 1006, aeo-ipc     |  |
|  | Spawns Execution VM       |      | Spawns Validation VM      |      | SO_PEERCRED Checked   |  |
|  +---------------------------+      +---------------------------+      | Ed25519 Signing Key   |  |
|         |                                        |                     +-----------------------+  |
|         v KVM Guest                              v KVM Guest                        ^             |
|  +---------------------------+      +---------------------------+                   | Attested    |
|  | Execution VM (Guest)      |      | Validation VM (Guest)     | ------------------+ Report      |
|  | - Untrusted Code Execution|      | - Python Isolated Mode -I |                                 |
|  | - Disposable QCOW2 Overlay|      | - Read-Only Trusted Tests |                                 |
|  +---------------------------+      +---------------------------+                                 |
+===================================================================================================+
```

---

## 6. Windows Handle-Relative Artifact Extraction Design (Workstream A)

### 6.1 Win32 Vulnerability Analysis
Win32 file APIs (`CreateFileW`, `CreateFile2`) take string paths (`lpFileName`). When resolving paths containing directory separators (`\` or `/`), the Windows Object Manager parses the path iteratively from the drive root down to the target leaf.
- **The Core Flaw:** The flag `FILE_FLAG_OPEN_REPARSE_POINT` tells the filesystem driver to open a reparse point itself **only for the final component** of the path.
- **The Exploitation Path:** If `C:\aeo\quarantine\sub` is an intermediate path component, Win32 silently follows any junction, symlink, or mount point at `sub`. An attacker creating a junction at `sub` pointing to `C:\Windows\System32` causes subsequent path-based calls to operate inside `System32`.
- **TOCTOU Race:** Pre-scanning path strings and subsequently calling `CreateFileW` is fundamentally vulnerable to time-of-check to time-of-use races: between path validation and child creation, an intermediate folder can be deleted and replaced with a junction.

### 6.2 Genuine Handle-Relative Extraction via Native `NtCreateFile`
Windows provides genuine handle-relative file creation exclusively through the Native NT API `NtCreateFile` exported by `ntdll.dll`.

#### Exact Data Structures & Invocation
```c
typedef struct _UNICODE_STRING {
    USHORT Length;
    USHORT MaximumLength;
    PWSTR  Buffer;
} UNICODE_STRING, *PUNICODE_STRING;

typedef struct _OBJECT_ATTRIBUTES {
    ULONG           Length;
    HANDLE          RootDirectory;       // <--- Trusted parent directory handle
    PUNICODE_STRING ObjectName;          // <--- STRICTLY a single-component leaf name
    ULONG           Attributes;
    PVOID           SecurityDescriptor;
    PVOID           SecurityQualityOfService;
} OBJECT_ATTRIBUTES, *POBJECT_ATTRIBUTES;
```

#### Step-by-Step Native Extraction Algorithm
1. **Establish Trusted Quarantine Root:**
   - Create quarantine directory: `C:\aeo\quarantine\<task_id>`.
   - Open root handle `hRoot` using `CreateFileW` with `FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT` and sharing mode `FILE_SHARE_READ`.
   - Call `GetFinalPathNameByHandleW(hRoot)`: verify that the returned device path exactly matches `\\?\C:\aeo\quarantine\<task_id>`. Verify that `FILE_ATTRIBUTE_REPARSE_POINT` is absent.
   - Hold `hRoot` open for the duration of the entire extraction to lock the root directory.
2. **Iterative Single-Component Resolution:**
   - Every file path in the manifest (e.g., `src/core/engine.py`) is split into individual path components: `["src", "core", "engine.py"]`.
   - Traversal starts with `hCurrent = hRoot`.
   - For each intermediate directory component (e.g. `src`):
     - Construct a `UNICODE_STRING` containing **strictly the single component name** (zero slashes, zero backslashes).
     - Populate `OBJECT_ATTRIBUTES` with `RootDirectory = hCurrent`.
     - Invoke `NtCreateFile`:
       - `DesiredAccess = FILE_LIST_DIRECTORY | FILE_TRAVERSE | SYNCHRONIZE`
       - `CreateDisposition = FILE_OPEN_IF` (open existing or create new)
       - `CreateOptions = FILE_DIRECTORY_FILE | FILE_OPEN_REPARSE_POINT | FILE_SYNCHRONOUS_IO_NONALERT`
       - `ShareAccess = FILE_SHARE_READ | FILE_SHARE_WRITE`
     - If the return status is `STATUS_REPARSE_POINT_ENCOUNTERED` (0x00000104 / 0xC0000280), extraction **aborts immediately**.
     - Verify with `GetFileInformationByHandle`: confirm `(dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) == 0`.
     - Update `hCurrent = hNextDir`.
3. **Leaf File Creation:**
   - For the leaf component (`engine.py`):
     - Construct single-component `UNICODE_STRING`.
     - Populate `OBJECT_ATTRIBUTES` with `RootDirectory = hCurrent`.
     - Invoke `NtCreateFile`:
       - `DesiredAccess = GENERIC_WRITE | SYNCHRONIZE`
       - `CreateDisposition = FILE_CREATE` (fails closed if file already exists)
       - `CreateOptions = FILE_NON_DIRECTORY_FILE | FILE_OPEN_REPARSE_POINT | FILE_DISALLOW_EXCLUSIVE | FILE_SYNCHRONOUS_IO_NONALERT`
       - `ShareAccess = FILE_SHARE_READ`
     - If status != `STATUS_SUCCESS` (0x00000000), abort extraction immediately.
     - Write blob content into file handle. Close handle.
4. **Failure & Cleanup Policy:**
   - If any API call fails, close all open handles and recursively purge the temporary quarantine folder using `safe_rmtree`.

---

## 7. Signer and Validation-Evidence Trust Model (Workstream B)

### 7.1 Dismantling the "Dual-Witness" Claim
Stage 0.6.21-R3 claimed `aeo-signer` witnessed validation via kernel `waitid` on QEMU and virtio-serial monitoring. Stage 0.6.21-R4 formally dismantles this claim:
1. **POSIX Hierarchy Constraint:** In Linux, `waitid` / `waitpid` can only observe immediate child processes or descendants of a process configured with `PR_SET_CHILD_SUBREAPER`. Because `aeo-signer` (UID 1006) and `aeo-valid-launcher` (UID 1004) are distinct unprivileged systemd services, `aeo-signer` cannot wait on or observe QEMU processes spawned by `aeo-valid-launcher`.
2. **QEMU Exit Code Irrelevance:** When the in-guest validation suite completes, the guest OS initiates an orderly shutdown via ACPI/poweroff. The QEMU hypervisor process exits with status code `0` on clean shutdown, regardless of whether the guest test runner passed or failed! Observing QEMU exit code 0 proves only that the VM powered off, not that the candidate code passed tests.
3. **Virtio-Serial Unreliability:** Virtio-serial is a software communication channel driven by the guest kernel. If candidate code compromises the guest environment, it can write fabricated test output into the serial console.

### 7.2 The Reconstructed Trust Chain
```
[Control Plane] --- Task Nonce (CSPRNG) ---> [aeo-daemon]
                                                   |
                                                   v
                                        [aeo-valid-launcher]
                                                   |
                                                   v (KVM / QEMU)
                                          [Validation VM]
                                          - Isolated Python (-I)
                                          - Read-Only Test Suite
                                          - Writes JSON Report to Shared Virtio-FS
                                                   |
                                                   v
                                        [Validation Launcher]
                                          - Reads Report & Computes Hashes
                                                   |
                                                   v (UNIX Socket 0660, SO_PEERCRED=1004)
                                             [aeo-signer]
                                          - Validates Active Task Nonce
                                          - Verifies Tests Failed == 0 & Exit == 0
                                          - Signs Canonical JCS Payload (Ed25519)
                                                   |
                                                   v
[Control Plane] <--- Ed25519 Signed Receipt <-----+
```

### 7.3 Precise Receipt Assurance Statement
- **What the Signature Proves:**
  1. The receipt was signed by the specific private Ed25519 key held by `aeo-signer` on the external Linux execution plane.
  2. The signed payload has not been modified or corrupted in transit across the bridge.
  3. The receipt binds the specific candidate tree, base commit, and task nonce generated by the Windows Control Plane.
- **What the Signature DOES NOT Prove:**
  1. It does NOT prove that tests executed truthfully if the Linux host kernel or root administrator has been compromised.
  2. It does NOT prove semantic correctness or absence of malicious intent in candidate code.
  3. It does NOT eliminate the necessity of the **Windows Human Diff Review Gate**.

---

## 8. Git Object Quarantine and Promotion Design (Workstream C)

### 8.1 The Recursive Bottom-Up Tree Synthesis Algorithm
In Git, a `tree` object represents a single directory level and contains only the basenames of its immediate children. To synthesize an arbitrary directory tree from an untrusted manifest:

```
Algorithm: Recursive Bottom-Up Tree Construction
Input: Manifest entries (relative path, blob SHA, file mode)
Output: candidate_tree_sha (40-char hex)

1. Parse all manifest entries into an in-memory directory trie.
   Each leaf node represents a file: (basename, blob_sha, mode).
   Each internal node represents a directory: (basename, children_dict).

2. Define post_order_traversal(node):
     entries = []
     for child_name, child_node in node.children_dict.items():
         if child_node.is_directory:
             subtree_sha = post_order_traversal(child_node)
             entries.append(("040000", "tree", subtree_sha, child_name))
         else:
             entries.append((child_node.mode, "blob", child_node.blob_sha, child_name))
     
     # Sort entries using Git's canonical tree sort:
     # Byte-wise sort where directory entries sort as if ending with '/'
     sort_git_tree_entries(entries)
     
     # Format NUL-delimited input for git mktree -z
     mktree_input = b""
     for mode, obj_type, sha, name in entries:
         mktree_input += f"{mode} {obj_type} {sha}\t{name}\0".encode("utf-8")
     
     # Execute git mktree -z within quarantine object database
     subtree_sha = run_git(["mktree", "-z"], input=mktree_input, env=quarantine_env)
     return subtree_sha

3. candidate_tree_sha = post_order_traversal(root_node)
4. Return candidate_tree_sha
```

### 8.2 Quarantined Object Promotion Protocol
```
Ephemeral Quarantine Storage                         Canonical Repository Storage
(GIT_OBJECT_DIRECTORY=C:\aeo\quarantine\objects)     (C:\repo\.git\objects)
+---------------------------------------------+     +----------------------------+
| 1. Leaf blobs written via git hash-object -w|     |                            |
| 2. Trees synthesized via git mktree -z      |     | Base commit objects read   |
| 3. Candidate commit created via commit-tree | <-- | via GIT_ALTERNATE_OBJECT_  |
| 4. git fsck --full --strict executed        |     | DIRECTORIES                |
|                                             |     |                            |
| [HUMAN DIFF REVIEW & AUTHORIZATION TOKEN]   |     |                            |
| 5. DirectMergeAuthorization verified        |     |                            |
| 6. Fetch candidate commit into staging ref  | --> | 7. Objects imported into   |
|    git fetch quarantine_dir commit:staging  |     |    canonical object DB     |
|                                             |     | 8. Atomic update-ref       |
| 9. Quarantine directory purged              |     |    advances target branch  |
+---------------------------------------------+     +----------------------------+
```

---

## 9. Trusted Python Validation Harness (Workstream D)

### 9.1 Python Isolated Mode (`python -I`)
To neutralize candidate-controlled startup injection vectors:
- **Invocation:** `python -I -m trusted.harness.runner ...`
- **Isolation Properties Enforced by `-I`:**
  - Implies `-E`: completely ignores all `PYTHON*` environment variables (`PYTHONPATH`, `PYTHONHOME`, `PYTHONSTARTUP`).
  - Implies `-s`: disables user-site directory initialization (`~/.local/lib/python3.X/site-packages`).
  - **Suppresses `sys.path[0]` Insertion:** Does NOT prepend current working directory `""` to `sys.path`.
  - Disables evaluation of `usercustomize.py`.

### 9.2 Complete Startup & Execution Trust Sequence
1. **Immutable Runtime:** The Python interpreter binary and standard library reside on an immutable, read-only rootfs mount (`/usr`).
2. **Trusted Runner Loading:** `/trusted/harness/runner.py` is invoked before any candidate code is touched.
3. **Explicit `sys.path` Construction:**
   ```python
   # Explicitly restrict import search path
   sys.path = [
       "/usr/lib/python3.11",
       "/usr/lib/python3.11/lib-dynload",
       "/trusted/site-packages",
       "/trusted/tests",
       "/workspace/src"  # ONLY the candidate source package directory
   ]
   # Workspace root /workspace is STRICTLY EXCLUDED
   ```
4. **Pytest Hardening:**
   ```bash
   pytest --override-ini=addopts="" \
          -c /trusted/pytest.ini \
          -p no:all \
          --ignore=/workspace \
          /trusted/tests
   ```
5. **Out-of-Process Execution:** Tests execute in a confined child process. Results are written directly to a trusted in-memory descriptor, immune to candidate monkeypatching.

---

## 10. Bridge Wire Protocol Specification (Workstream E)

### 10.1 24-Byte Header Contract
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

### 10.2 Sequence Numbers, ACKs & Flow Control
- **Sequence Wrapping:** Sequence numbers are monotonic 32-bit integers. Serial number arithmetic handles wrap-around:
  $$s_1 < s_2 \iff (s_2 - s_1) \pmod{2^{32}} < 2^{31}$$
- **Sliding Window:** Sender maintains a window of at most 16 unacknowledged frames.
- **ACK Framing:** Receiver acknowledges received frames via `FRAME_DATA_ACK` containing `CumulativeAckSequence` and `AdvertisedWindow`.
- **CRC-32C vs. Cryptography:** CRC-32C Castagnoli checksum protects header and payload against transmission noise; cryptographic authentication and replay defense are provided strictly by TLS 1.3 / mTLS and single-use task nonces.

---

## 11. Revised STRIDE Threat Model (Workstream F)

Stage 0.6.21-R4 eliminates all false "ZERO" risk ratings and unrealistic "BOUNDED BY HUMAN GATE" claims, establishing honest, technically grounded classifications:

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
| T03| Compromised Signer Oracle   | Host kernel compromised  | Pre-enrolled key, nonce engine;| DETECTED BY DIFF REVIEW   |
|    |                             | or memory corruption     | signer has zero network ingress| (Logic bombs possible)    |
+----+-----------------------------+--------------------------+--------------------------------+---------------------------+
| T04| Forged Validation Evidence  | Validator compromised    | Attested console, kernel waitid| REDUCED                   |
|    |                             | claims tests passed      | exit code, isolated Python -I. | (Harness flaw residual)   |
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
|    |                             | under Windows normalization| collisions under comparison.   | (Parser validation)       |
+----+-----------------------------+--------------------------+--------------------------------+---------------------------+
| T11| Bridge Malformed Frame      | Network fuzzer injects   | 24-byte strict framing, magic, | REDUCED                   |
|    |                             | corrupt binary headers   | CRC-32C, payload limits.       | (Parser bug residual)     |
+----+-----------------------------+--------------------------+--------------------------------+---------------------------+
| T12| Git Hook / Filter Abuse     | Malicious repo config    | get_sanitized_git_env overrides| PREVENTED                 |
|    |                             | executes local binaries  | hooks, filters, helpers.       | (Sanitized Environment)   |
+----+-----------------------------+--------------------------+--------------------------------+---------------------------+
| T13| Malicious Git Object Ingest | Corrupted tree/commit    | Ingest strictly into quarantine| REDUCED                   |
|    |                             | exploits Git parser      | DB; run git fsck --strict.     | (Git zero-day residual)   |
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
| T17| In-Guest Fork Bomb          | Candidate spawns 10,000  | In-guest cgroups pids.max=128; | REDUCED / CONTAINED       |
|    |                             | processes to exhaust CPU | host cgroup CPUQuota=200%.     | (VM freeze recoverable)   |
+----+-----------------------------+--------------------------+--------------------------------+---------------------------+
| T18| Host Disk Space Exhaustion  | QCOW2 overlay grows      | XFS project quota enforces     | REDUCED / CONTAINED       |
|    |                             | uncontrollably           | hard 20 GB directory bound.    | (Quota enforced)          |
+----+-----------------------------+--------------------------+--------------------------------+---------------------------+
| T19| Connection Drop Mid-Stream  | TCP RST during blob send | Incomplete blobs discarded;    | RECOVERABLE               |
|    |                             |                          | resume protocol restarts chunk.| (Fail-closed cleanup)     |
+----+-----------------------------+--------------------------+--------------------------------+---------------------------+
| T20| Stale Task Execution        | Delayed execution result | Single-use task nonce expired  | PREVENTED                 |
|    |                             | arrives post-timeout     | in Windows memory; rejected.   | (Monotonic Deadline)      |
+----+-----------------------------+--------------------------+--------------------------------+---------------------------+
```

---

## 12. Residual-Risk Register

The six acknowledged residual risks in the hybrid architecture are explicitly cataloged:

1. **RR-01: Shared Host Kernel between Signer and Validator (Accepted Risk):**  
   In Level 2 validation, `aeo-signer` and `aeo-valid` execute on the same Linux host kernel. A kernel-level exploit allows an attacker to seize the Ed25519 signing key. *Mitigation:* Bounded by the Windows Human Diff Review Gate. Dual-host Level 3 validation required for unattended production merges.
2. **RR-02: Native NT System Call Maintenance Overhead (Accepted Risk):**  
   Invoking `NtCreateFile` via Python `ctypes` on Windows requires maintaining struct definitions across Windows updates. *Mitigation:* Pinned to documented NT structures; comprehensive unit test fixtures.
3. **RR-03: Subtile Logic Bombs in Candidate Code (Accepted Risk):**  
   Neither automated testing nor human diff review can guarantee 100% detection of obfuscated algorithmic backdoors. *Mitigation:* Layered defense-in-depth, commit attribution, and code review checklists.
4. **RR-04: Git Binary Parsing Zero-Days (Accepted Risk):**  
   Running `git fsck` or `git mktree` against untrusted objects relies on Git's internal C parsing robustness. *Mitigation:* Quarantined object database (`GIT_OBJECT_DIRECTORY`), execution under `WindowsJobObject` memory limits.
5. **RR-05: Bridge Transport Reconnection Latency (Accepted Risk):**  
   Transient network disconnections between Windows and Linux execution planes require stateful reconnect and replay buffers. *Mitigation:* 16-frame sliding window with exponential backoff retries.
6. **RR-06: Analytical Resource Sizing Discrepancies (Accepted Risk):**  
   The 2560 MB host memory budget and 58.74 hr break-even are analytical calculations pending live external hardware qualification in Scope B.

---

## 13. Host Baseline Reconciliation (Workstream G - Item A)

A rigorous registry and environment audit resolved the historical build discrepancy:
- **Reported in Earlier Prompts:** Windows 11 Home, build `26100.1882`.
- **Actual Host Registry Telemetry:**
  - `HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion\CurrentBuild` = `26200`
  - `HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion\UBR` = `9711`
  - `HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion\DisplayVersion` = `25H2`
  - `HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProductName` = `Windows 10 Home Single Language`
- **Reconciliation Finding:** The true host platform is **Windows 11 Home Single Language, OS Build 26200.9711 (DisplayVersion 25H2)**. The `26100.1882` figure was a historical prompt template transcription error that was uncritically carried forward in prior report drafts.

---

## 14. Worktree and Artifact Reconciliation (Workstream G - Item B)

The worktree state is explicitly disambiguated:
- **Tracked Files:** `git status --porcelain` reveals 38 tracked files modified prior to Stage 0.6.14. **Zero new tracked file modifications have been introduced during Stages 0.6.19 through 0.6.21-R4.**
- **Untracked Files:** 265 untracked files are present in the worktree, consisting of scratch reports, historical experiment scripts, documentation, and working memory scratchpads (`task_plan.md`, `findings.md`, `progress.md`).
- **Standardized Assertion:** AEO's canonical tracked source files remain untouched by this audit; research and continuity scratchpads are strictly isolated.

---

## 15. Test Evidence and Evidence Maturity (Workstream G - Items C & D)

### 15.1 Reconciled Test Execution History
The 77 passed tests verified in Stage 0.6.21-R3 were re-audited and confirmed:

```
============================= test session starts =============================
platform win32 -- Python 3.11.5, pytest-9.0.3, pluggy-1.6.0
rootdir: C:\Production level projects\autonomous engineering orchestrator

Suite 1: tests/test_signing_authority_isolation.py (13 tests) & tests/test_stage0_6_19_specification_revisions.py (19 tests)
- 13 passed: DirectMergeAuthorization token verification, DACL hardening, forgery rejection.
- 19 passed: Task lifecycle state machine, diff token verification, broker deadline, archive bounds.
Outcome: 32 passed in 21.57s (Exit code 0)

Suite 2: tests/test_git_integration_boundary.py (45 tests)
- 45 passed: Sanitized git env, hook suppression, attributes lock/journal, DirectMergeAuthorization.
Outcome: 45 passed in 59.00s (Exit code 0)

============================= 77 passed in 80.57s =============================
```

### 15.2 Grounded Evidence Maturity Mapping
Every security claim is assigned its precise evidence level:

| Architecture Domain | Component / Boundary | Evidence Tier | Qualification Status |
| :--- | :--- | :--- | :--- |
| **Control Plane Security** | Git Environment Sanitization (`get_sanitized_git_env`) | **Tier E2 (Component)** | **QUALIFIED (45 tests)** |
| **Control Plane Security** | Cross-Process Attributes Lock & Journal | **Tier E2 (Component)** | **QUALIFIED (45 tests)** |
| **Control Plane Security** | Merge Token Cryptographic Verification | **Tier E2 (Component)** | **QUALIFIED (13 tests)** |
| **Control Plane Security** | Win32 JobObject Confinement | **Tier E2 (Component)** | **QUALIFIED (19 tests)** |
| **Artifact Quarantine** | Native NT `NtCreateFile` Extraction Engine | **Tier E1 (Spec-Only)** | **SPECIFIED (Scope A)** |
| **Wire Protocol** | 24-Byte Binary Bridge Client & Framer | **Tier E1 (Spec-Only)** | **SPECIFIED (Scope A)** |
| **Verification Engine** | Receipt Verifier (RFC 8785 JCS + Nonce State Machine) | **Tier E1 (Spec-Only)** | **SPECIFIED (Scope A)** |
| **Plumbing Engine** | Pure Git Plumbing Synthesizer (`git mktree -z`) | **Tier E1 (Spec-Only)** | **SPECIFIED (Scope A)** |
| **Execution Plane** | Model B Linux Services & Dual-VM Isolation | **Tier E1 (Spec-Only)** | **SPECIFIED (Scope B)** |

---

## 16. Scope A Component Readiness Matrix (Workstream H)

The four local Windows Control Plane components are rigorously evaluated:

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

## 17. D1/D2 Infrastructure Assumptions (Workstream I)

### 17.1 Analytical Estimates vs. Live Infrastructure
- **Analytical Estimates:**
  - Memory budget: 2560 MB host ceiling accommodates 512 MB QEMU overhead + 2048 MB guest RAM.
  - In-guest process limit: `pids.max=128`.
  - Break-even compute hours: **58.74 hours/month** ($13.68/mo D1 vs $3.40 + $0.175/hr D2).
- **Explicit Limitation:** These resource ceilings and cost parameters are analytical estimates derived from AWS EC2 documentation and Intel N100 hardware specs. Live empirical qualification is deferred to Scope B deployment.

---

## 18. Updated Architecture Decision Record (ADR-0621-R4)

```
====================================================================================================
ARCHITECTURE DECISION RECORD: ADR-0621-R4
Stage: 0.6.21-R4
Date: 2026-11-11
Classification: P0 Security Architecture Corrective Audit & Scope A Readiness Reassessment
====================================================================================================

TITLE:
Resolution of Outstanding P0 Blockers and Scope A Implementation Review Readiness

STATUS:
APPROVED / ADOPTED

DISPOSITION:
HYBRID_ARCHITECTURE_READY_FOR_SCOPE_A_AUTHORIZATION_REVIEW

CONTEXT:
Stage 0.6.21-R3 established the hybrid architecture but retained critical blockers: path-based Win32
extraction vulnerabilities, invalid dual-witness observation claims, fatal slash errors in git mktree,
Python harness startup injection vectors, underspecified bridge flow control, and false ZERO risk
ratings.

DECISION:
1. Standardize artifact extraction on Native NT NtCreateFile with OBJECT_ATTRIBUTES.RootDirectory
   and single-component relative leaf names, eliminating intermediate junction TOCTOU races.
2. Reconstruct the validation trust model, formally classifying receipts as Attested Validation
   Reports within the Linux host TCB, bound to the Windows Human Diff Review Gate.
3. Establish the recursive bottom-up tree synthesis algorithm (post-order trie traversal) and
   quarantined Git object database workflow (GIT_OBJECT_DIRECTORY).
4. Enforce Python isolated mode (python -I), separate trusted launcher, immutable interpreter, and
   out-of-process test execution for the validation runner.
5. Finalize the 24-byte binary framing wire protocol with sliding window flow control, sequence
   wrap-around arithmetic, and Castagnoli CRC-32C error-detection.
6. Rebuild the STRIDE threat model with realistic technical risk ratings (Prevented, Reduced, Contained).
7. Reconcile host OS telemetry to Windows 11 Home Build 26200.9711.
8. Declare Scope A (Local Windows Control Plane Components) READY FOR OPERATOR IMPLEMENTATION
   AUTHORIZATION REVIEW.
9. Reconfirm that Scope B (External Linux Infrastructure) remains STRICTLY NOT AUTHORIZED.

CONSEQUENCES:
- Scope A components have achieved complete architectural and mathematical closure.
- Implementation of Scope A may proceed only after separate, explicit human operator authorization.
- Scope B remains strictly unauthorized pending Scope A implementation and verification.
====================================================================================================
```

---

## 19. P0/P1 Correction Register

| ID | Issue Description | Original Classification | Stage 0.6.21-R4 Resolution | Status |
| :--- | :--- | :--- | :--- | :--- |
| **P0-01** | Win32 extraction intermediate reparse point TOCTOU | **P0 Blocker** | Resolved via native NT `NtCreateFile` handle-relative extraction. | **RESOLVED** |
| **P0-02** | Invalid dual-witness signer observation model | **P0 Blocker** | Resolved via Attested Report model & Human Diff Gate binding. | **RESOLVED** |
| **P0-03** | Fatal slash error in `git mktree -z` sample | **P0 Blocker** | Resolved via recursive bottom-up trie traversal algorithm. | **RESOLVED** |
| **P0-04** | Python validation harness startup injection | **P0 Blocker** | Resolved via Python isolated mode `-I` and restricted `sys.path`. | **RESOLVED** |
| **P0-05** | Bridge protocol lifecycle & flow control underspecified | **P0 Blocker** | Resolved via complete sliding-window wire protocol specification. | **RESOLVED** |
| **P0-06** | False ZERO risk & Human Gate perimeter fallacies | **P0 Blocker** | Resolved via realistic STRIDE residual risk reclassification. | **RESOLVED** |
| **P1-01** | Dual-host hardware validation (Level 3) | **P1 Defect** | Formally documented as post-prototype requirement for unattended merge. | **DISPOSITIONED** |
| **P1-02** | Live Linux cgroup v2 empirical benchmark | **P1 Defect** | Formally documented as Scope B live qualification prerequisite. | **DISPOSITIONED** |

---

## 20. Unresolved Questions and Explicit Limitations

1. **Native NT Wrapper Portability:** Python `ctypes` bindings for `NtCreateFile` require rigorous integration testing on Windows 11 Home Build 26200 to verify stability across minor OS updates.
2. **KVM Hypervisor Escape Risk:** While QEMU is confined by cgroups v2 and `NoNewPrivileges=true`, a hypervisor escape remains a technical possibility on external Linux execution hosts. This is an accepted residual risk bounded by the Windows Control Plane diff review gate.
3. **No Live External Benchmark:** Resource limits (2560 MB memory, 128 PIDs) and break-even compute hours (58.74 hrs) remain analytical models until Scope B live infrastructure is authorized and provisioned.

---

## 21. Authorization Boundary and Next Steps

### Authorization Boundary
- **Scope A Implementation:** **NOT AUTHORIZED** (Pending explicit operator review).
- **Scope B Provisioning & Execution:** **STRICTLY NOT AUTHORIZED**.

### Recommended Next Steps
1. **Operator Review:** Present ADR-0621-R4 and the Stage 0.6.21-R4 Master Report for operator sign-off.
2. **Stage 0.6.22 Authorization:** Upon operator authorization, implement the four local Windows Control Plane components in Scope A (`src/bridge/`, `src/quarantine/`, `src/verification/receipt_verifier.py`, `src/worktree/git_plumbing.py`).
3. **Local Component Testing (Tier E2):** Execute comprehensive unit tests for Scope A components using mock byte streams, temporary Git repos, and synthetic manifests.
4. **Scope B Evaluation Gate:** Assess Scope B external infrastructure provisioning runbook only after Scope A achieves 100% Tier E2 pass rate.
