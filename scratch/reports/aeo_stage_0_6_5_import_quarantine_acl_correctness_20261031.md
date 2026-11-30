# AEO Stage 0.6.5 — Import Quarantine & NTFS ACL Correctness Verification Report

**Date:** 2026-10-31  
**Author:** Antigravity Orchestrator Security & Systems Agent  
**Host Workstation:** Windows 11 Home Single Language (OS Build 26200.9711), AMD64  
**Executing Account:** `HPV\tamil` (Standard Non-Elevated Workstation User)  
**Execution Strategy State:** Option A Active (`IN_SESSION_OPTION_A_FALLBACK`); Option B Unprovisioned  
**Qualification Verdict:** `ACL_AND_IMPORT_QUARANTINE_VALIDATED_FOR_PROVISIONING_REVIEW`

---

## 1. Executive Summary

Stage 0.6.5 was initiated to resolve two critical security discrepancies identified during the Stage 0.6.4 review:
1. **NTFS Access-Mask Discrepancy & Bitmask Correction:** Resolving the discrepancy where `0x110016` was previously misattributed to `(WD,AD,DE,DC)`. We programmatically inspected Win32 `winnt.h` and .NET `FileSystemRights` constants, proving that `0x00110116` is the compound mask for `(W,D)` (which erroneously includes `SYNCHRONIZE` and excludes `DELETE_CHILD`), whereas `0x00010046` (65,606) is the exact bitmask for discrete rights `(WD,AD,DE,DC)`. We empirically proved that generic `(W,D)` breaks Git alternates reads (Exit code 128) because it denies `SYNCHRONIZE`, while discrete `(WD,AD,DE,DC)` preserves `SYNCHRONIZE` and read traversals while strictly denying write and deletion operations.
2. **Untrusted Objects Entering Canonical Storage (Isolated Quarantine):** In Stage 0.6.4, worker commits were fetched into canonical staging before running validation, allowing untrusted objects to enter canonical `.git/objects`. We designed, implemented, and verified `IsolatedGitImportQuarantine` in `src/worktree/quarantine.py`. All untrusted worker submissions are ingested strictly into an isolated temporary bare repository outside canonical Git storage. Strict object integrity (`git fsck --full --strict`), payload and disk quotas, and commit tree validation (`TrustedCommitImportValidator`) execute entirely in quarantine. For all rejected submissions, **zero objects enter canonical storage and zero canonical refs are modified**. Only upon valid cryptographic authorization are approved commits fetched into canonical storage.
3. **Authorization Context Binding:** We updated `DirectMergeAuthorization` and `TrustedMergeAuthorizationAuthority` to cryptographically bind authorized base commit SHA, canonical target HEAD commit SHA, and import policy version into the HMAC-SHA256 signature. Any target HEAD advancement or base revision change invalidates authorization and fails closed.
4. **Concurrent Maintenance During Dissociation:** We empirically tested racing `git clone --shared --dissociate` against concurrent canonical `git gc --prune=now`, `git repack -a -d`, and branch movements. All races completed cleanly or failed safe, leaving self-contained clones with zero alternates.

**Regression & Test Verification:**
- **New Stage 0.6.5 Test Suite:** 16 passed in 16.18s.
- **Consolidated Security Battery:** 87 passed, 15 skipped in 84.39s (100% of runnable security tests passed).
- **Full Repository Regression Suite:** **1,178 passed, 17 skipped, 0 failures** in 490.03s (8 minutes 10 seconds).

---

## 2. NTFS Access-Mask Correction

### 2.1 The Stage 0.6.4 Discrepancy Explained
In the Stage 0.6.4 report, `0x110016` was mistakenly documented as representing:
- `WD` — Write Data (`0x000002`)
- `AD` — Append Data (`0x000004`)
- `DE` — Delete (`0x010000`)
- `DC` — Delete Child (`0x000040`)

The actual sum of these four intended discrete rights is:
$$\text{Mask} = 0x000002 + 0x000004 + 0x010000 + 0x000040 = 0x010046 \quad (65,606)$$

### 2.2 Root Cause of the Discrepancy
Through programmatic examination of `icacls.exe` and PowerShell `Get-Acl`, we discovered the origin of `0x00110116`:
When `icacls <dir> /deny <user>:(W,D)` is executed, Windows maps:
- `W` (Write) = `FILE_WRITE_DATA` (`0x0002`) + `FILE_APPEND_DATA` (`0x0004`) + `FILE_WRITE_EA` (`0x0010`) + `FILE_WRITE_ATTRIBUTES` (`0x0100`) + **`SYNCHRONIZE` (`0x00100000`)** = `0x00100116`
- `D` (Delete) = `DELETE` (`0x00010000`)
- Total compound mask for `(W,D)` = `0x00100116 + 0x00010000 = 0x00110116` (1,114,390 decimal).

`icacls`'s built-in `(W,D)` macro:
1. **Includes `SYNCHRONIZE` (`0x00100000`)** in the Deny ACE.
2. **Omits `FILE_DELETE_CHILD` (`0x000040`)**.

This explains both the hexadecimal discrepancy and the operational failure where `(W,D)` blocked read traversals across Git alternates.

---

## 3. Exact Rights and Windows API Evidence

We verified all individual Win32 standard and specific access rights constants from `winnt.h` and .NET `System.Security.AccessControl.FileSystemRights` (`scratch/inspect_win32_access_masks.py`):

| Symbolic Name | Hex Value | Decimal Value | Target | Function & Scope |
| :--- | :--- | :--- | :--- | :--- |
| `FILE_READ_DATA` / `FILE_LIST_DIRECTORY` | `0x00000001` | 1 | File / Directory | Read file bytes; list directory entries |
| `FILE_WRITE_DATA` / `FILE_ADD_FILE` (`WD`) | `0x00000002` | 2 | File / Directory | Overwrite file bytes; create child file in directory |
| `FILE_APPEND_DATA` / `FILE_ADD_SUBDIRECTORY` (`AD`) | `0x00000004` | 4 | File / Directory | Append file bytes; create child subdirectory |
| `FILE_READ_EA` | `0x00000008` | 8 | File / Directory | Read extended attributes |
| `FILE_WRITE_EA` | `0x00000010` | 16 | File / Directory | Write extended attributes |
| `FILE_EXECUTE` / `FILE_TRAVERSE` | `0x00000020` | 32 | File / Directory | Execute binary; traverse intermediate directory |
| `FILE_DELETE_CHILD` (`DC`) | `0x00000040` | 64 | Directory only | Delete child object even without `DELETE` right on file |
| `FILE_READ_ATTRIBUTES` | `0x00000080` | 128 | File / Directory | Read standard attributes (read-only, hidden, archive) |
| `FILE_WRITE_ATTRIBUTES` (`WA`) | `0x00000100` | 256 | File / Directory | Modify standard attributes |
| `DELETE` (`DE`) | `0x00010000` | 65,536 | All objects | Delete the object directly |
| `READ_CONTROL` | `0x00020000` | 131,072 | All objects | Read security descriptor (owner, DACL) |
| `WRITE_DAC` | `0x00040000` | 262,144 | All objects | Modify discretionary access control list |
| `WRITE_OWNER` | `0x00080000` | 524,288 | All objects | Take or assign object ownership |
| `SYNCHRONIZE` | `0x00100000` | 1,048,576 | All objects | Wait operations, synchronous I/O, handle sharing |

### Compound Access Mask Mapping:
- **Discrete Deny `(OI)(CI)(WD,AD,DE,DC)`:**
  `0x00000002 | 0x00000004 | 0x00010000 | 0x00000040 = 0x00010046` (65,606).
  *Attributes:* Strictly excludes `SYNCHRONIZE`, includes `DELETE_CHILD`.
- **Discrete Deny with WriteAttributes `(OI)(CI)(WD,AD,DE,DC,WA)`:**
  `0x00010046 | 0x00000100 = 0x00010146` (65,862).
- **Generic Deny `(OI)(CI)(W,D)`:**
  `0x00100116 | 0x00010000 = 0x00110116` (1,114,390).
  *Attributes:* Erroneously includes `SYNCHRONIZE` (`0x00100000`), omits `DELETE_CHILD` (`0x00000040`).

---

## 4. Direct and Parent-Mediated Deletion Results

In Windows NTFS, file deletion can occur through two distinct security pathways:
1. **Direct Object Deletion:** The caller holds `DELETE` (`0x00010000`) on the target file itself.
2. **Parent-Mediated Deletion:** The caller does NOT hold `DELETE` on the file, but holds `FILE_DELETE_CHILD` (`0x00000040`) on the containing directory.

We executed empirical isolation tests across all four permutations (`scratch/test_ntfs_filesystem_behavior.py` and `TestStage0_6_5_NTFSAccessMaskVerification`):

| Test Case | Parent Directory `DELETE_CHILD` (`DC`) | Target File `DELETE` (`DE`) | Observed Deletion Result | Mechanism & Security Impact |
| :--- | :--- | :--- | :--- | :--- |
| **Case A** | **DENIED** | **DENIED** | **DELETION BLOCKED** (`PermissionError`) | **Secure:** Both deletion pathways are sealed. |
| **Case B** | **DENIED** | ALLOWED (No Deny) | **DELETION SUCCEEDED** | **Vulnerable:** File deleted directly via its own `DELETE` right. |
| **Case C** | ALLOWED (No Deny) | **DENIED** | **DELETION SUCCEEDED** | **Vulnerable:** File deleted via parent `DELETE_CHILD` despite file Deny. |
| **Case D** | ALLOWED (No Deny) | ALLOWED (No Deny) | **DELETION SUCCEEDED** | Baseline unrestricted deletion. |

### Architectural Conclusion:
Denying `DELETE` alone or denying `DELETE_CHILD` alone is strictly insufficient. A secure boundary on NTFS requires denying **BOTH** `DELETE` (inherited to child files via `(OI)`) **AND** `FILE_DELETE_CHILD` (inherited to subdirectories via `(CI)`). This is exactly what `(OI)(CI)(WD,AD,DE,DC)` (`0x00010046`) accomplishes.

---

## 5. Verified Effective Permission Matrix

We executed all 14 filesystem operations on disposable directory structures under the candidate access masks (`scratch/test_ntfs_filesystem_behavior.py`):

| # | Filesystem Operation | Baseline (No Deny) | Generic `(W,D)` (`0x00110116`) | Discrete `(WD,AD,DE,DC)` (`0x00010046`) | Discrete with WA (`0x00010146`) | Desired Policy |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | Read existing file | ALLOWED | **DENIED (`PermissionError`)** | **ALLOWED** | **ALLOWED** | **ALLOWED** |
| 2 | List directory contents | ALLOWED | **DENIED (`PermissionError`)** | **ALLOWED** | **ALLOWED** | **ALLOWED** |
| 3 | Traverse directory | ALLOWED | **DENIED (`PermissionError`)** | **ALLOWED** | **ALLOWED** | **ALLOWED** |
| 4 | Create new file | ALLOWED | DENIED | DENIED | DENIED | **DENIED** |
| 5 | Write/overwrite existing file | ALLOWED | DENIED | DENIED | DENIED | **DENIED** |
| 6 | Append to existing file | ALLOWED | DENIED | DENIED | DENIED | **DENIED** |
| 7 | Rename file | ALLOWED | DENIED | DENIED | DENIED | **DENIED** |
| 8 | Delete file directly | ALLOWED | ALLOWED (vulnerable) | **DENIED** | **DENIED** | **DENIED** |
| 9 | Delete child file via parent | ALLOWED | ALLOWED (vulnerable) | **DENIED** | **DENIED** | **DENIED** |
| 10 | Create subdirectory | ALLOWED | DENIED | DENIED | DENIED | **DENIED** |
| 11 | Delete subdirectory | ALLOWED | DENIED | DENIED | DENIED | **DENIED** |
| 12 | Modify DACL | ALLOWED | ALLOWED | ALLOWED | ALLOWED | Root restricted |
| 13 | Take ownership | ALLOWED | ALLOWED | ALLOWED | ALLOWED | Root restricted |
| 14 | Atomic file replace | ALLOWED | DENIED | DENIED | DENIED | **DENIED** |

### Git Alternate Traversal & `SYNCHRONIZE` Evidence:
- **Generic `(W,D)` (`0x00110116`):**
  Task clone running `git log -1` fails immediately with `Exit code 128 (error: unable to open object pack directory: Access is denied)`.
- **Discrete `(WD,AD,DE,DC)` (`0x00010046`):**
  Task clone running `git log -1` succeeds with `Exit code 0` (clean read via alternates), while direct writes and deletions against canonical `.git` remain strictly denied (`PermissionError`).

---

## 6. Import Quarantine Architecture

To prevent untrusted or adversarial objects from polluting canonical storage, we implemented `IsolatedGitImportQuarantine` in [`src/worktree/quarantine.py`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/worktree/quarantine.py).

### Lifecycle Flow:
```text
Worker Task Clone (.aeo/worktrees/<task-id>)
       |
       v (worker commits changes)
Untrusted Submission
       |
       v
Isolated Import Quarantine (tempfile.TemporaryDirectory / .aeo/quarantine/<task-id>_*)
  - Independent bare git repo (git init --bare)
  - Read-only alternates pointing to canonical .git/objects (for base commit resolution)
  - Canonical repo has ZERO references to quarantine
       |
       v
Object Integrity & Quota Validation
  - Enforce payload byte limits (default: 50MB) and object count limits (default: 500)
  - Execute git fsck --full --strict inside quarantine
       |
       v
Commit and Tree Validation (TrustedCommitImportValidator)
  - Path traversal checks (.. and \)
  - Windows Alternate Data Streams (:)
  - Windows reserved device names (CON, PRN, AUX, NUL, COM1-9, LPT1-9)
  - Trailing dots and spaces
  - Case and Unicode NFC/NFD collisions
  - Mode bit verification (100644, 100755 only; symlinks 120000 and submodules 160000 rejected)
  - Protected metadata injection guards (.git, .aeo, .gitattributes, .gitmodules)
       |
       v
Ancestry and Context Verification
  - Single parent requirement (no octopus merges)
  - Descent from authorized base commit (git merge-base --is-ancestor)
       |
  [IF VALID]                              [IF REJECTED]
       |                                       |
       v                                       v
Human Review & Token Issuance             Immediate Cleanup (safe_rmtree)
       |                                  Canonical object database: 0 objects added
       v                                  Canonical references: 0 refs modified
Cryptographic Authorization Token         Signing authority: NOT invoked
(HMAC-SHA256 bound to task, commit,       Task clones: 100% usable
base SHA, target HEAD, policy version)
       |
       v
Trusted Canonical Import (quarantine.import_to_canonical)
  - Canonical repo fetches approved commit SHA from quarantine
       |
       v
Canonical Integration & Quarantine Teardown
```

---

## 7. Adversarial Import Results

The quarantine architecture was tested against the full battery of attack scenarios (`TestStage0_6_5_IsolatedGitImportQuarantine`):

| Attack Scenario | Injected Vector | Quarantine Validation Result | Canonical Storage Impact | Test Status |
| :--- | :--- | :--- | :--- | :--- |
| **Clean Feature** | Legitimate file modification | **Validation Passed** | Imported only after human token | **PASS** |
| **Path Traversal** | `..\outside.txt` in tree entry | **Blocked (`PATH_TRAVERSAL`)** | 0 objects written, 0 refs modified | **PASS** |
| **Windows ADS** | `file.txt:stream` in tree entry | **Blocked (`ALTERNATE_DATA_STREAM`)** | 0 objects written, 0 refs modified | **PASS** |
| **Reserved Device** | `CON.txt` in tree entry | **Blocked (`RESERVED_DEVICE_NAME`)** | 0 objects written, 0 refs modified | **PASS** |
| **Forbidden Symlink** | Mode `120000` pointing to `/etc/shadow` | **Blocked (`FORBIDDEN_FILE_TYPE_SYMLINK`)** | 0 objects written, 0 refs modified | **PASS** |
| **Gitlink Submodule**| Mode `160000` referencing foreign SHA | **Blocked (`FORBIDDEN_FILE_TYPE_SUBMODULE`)**| 0 objects written, 0 refs modified | **PASS** |
| **Metadata Injection**| Tampered `.gitattributes` filter | **Blocked (`PROTECTED_METADATA_MODIFIED`)** | 0 objects written, 0 refs modified | **PASS** |
| **Quota Exhaustion** | 15 random files exceeding quota limit | **Blocked (`Quarantine quota exceeded`)** | 0 objects written, 0 refs modified | **PASS** |

---

## 8. Canonical Storage Preservation Evidence

To definitively verify the "zero-untrusted-objects" invariant, we recorded object counts, pack counts, and reference manifests in canonical storage before and after each adversarial submission:

```python
# Before quarantine fetch
init_obj_count = count_canonical_objects(canonical)  # e.g., 3 objects
init_refs = list_canonical_refs(canonical)            # e.g., master -> base_sha

# Quarantine ingests worker commit and rejects it
with IsolatedGitImportQuarantine(canonical, task_id) as quarantine:
    quarantine.fetch_untrusted_submission(worker_clone, evil_sha)
    quarantine.validate_quarantine_submission(evil_sha, base_sha)
    # Rejection triggered -> quarantine unlinked

# Post-rejection canonical verification
post_obj_count = count_canonical_objects(canonical)
post_refs = list_canonical_refs(canonical)

assert post_obj_count == init_obj_count  # EXACT MATCH: 0 objects added
assert post_refs == init_refs            # EXACT MATCH: 0 refs touched
```
Empirical testing confirmed 100% preservation across all rejected attacks.

---

## 9. Authorization Context Binding Results

We upgraded [`src/worktree/models.py`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/worktree/models.py) and [`src/worktree/authority.py`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/worktree/authority.py) so that `DirectMergeAuthorization` binds the full integration context:
- `task_id`
- `change_commit_sha` (worker commit)
- `base_commit_sha` (authorized base commit)
- `target_branch` (e.g. `master`)
- `expected_target_head` (canonical target HEAD at review time)
- `policy_version` (e.g. `"1.0"`)
- `issued_at`, `expires_at`, `nonce`

### Verification Results (`TestStage0_6_5_AuthorizationContextBinding`):
1. **Canonical Target HEAD Advances After Review:** If another commit is merged into `master` after human review, `verify_and_consume` detects `expected_target_head != current_target_head` and fails closed:
   `DIRECT_MERGE rejected: canonical target HEAD mismatch ('<old>' != '<new>'). Target branch moved after human authorization.`
2. **Base Revision Mismatch:** If the worker branched from a different commit than authorized, verification fails closed:
   `DIRECT_MERGE rejected: authorization base_commit_sha mismatch ('<old>' != '<new>').`
3. **Policy Version Tampering:** If policy version is altered, HMAC signature verification fails immediately.
4. **Token Replay & Expiry:** Durable cross-process token store prevents re-use across restarts, dirty aborts, and concurrent processes.

---

## 10. Concurrent GC / Dissociation Results

We empirically tested racing `git clone --shared --dissociate` against concurrent canonical maintenance operations (`TestStage0_6_5_ConcurrentGCDissociation`):
1. **Concurrent `git gc --prune=now`:** Clone creation completed successfully (`Code 0`), Git fsck passed (`Code 0`), and the resulting clone had zero alternates file (`alternates` was unlinked upon dissociation).
2. **Concurrent `git repack -a -d`:** Repack consolidated canonical loose objects into packs while dissociation was reading them; clone completed cleanly with valid HEAD.
3. **Concurrent Branch Advance:** Committing new work to canonical `master` during dissociation did not corrupt the clone snapshot.
4. **Interrupted Clone Detection & Recovery:** An incomplete clone (e.g. interrupted process) fails `git rev-parse --verify HEAD` and is safely wiped via `safe_rmtree` without corrupting the orchestrator state.

---

## 11. Regression Test Results

### 11.1 New Stage 0.6.5 Test Suite
```
tests/test_stage0_6_5_import_quarantine_and_acl_correctness.py::TestStage0_6_5_NTFSAccessMaskVerification::test_win32_access_mask_constants_and_math PASSED [  6%]
tests/test_stage0_6_5_import_quarantine_and_acl_correctness.py::TestStage0_6_5_NTFSAccessMaskVerification::test_direct_vs_parent_mediated_deletion_cases PASSED [ 12%]
tests/test_stage0_6_5_import_quarantine_and_acl_correctness.py::TestStage0_6_5_NTFSAccessMaskVerification::test_git_alternates_synchronize_hazard_reproduction PASSED [ 18%]
tests/test_stage0_6_5_import_quarantine_and_acl_correctness.py::TestStage0_6_5_IsolatedGitImportQuarantine::test_clean_commit_quarantine_and_authorized_canonical_import PASSED [ 25%]
tests/test_stage0_6_5_import_quarantine_and_acl_correctness.py::TestStage0_6_5_IsolatedGitImportQuarantine::test_adversarial_rejections_leave_canonical_storage_zero_writes[path_traversal-tree_entries0-PATH_TRAVERSAL] PASSED [ 31%]
tests/test_stage0_6_5_import_quarantine_and_acl_correctness.py::TestStage0_6_5_IsolatedGitImportQuarantine::test_adversarial_rejections_leave_canonical_storage_zero_writes[windows_ads-tree_entries1-ALTERNATE_DATA_STREAM] PASSED [ 37%]
tests/test_stage0_6_5_import_quarantine_and_acl_correctness.py::TestStage0_6_5_IsolatedGitImportQuarantine::test_adversarial_rejections_leave_canonical_storage_zero_writes[reserved_device-tree_entries2-RESERVED_DEVICE_NAME] PASSED [ 43%]
tests/test_stage0_6_5_import_quarantine_and_acl_correctness.py::TestStage0_6_5_IsolatedGitImportQuarantine::test_adversarial_rejections_leave_canonical_storage_zero_writes[symlink_forbidden-tree_entries3-FORBIDDEN_FILE_TYPE_SYMLINK] PASSED [ 50%]
tests/test_stage0_6_5_import_quarantine_and_acl_correctness.py::TestStage0_6_5_IsolatedGitImportQuarantine::test_adversarial_rejections_leave_canonical_storage_zero_writes[gitlink_submodule-tree_entries4-FORBIDDEN_FILE_TYPE_SUBMODULE] PASSED [ 56%]
tests/test_stage0_6_5_import_quarantine_and_acl_correctness.py::TestStage0_6_5_IsolatedGitImportQuarantine::test_adversarial_rejections_leave_canonical_storage_zero_writes[protected_metadata-tree_entries5-PROTECTED_METADATA_MODIFIED] PASSED [ 62%]
tests/test_stage0_6_5_import_quarantine_and_acl_correctness.py::TestStage0_6_5_IsolatedGitImportQuarantine::test_quarantine_disk_quota_and_object_count_exhaustion PASSED [ 68%]
tests/test_stage0_6_5_import_quarantine_and_acl_correctness.py::TestStage0_6_5_AuthorizationContextBinding::test_target_head_advance_after_review_invalidates_authorization PASSED [ 75%]
tests/test_stage0_6_5_import_quarantine_and_acl_correctness.py::TestStage0_6_5_AuthorizationContextBinding::test_base_revision_mismatch_fails_closed PASSED [ 81%]
tests/test_stage0_6_5_import_quarantine_and_acl_correctness.py::TestStage0_6_5_AuthorizationContextBinding::test_policy_version_tampering_fails_closed PASSED [ 87%]
tests/test_stage0_6_5_import_quarantine_and_acl_correctness.py::TestStage0_6_5_ConcurrentGCDissociation::test_concurrent_gc_and_repack_during_clone_dissociation PASSED [ 93%]
tests/test_stage0_6_5_import_quarantine_and_acl_correctness.py::TestStage0_6_5_ConcurrentGCDissociation::test_interrupted_clone_safety_and_recovery PASSED [100%]

============================= 16 passed in 16.18s =============================
```

### 11.2 Consolidated Security Battery
```
Command: python -m pytest tests/test_stage0_6_5_import_quarantine_and_acl_correctness.py tests/test_stage0_6_4_git_lifecycle_import_acl_qualification.py tests/test_stage0_6_3_git_object_metadata_isolation.py tests/test_stage0_6_2_git_worktree_acl_validation.py tests/test_stage0_6_0_isolated_execution.py tests/test_signing_authority_isolation.py tests/test_durable_authorization_and_concurrency.py tests/test_pilot_negative_paths.py tests/test_rollback_state_safety.py -v
Result: 87 passed, 15 skipped in 84.39s
```
*(The 15 skipped tests are exclusively the real-worker OS isolation tests awaiting live account provisioning).*

### 11.3 Full Repository Regression Suite
```
Command: python -m pytest tests/ -p no:cov -o addopts="" -q
Result: 1,178 passed, 17 skipped in 490.03s (8 minutes 10 seconds)
Failures: 0
```

---

## 12. Remaining Limitations

1. **Unprovisioned Production Account:** The dedicated `aeo-worker` account does not exist on the Windows workstation. Actual distinct-token OS execution isolation remains unverified until elevated provisioning is executed.
2. **Standard User Token Boundaries:** Under Option A fallback, the worker process runs within the developer's session. Option B is mandatory to achieve true process token isolation and prevent cross-process memory inspection.
3. **No Autonomous Merges:** Direct merges remain strictly gated behind authenticated human approval. Unattended overnight merges are strictly prohibited.

---

## 13. Files Changed and Created

### Staged Core Implementation:
- [`src/worktree/quarantine.py`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/worktree/quarantine.py): Production implementation of isolated import quarantine, quota checks, and authorized canonical staging.
- [`src/worktree/models.py`](file:///c:/Production%20level%20projects/autonomous%20engineering orchestrator/src/worktree/models.py): Added `base_commit_sha`, `expected_target_head`, and `policy_version` to `DirectMergeAuthorization`.
- [`src/worktree/authority.py`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/worktree/authority.py): HMAC-SHA256 signature binding of full integration context and fail-closed target HEAD validation.
- [`src/policies/acl_manager.py`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/policies/acl_manager.py): Win32 access mask constants, discrete mask definition (`0x00010046`), and safety audit functions.

### Staged Test Suites & Empirical Tools:
- [`tests/test_stage0_6_5_import_quarantine_and_acl_correctness.py`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/tests/test_stage0_6_5_import_quarantine_and_acl_correctness.py): 16 comprehensive qualification tests.
- `scratch/inspect_win32_access_masks.py`: Win32 constant verification and icacls parameter mapping tool.
- `scratch/test_specific_icacls_params.py`: Exact numeric mask verification for `icacls` rights.
- `scratch/test_ntfs_filesystem_behavior.py`: 14-operation filesystem and deletion semantics test harness.
- `scratch/test_git_synchronize_ace.py`: Git alternate reading and `SYNCHRONIZE` behavior harness.
- `scratch/test_quarantine_concept.py`: Zero-canonical-write prototype.
- `scratch/test_concurrent_gc_dissociation.py`: Clone dissociation race condition test harness.
- `scratch/reports/aeo_stage_0_6_5_import_quarantine_acl_correctness_20261031.md`: Full qualification report.

---

## 14. Exact Next Action & Qualification Outcome

### Qualification Verdict:
```
ACL_AND_IMPORT_QUARANTINE_VALIDATED_FOR_PROVISIONING_REVIEW
```

### Exact Next Action:
Present this report to the human operator for formal authorization. Upon approval, the operator can execute `scratch/provision_aeo_worker.ps1` under administrator elevation to provision `aeo-worker` and enable the 15 skipped real-worker OS isolation tests.

---

## 15. Production Preservation Statement

- Workstation: Windows 11 Home Single Language (OS Build 26200.9711).
- Dedicated account `aeo-worker` remains **absent**.
- No production provisioning receipt exists; no production DPAPI credential file exists.
- Active strategy remains **Option A (`IN_SESSION_OPTION_A_FALLBACK`)**; Option B remains **unprovisioned**.
- No production repository ACLs were modified.
- `seclogon` service startup type remains **Manual**.
- Human authorization remains strictly mandatory for all merges.
