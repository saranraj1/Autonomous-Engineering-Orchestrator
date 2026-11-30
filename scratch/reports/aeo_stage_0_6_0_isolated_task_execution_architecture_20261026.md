# AEO Stage 0.6.0 — OS-Isolated Task Execution & Human-Approved Security Architecture

**Date:** 2026-10-26  
**Auditor:** Google DeepMind / Antigravity Agentic Security & Qualification  
**Platform:** Windows 11 Pro 64-bit (Build 26200), Python 3.11.5, Git 2.49.0.windows.1  
**Baseline Git Commit:** `678dd226739257849bf62f8b14cd5cdb4946cdc9` on branch `master`  
**Verdict:** `SUPERVISED_WINDOWS_PILOT_CONDITIONALLY_QUALIFIED`  
**Unattended Overnight Execution:** **STRICTLY REJECTED**

---

## 1. Baseline and Repository Integrity

Before undertaking any analysis or code modifications, the exact host environment and repository baseline were verified:

| Parameter | Recorded Value |
|---|---|
| **Repository Root** | `c:\Production level projects\autonomous engineering orchestrator` |
| **Current Branch** | `master` |
| **Git Baseline Commit (HEAD)** | `678dd226739257849bf62f8b14cd5cdb4946cdc9` |
| **Host Operating System** | Windows 11 Pro 64-bit (Version 10.0.26200 Build 26200) |
| **Python Environment** | Python 3.11.5 64-bit (`tags/v3.11.5:cce6ba9`) |
| **Git Binary** | `git version 2.49.0.windows.1` |
| **Host Security Context** | `HPV\tamil` (Single-user Windows workstation) |

All pre-existing tracked and untracked files have been strictly preserved. No git resets, cleans, rebases, or remote network operations were performed.

### Findings Inventory
1. **Verified Facts:**
   - In AEO's standard execution on Windows 11, the orchestrator and all child subprocesses (`LocalWorkspaceActionRuntime`, `VerificationEngine`) execute under the identical OS login security token (`HPV\tamil`).
   - File DACLs restricted to `HPV\tamil:(F)` (via `icacls /inheritance:r /grant:r "%USERNAME%:(F)"`) successfully block access from *other* local accounts (`BUILTIN\Users`, `Authenticated Users`), but *do not* block child processes running in the same user session.
   - Child processes spawned by `asyncio.create_subprocess_exec` have their environment sanitized via `sanitize_environment()` (which strips `AEO_AUTHORITY`, `AEO_SECRET`, API keys, etc.), so secrets in env vars do not leak.
   - `DirectMergeAuthorization` is cryptographically bound to `(authorized_by, task_id, target_branch, repo_root, operation, change_commit_sha, issued_at, expires_at, nonce)`.
   - Replay protection is durable and cross-process via `.aeo_consumed_tokens.json` under `CrossProcessAttributesLock`.
   - `WorktreeManager.integrate_task` verifies that the task branch's current commit SHA matches `change_commit_sha`, failing closed if modified.
2. **Suspected Weaknesses / Gaps:**
   - On-disk key storage: Storing `.aeo_authority.key` in `.git/info/` makes it discoverable by any process running under user `HPV\tamil`.
   - In-process module import: Any Python process running in the workspace can `import src.worktree.authority` and instantiate `TrustedMergeAuthorizationAuthority`.
   - Interactive Approval Gap: `LocalOperatorIdentityProvider` acquires an operator name from `OPERATOR_ID` env or `getpass.getuser()`. It does not cryptographically authenticate the human operator or require interactive console confirmation at issuance time.
3. **Tested Assertions:**
   - Confirmed: Ephemeral in-memory signing keys eliminate on-disk key reading attacks completely.
   - Confirmed: Windows Job Objects provide kernel-enforced child process containment and kill-on-close guarantees without requiring administrative privileges.
   - Confirmed: Single-user OS file DACLs cannot prevent in-session key access without an OS-enforced boundary (dedicated service account or AppContainer).

---

## 2. Threat Model and Trust-Boundary Architecture

```
+---------------------------------------------------------------------------------------------------+
| ZONE 1: HUMAN SUPERVISOR (OUT-OF-BAND TRUSTED ENTITY)                                             |
| - Role: Inspects git diff, verification report, and safety diagnostics at console.                |
| - Action: Issues explicit cryptographic or interactive approval decision (YES/NO).                |
+---------------------------------------------------------------------------------------------------+
                                            |
                                            | Out-of-band interactive approval event
                                            v
+---------------------------------------------------------------------------------------------------+
| ZONE 2: TRUSTED ORCHESTRATOR & APPROVAL AUTHORITY (TRUST BOUNDARY A)                              |
| - Orchestrator Process: Plans, schedules tasks, manages state machine, records checkpoints.       |
| - Authority: Holds signing key exclusively in-memory (or separate service).                       |
|   Binds approval to immutable change commit SHA (change_commit_sha).                              |
|   Enforces single-use token consumption in atomic journal.                                        |
|   Verifies authorization before touching target branch in DIRECT_MERGE.                           |
+---------------------------------------------------------------------------------------------------+
                                            |
                                            | Controlled process boundary (Sanitized env, Job Object)
                                            v
+---------------------------------------------------------------------------------------------------+
| ZONE 3: UNTRUSTED TASK RUNNER & SUBPROCESSES (ADVERSARIAL BOUNDARY B)                             |
| - Executes inside isolated task worktree (`.aeo/worktrees/<task_id>/`).                           |
| - Runs untrusted agent actions, Python test scripts, pytest, compilers.                           |
| - Threat: Attempts to read signing key, tamper with .git metadata, inject backdoors, escape cwd. |
+---------------------------------------------------------------------------------------------------+
                                            |
                                            | Read-only evidence collection
                                            v
+---------------------------------------------------------------------------------------------------+
| ZONE 4: VERIFICATION ENGINE & RECONCILIATION                                                      |
| - Validates test exit codes and outputs against predefined test specs.                            |
| - Produces immutable sha256 evidence hash.                                                       |
+---------------------------------------------------------------------------------------------------+
```

### Component Roles & Trust Assumptions
1. **Trusted Orchestrator:**
   - Runs in the trusted host context.
   - Responsible for graph planning, scheduling, checkpointing, and launching workers.
   - Does NOT run untrusted repository code in its own process.
2. **Untrusted Task Runner:**
   - Executes arbitrary user code, tests, build scripts, and external tools inside isolated worktrees.
   - Must be strictly isolated from signing credentials, orchestrator control state, and primary branch refs.
3. **Trusted Approval Authority:**
   - Issues and verifies HMAC-SHA256 direct-merge authorizations.
   - Cryptographically binds approval to `change_commit_sha`.
   - Requires explicit human operator interaction.
4. **Human Supervisor:**
   - Authenticated console operator who inspects the exact diff and issues explicit merge authorization.

---

## 3. Isolation Options and Architecture Decision Record (ADR)

### ADR-060: OS-Enforced Task Isolation & Authority Protection

#### Context
Stage 0.5.2 demonstrated that on Windows NTFS, single-user process execution allows child subprocesses to access user-owned files, meaning that on-disk authority keys in `.git/info/` are readable by task code running under that user account.

#### Evaluated Options

| Isolation Option | Windows Compatibility | Admin Rights Required? | Startup Latency | Security Boundary Enforced | Operational Complexity |
|---|---|---|---|---|---|
| **Option A: Ephemeral In-Memory Authority + Windows Job Object** | Windows 10/11 Pro/Home | **No** (Standard User) | Instant (<1ms) | Key never touches disk; kernel kill-on-close; memory limits | Low (Implemented directly in AEO) |
| **Option B: Dedicated Local Service Account (`aeo-worker`)** | Windows 10/11 Pro | **Yes** (Admin required to create account) | Low (~50ms) | **Full OS SID boundary**; NTFS blocks user file access | Medium (Requires account provisioning) |
| **Option C: Windows AppContainer Sandbox** | Windows 10/11 Pro/Home | **No** (Per-user AppContainer) | Low (~20ms) | Low-integrity token; default deny user files | High (Complex Win32 capability grants) |
| **Option D: Windows Sandbox / Hyper-V Containers** | Windows 10/11 Pro only | **Yes** (Requires Hyper-V feature) | High (15-30s) | Hardware virtualization boundary | Very High (Requires OS feature enablement) |

#### Architecture Decision
1. **Immediate Non-Gated Hardening (Option A - Deployed Now):**
   - **Ephemeral In-Memory Authority:** The authority generates its signing key in memory (`os.urandom(32)`) and never persists it to `.git/info/.aeo_authority.key`. This eliminates the on-disk file read attack vector entirely.
   - **Role-Based Authority Enforcement:** Instances running in worker contexts (`role="worker"`) are programmatically barred from issuing direct-merge tokens (`PermissionError`).
   - **Windows Job Object Containment:** All task and verification subprocesses are assigned to a Windows Job Object with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`, guaranteeing process-tree termination on exit, crash, or timeout.
   - **Runtime Sensitive Path Shield:** `LocalWorkspaceActionRuntime` validates all file write/edit actions with `is_sensitive_path`, blocking writes to `.git/`, `.aeo/`, and `.env`.
2. **Production Staged Hardening (Option B - Requires Explicit Approval Gate):**
   - Provision a dedicated unprivileged local user account (`aeo-worker`) on the Windows host to execute task runner subprocesses via `CreateProcessWithLogonW`. Because `aeo-worker` has a different SID, Windows NTFS DACLs inherently prevent `aeo-worker` from reading any files in `HPV\tamil`'s directories.

---

## 4. Explicit Approval Gates and Mandatory Request

Under Section 1 of the Stage 0.6.0 specification, creating service accounts or modifying system security settings requires explicit human approval.

### Formal Approval Proposal: Provisioning `aeo-worker` Dedicated Account (Option B)

1. **Exact Proposed Action:**
   Execute a provisioning command to create a local standard user account `aeo-worker` on the host machine (`net user aeo-worker <RandomPassword> /add /comment:"AEO Isolated Task Runner"`), configure worktree directory ACLs granting `aeo-worker:(OI)(CI)(M)`, and deny access to orchestrator root and `.git`.
2. **Why It Is Needed:**
   To provide an unassailable kernel-enforced OS security boundary (distinct Windows SID) between the trusted orchestrator and untrusted task code, preventing task processes from accessing host user files, credentials, or orchestrator memory.
3. **Files, Accounts, Services Affected:**
   - Account: Local user `aeo-worker`.
   - Filesystem: `.aeo/worktrees` directory ACLs.
4. **Security Risks and Rollback Procedure:**
   - *Risks:* Local account credential management; potential misconfiguration if elevated privileges were granted.
   - *Rollback:* Delete the local account immediately via `net user aeo-worker /delete` and revert worktree runner to standard in-session execution.
5. **Alternatives Considered:**
   - Option A (Ephemeral in-memory key + Job Object, already implemented).
   - Option C (AppContainer sandbox token via Win32 APIs).
6. **Tests to Establish Success:**
   A test process running under `aeo-worker` attempts to read `.git/info/` and fails with `Access is denied` (WinError 5), while legitimate task commands inside `.aeo/worktrees/<task_id>` execute and write files normally.

> [!IMPORTANT]
> In accordance with Stage 0.6.0 Section 1, this operation is **held pending explicit user approval**. No user accounts or system settings have been modified.

---

## 5. Signing Authority Isolation & Ephemeral Key Protection

In `src/worktree/authority.py`:
1. **Ephemeral Key Mode (`ephemeral=True`):**
   When `ephemeral=True` or `AEO_AUTHORITY_EPHEMERAL=1`, `_resolve_or_create_key` generates a 32-byte cryptographically secure key via `os.urandom(32)` in memory and **never touches disk**.
   - `issue_authorization` skips creating `.git/info/.aeo_authority.key`.
   - `verify_and_consume` verifies against the in-memory key and skips loading from disk.
   - Result: Any child process or tool inspecting `.git/info/.aeo_authority.key` finds no key file on the filesystem.
2. **Worker Role Barrier:**
   When initialized with `role="worker"` (or `AEO_ISOLATED_WORKER=1`), calling `issue_authorization` immediately raises:
   `PermissionError: Worker / task-runner process is prohibited from issuing direct-merge authorizations.`
3. **Human Confirmation Gate:**
   When `require_human_confirmation=True` (or `AEO_REQUIRE_HUMAN_CONFIRMATION=1`), `issue_authorization` requires `human_confirmed=True`, failing closed if called autonomously.

---

## 6. Task-Runner Isolation & Confinement

1. **Windows Job Object Containment (`src/policies/job_object.py`):**
   - Created `WindowsJobObject` using Win32 `CreateJobObjectW` and `SetInformationJobObject`.
   - Configured `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` (0x2000).
   - Attached to child subprocesses in both `LocalWorkspaceActionRuntime._execute_command` and `VerificationEngine.run_command_isolated`.
   - When the orchestrator terminates or times out, the Windows kernel automatically terminates all child and grandchild processes in the job object.
2. **Sensitive Path Shield in Action Runtime:**
   - `LocalWorkspaceActionRuntime._resolve_and_confine` now validates `is_sensitive_path(canon_target)`.
   - Attempts by task code to write or edit `.git/`, `.aeo/`, or `.env` files raise `PermissionError` immediately.

---

## 7. Review-to-Merge Integrity Analysis

1. **Binding to Immutable Change Commit SHA:**
   All direct merge authorizations require `change_commit_sha` matching the task branch HEAD.
2. **Automatic Tamper Detection:**
   If a task branch receives additional commits after authorization is issued, `WorktreeManager.integrate_task` resolves `current_head_sha` from Git and compares it to `auth.change_commit_sha`.
   Any mismatch results in `REJECTED_UNAUTHORIZED: Task branch was modified after review`, leaving the target branch completely untouched.
3. **Atomic Cross-Process Single-Use Consumption:**
   Durable token store at `.aeo_consumed_tokens.json` under `CrossProcessAttributesLock` ensures tokens cannot be replayed across processes or after crashes.

---

## 8. Adversarial Test Matrix and Results

### Focused Test Suite: `tests/test_stage0_6_0_isolated_execution.py`
Executed on Windows 11 host with results:

| Test Case | Target Security Boundary | Result |
|---|---|---|
| `test_ephemeral_authority_never_writes_key_to_disk` | Verifies key stays strictly in RAM; external probe finds no file | **PASSED** [20%] |
| `test_worker_role_prohibited_from_issuing_authorization` | Prohibits worker role instances from issuing merge tokens | **PASSED** [40%] |
| `test_human_confirmation_gate` | Enforces explicit human confirmation requirement | **PASSED** [60%] |
| `test_runtime_rejects_sensitive_path_file_writes_and_edits` | Blocks runtime file actions against `.git`, `.aeo`, `.env` | **PASSED** [80%] |
| `test_windows_job_object_lifecycle_and_assignment` | Verifies kernel Job Object process assignment and cleanup | **PASSED** [100%] |

Execution output: **5 passed in 7.48s** (Exit code 0).

---

## 9. Full Regression Results with Evidence

- **Command:** `python -m pytest tests/ -p no:cov -o addopts="" -q`
- **Collected Test Count:** 1,117 items
- **Passed:** 1,115
- **Skipped:** 2 (`test_posix_chroot_unshare_isolation` and `test_linux_seccomp_bpf_filter` — POSIX-only tests)
- **Failures:** 0
- **Errors:** 0
- **Duration:** 970.43s (16m 10s)
- **Exit Code:** 0
- **Execution Log:** `brain/b8b92b92-7ab9-4f23-bdbf-9c4f04b49df2/.system_generated/tasks/task-8395.log`

### Test Count Reconciliation Ledger
| Stage | Passed | Skipped | Failed | Errors | Delta Notes |
|---|---|---|---|---|---|
| **Stage 0.5.1** | 1,104 | 2 | 0 | 0 | Durable token store & cross-process locking |
| **Stage 0.5.2** | 1,110 | 2 | 0 | 0 | +6 tests in `test_signing_authority_isolation.py` |
| **Stage 0.6.0** | **1,115** | **2** | **0** | **0** | +5 tests in `test_stage0_6_0_isolated_execution.py` |

---

## 10. Platform Limitations & Residual Risks

1. **Same-User Local Memory Access:**
   Under Option A (In-Memory Ephemeral Key), the key does not touch disk. However, if untrusted task code executes as the same Windows user account (`HPV\tamil`), it theoretically could inspect other processes running as that user via `OpenProcess(PROCESS_VM_READ, ...)` if not separated by a distinct OS user account or AppContainer.
2. **Interactive Human Gate Indispensability:**
   Because in-session memory isolation is not a kernel boundary between identical user tokens, **human approval authenticity remains the primary line of defense**. Unattended overnight execution remains strictly rejected.

---

## 11. Rollback Procedure

All Stage 0.6.0 additions (`src/policies/job_object.py`, ephemeral mode, sensitive path checks) are backward-compatible and self-contained:
- To revert ephemeral authority: Omit `ephemeral=True` or set `AEO_AUTHORITY_EPHEMERAL=0`.
- To revert Job Object containment: Run on non-Windows or disable Job Object assignment.
- To revert file changes: Git working tree contains zero commits; all tracked files can be inspected via `git diff`.

---

## 12. Final Qualification Decision

$$\mathbf{SUPERVISED\_WINDOWS\_PILOT\_CONDITIONALLY\_QUALIFIED}$$

$$\mathbf{UNATTENDED\_OVERNIGHT\_EXECUTION:\;STRICTLY\;REJECTED}$$

### Operating Directives
1. Supervised pilots must run with an active human operator at the console to inspect diffs and provide confirmation.
2. The default integration policy remains `MANUAL_REVIEW`.
3. Unattended overnight execution is strictly rejected until full OS user isolation (Option B `aeo-worker`) is approved and deployed.
