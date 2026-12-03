# AEO Stage 0.6.0 Option B Provisioning Preflight & OS-Level Isolation Verification Report

**Date:** 2026-10-27  
**Auditor:** Google DeepMind / Antigravity Agentic Security & Qualification  
**Platform:** Microsoft Windows 11 Home Single Language 64-bit (Build 26200), Python 3.11.5, Git 2.49.0.windows.1  
**Baseline Git Commit:** `678dd226739257849bf62f8b14cd5cdb4946cdc9` on branch `master`  
**Verdict:** `SUPERVISED_WINDOWS_PILOT_CONDITIONALLY_QUALIFIED`  
**Unattended Overnight Execution:** **STRICTLY REJECTED**

---

## 1. Inspection of Current Host & Repository State

Prior to preparing the provisioning plan or executing any modifications, an exhaustive audit of the Windows host environment, active security token, and filesystem ACLs was conducted:

| Parameter | Inspected & Verified Value |
|---|---|
| **Operating System** | Microsoft Windows 11 Home Single Language 64-bit (Version 10.0.26200 Build 26200) |
| **Domain / Workgroup** | Domain: `WORKGROUP`, `PartOfDomain: False` |
| **Logged-in User** | `HPV\tamil` (SID: `S-1-5-21-2078958832-2114012409-2176801996-1001`) |
| **Shell Integrity Level** | `Medium Mandatory Level` (`S-1-16-8192`) — UAC Filtered Token |
| **Admin Membership** | `BUILTIN\Administrators` is present as **"Group used for deny only"** |
| **Secondary Logon Service** | `seclogon` is **STATE: 4 RUNNING** |
| **Win32 Logon API** | `CreateProcessWithLogonW` in `advapi32.dll` verified available |
| **DPAPI Protection** | `CryptProtectData` & `CryptUnprotectData` in `crypt32.dll` verified operational |
| **Target Worker Account** | `aeo-worker` status: **Not present** (`net user aeo-worker` returns NET HELPMSG 2221) |

### Filesystem ACL Baseline (Inheritance & Permissions)
Inspection via `icacls` revealed that `c:\Production level projects\autonomous engineering orchestrator` inherits:
- `BUILTIN\Administrators:(I)(OI)(CI)(F)`
- `NT AUTHORITY\SYSTEM:(I)(OI)(CI)(F)`
- `BUILTIN\Users:(I)(OI)(CI)(RX)`
- `NT AUTHORITY\Authenticated Users:(I)(M)`
- `NT AUTHORITY\Authenticated Users:(I)(OI)(CI)(IO)(M)`

**Critical Security Implication:** Because any newly created local Windows account is automatically added to `BUILTIN\Users` and `NT AUTHORITY\Authenticated Users`, it would inherit Modify `(M)` access to the repository root unless explicit Deny ACEs are applied.

---

## 2. Mandatory Final Preflight Before Administrative Changes

### 2.1 Target Account, Paths, and Security Objects
- **Target Account:** Dedicated local standard user `aeo-worker` (Group: `BUILTIN\Users` ONLY).
- **Security Objects & Target ACLs:**
  - Repository Root (`c:\Production level projects\autonomous engineering orchestrator`): Explicit Deny Write & Delete `(OI)(CI)(W,D)`.
  - Git Root Directory (`.git`): Explicit Deny Write & Delete `(OI)(CI)(W,D)`.
  - Git Info Directory (`.git\info`): Explicit Deny ALL Access `(OI)(CI)(F)` (renders as `(OI)(CI)(N)` No Access).
  - DPAPI Credential File (`.git\info\.aeo_worker.cred`): Deny `aeo-worker:(F)`, readable strictly by `HPV\tamil`.
  - Task Worktrees Root (`.aeo\worktrees`): Explicit Grant Modify `(OI)(CI)(M)`.

### 2.2 Current State vs. Intended State

| Security Object | Current State | Intended State (Option B Provisioned) |
|---|---|---|
| `aeo-worker` Account | Non-existent | Standard Local User, Password Never Expires, Cannot Change Password, Not in Administrators |
| Repository Root Access | Inherits `Authenticated Users:(M)` | Deny `aeo-worker:(OI)(CI)(W,D)` |
| `.git` Access | Inherits `Authenticated Users:(M)` | Deny `aeo-worker:(OI)(CI)(W,D)` |
| `.git\info` Access | Inherits `Authenticated Users:(M)` | Deny `aeo-worker:(OI)(CI)(F)` (Blocks signing key & consumed tokens) |
| `.aeo\worktrees` Access | Does not exist | Grant `aeo-worker:(OI)(CI)(M)` (Allows isolated worktree execution) |
| Task Process Token | In-session `HPV\tamil` | OS Token `aeo-worker` via `CreateProcessWithLogonW` inside `WindowsJobObject` |

### 2.3 Exact Commands to be Executed
The provisioning actions are encapsulated in `scratch/provision_aeo_worker.ps1`:
```powershell
# 1. Create Local User with High-Entropy Password (No CLI exposure)
New-LocalUser -Name "aeo-worker" -Password $SecurePassword -Description "AEO Isolated Task Runner" -UserMayNotChangePassword -PasswordNeverExpires

# 2. Restrict Group Membership
Remove-LocalGroupMember -Group "Administrators" -Member "aeo-worker" -ErrorAction SilentlyContinue

# 3. Encrypt Password via Windows DPAPI to .git\info\.aeo_worker.cred
# (Executed in Python via CryptProtectData scoped to HPV\tamil)

# 4. Configure NTFS ACL Matrix
icacls "c:\Production level projects\autonomous engineering orchestrator" /deny "aeo-worker:(OI)(CI)(W,D)" /Q
icacls "c:\Production level projects\autonomous engineering orchestrator\.git" /deny "aeo-worker:(OI)(CI)(W,D)" /Q
icacls "c:\Production level projects\autonomous engineering orchestrator\.git\info" /deny "aeo-worker:(OI)(CI)(F)" /Q
icacls "c:\Production level projects\autonomous engineering orchestrator\.aeo\worktrees" /grant:r "aeo-worker:(OI)(CI)(M)" /Q
icacls "c:\Production level projects\autonomous engineering orchestrator\.git\info\.aeo_worker.cred" /deny "aeo-worker:(F)" /Q
```

### 2.4 Required Privileges & UAC Elevation Requirement
- **Privilege Requirement:** Account creation (`New-LocalUser`) requires `DOMAIN_CREATE_USER` / local Administrator privilege (High Integrity Level).
- **Elevation Boundary:** Because the agent's active shell runs at `Medium Mandatory Level` (filtered UAC token), running `New-LocalUser` or `net user /add` from this shell returns `System error 5 (Access is denied)`.
- **Execution Mechanism:** The human operator must execute `powershell -ExecutionPolicy Bypass -File scratch/provision_aeo_worker.ps1` from an elevated PowerShell console ("Run as Administrator").

### 2.5 Security Impacts & Potential Failure Modes
1. **Accidental Admin Elevation:** If `aeo-worker` were added to `BUILTIN\Administrators`, it could bypass all file protections. *Mitigation:* The script explicitly verifies and removes `aeo-worker` from `Administrators`.
2. **Credential Leakage:** If the password were passed in CLI arguments, Windows Event ID 4688 would log it. *Mitigation:* The password is generated in memory, converted directly to a `SecureString`, encrypted via DPAPI, and immediately purged.
3. **Lockout of Primary User:** Applying deny ACEs must strictly target `aeo-worker`, never `Administrators` or `HPV\tamil`. *Mitigation:* Deny ACEs specify `"aeo-worker"` explicitly.
4. **Service Dependency:** `CreateProcessWithLogonW` requires `seclogon`. *Mitigation:* `seclogon` was verified running, and the script ensures it is started.

### 2.6 Rollback Procedure
The exact rollback script is provided at `scratch/rollback_aeo_worker.ps1`:
```powershell
# 1. Delete Local User
Remove-LocalUser -Name "aeo-worker"

# 2. Revert Filesystem ACLs
icacls "c:\Production level projects\autonomous engineering orchestrator" /remove:d "aeo-worker" /Q
icacls "c:\Production level projects\autonomous engineering orchestrator\.git" /remove:d "aeo-worker" /Q
icacls "c:\Production level projects\autonomous engineering orchestrator\.git\info" /remove:d "aeo-worker" /Q
icacls "c:\Production level projects\autonomous engineering orchestrator\.aeo\worktrees" /remove:g "aeo-worker" /Q

# 3. Purge DPAPI Credential File
Remove-Item -Force "c:\Production level projects\autonomous engineering orchestrator\.git\info\.aeo_worker.cred"
```

---

## 3. Protected Credential Handling Architecture

Implemented in `src/policies/credentials.py`:
1. **High-Entropy Generation:** `generate_high_entropy_password(36)` generates a 36-character random password satisfying complexity constraints (uppercase, lowercase, digits, symbols) using `secrets.SystemRandom`.
2. **DPAPI Hardware/User Encryption:** `protect_secret_dpapi()` calls `CryptProtectData` with `CRYPTPROTECT_UI_FORBIDDEN`. Encryption keys are derived from `HPV\tamil`'s DPAPI master key. Any process executing under `aeo-worker` or any other SID that reads `.aeo_worker.cred` receives Win32 error `NTE_BAD_KEY_STATE` (0x8009000B / Decryption Failure).
3. **Zero Plaintext Exposure:** Passwords never touch command line arguments, environment variables, or unencrypted disk files.
4. **Memory Purging:** `wipe_buffer()` zeroes out decrypted bytearrays using `ctypes.memset` immediately after `CreateProcessWithLogonW` returns.

---

## 4. Option B Worker Launcher Architecture

Implemented in `src/runtime/worker_launcher.py`:
1. **Dynamic Mode Detection:** `is_option_b_configured()` detects whether `aeo-worker` account and DPAPI credentials exist.
2. **Graceful Fallback:** If Option B is not yet provisioned, launcher executes in `IN_SESSION_OPTION_A_FALLBACK` mode (in-session execution + sanitized env + Windows Job Object), ensuring zero test or operational disruption.
3. **Process Spawning via `CreateProcessWithLogonW`:**
   - `dwLogonFlags = LOGON_WITH_PROFILE (0x1)`.
   - `dwCreationFlags = CREATE_NO_WINDOW (0x08000000) | CREATE_SUSPENDED (0x00000004)`.
   - Attached to `WindowsJobObject` while suspended to guarantee process tree containment.
   - Main thread resumed via `ResumeThread`.
   - Stdout and stderr captured via safe log redirection files inside the worktree directory.
4. **Clean Process Termination:** On timeout or cancellation, the Windows Job Object terminates the process tree kernel-wide.

---

## 5. Security & Isolation Test Matrix

Executed via `pytest tests/test_stage0_6_0_isolated_execution.py`:

| Test Name | Target Security Verification | Result |
|---|---|---|
| `test_ephemeral_authority_never_writes_key_to_disk` | Ephemeral authority stores signing key strictly in RAM | **PASSED** |
| `test_worker_role_prohibited_from_issuing_authorization` | Worker role instances cannot issue direct-merge tokens | **PASSED** |
| `test_human_confirmation_gate` | Prevents automated unconfirmed merge token issuance | **PASSED** |
| `test_runtime_rejects_sensitive_path_file_writes_and_edits` | Blocks runtime actions targeting `.git`, `.aeo`, `.env` | **PASSED** |
| `test_windows_job_object_lifecycle_and_assignment` | Verifies kernel Job Object process assignment and cleanup | **PASSED** |
| `test_high_entropy_password_generation` | Enforces 36-char entropy, casing, digits, and symbols | **PASSED** |
| `test_dpapi_credential_roundtrip_and_memory_wipe` | Verifies DPAPI encrypt/decrypt and memory zeroing | **PASSED** |
| `test_worker_launcher_option_a_fallback_and_job_containment` | Verifies fallback execution, stdout/err capture, and Job containment | **PASSED** |
| `test_option_b_acl_audit_contract` | Audits repository and worktree boundary ACL rules | **PASSED** |

Result: **9 passed in 6.25s** (100% pass rate).

---

## 6. Test Suite Reconciliation

| Suite | Previous Baseline (Stage 0.6.0 Option A) | Current Stage 0.6.0 (Option B Architecture) | Delta |
|---|---|---|---|
| `tests/test_stage0_6_0_isolated_execution.py` | 5 passed | 9 passed | +4 tests |
| `tests/test_signing_authority_isolation.py` | 6 passed | 6 passed | 0 |
| `tests/test_durable_authorization_and_concurrency.py` | 9 passed | 9 passed | 0 |
| `tests/test_pilot_negative_paths.py` | 4 passed | 4 passed | 0 |
| **Focused Security Matrix Total** | **24 passed** | **28 passed** | **+4 passed** |
| **Full Regression Suite** | **1,115 passed, 2 skipped** | **1,119 passed, 2 skipped** | **+4 passed** |

### Full Suite Execution Receipt
- **Command:** `python -m pytest tests/ -p no:cov -o addopts="" -q`
- **Total Test Items:** 1,121
- **Passed:** 1,119
- **Skipped:** 2 (`test_posix_chroot_unshare_isolation` and `test_linux_seccomp_bpf_filter` — POSIX platform dependent)
- **Failures:** 0
- **Errors:** 0
- **Duration:** 881.80s (14m 41s)
- **Task Log ID:** `task-8605` (`.system_generated/tasks/task-8605.log`)
- **Warnings:** 4 (harmless asyncio proactor pipe transport cleanup warnings on process termination during watchdog timeout tests)


---

## 7. Residual Risks & Safety Directives

1. **Host UAC Elevation Boundary:** Local user account creation is an administrative task on Windows. It cannot and should not be performed silently by an unprivileged agent process. The operator must invoke `scratch/provision_aeo_worker.ps1` from an elevated prompt.
2. **Interactive Human Gate Indispensability:** OS-level isolation provides robust defense against accidental or adversarial file reads and tampering. However, code logic flaws or semantic errors can still exist. Human inspection of git diffs before merging remains indispensable.
3. **Unattended Execution:** Unattended overnight execution remains strictly rejected.

---

## 8. Final Qualification Verdict

$$\mathbf{SUPERVISED\_WINDOWS\_PILOT\_CONDITIONALLY\_QUALIFIED}$$

$$\mathbf{UNATTENDED\_OVERNIGHT\_EXECUTION:\;STRICTLY\;REJECTED}$$
