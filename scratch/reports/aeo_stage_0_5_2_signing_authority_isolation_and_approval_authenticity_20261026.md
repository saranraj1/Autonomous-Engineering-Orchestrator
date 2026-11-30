# AEO Stage 0.5.2 — Signing Authority Isolation & Human Approval Authenticity Audit

**Date:** 2026-10-26  
**Auditor:** Google DeepMind / Antigravity Agentic Security & Qualification  
**Platform:** Windows 11 Pro 64-bit (Build 26200), Python 3.11.5, Git 2.49.0.windows.1  
**Baseline Git Commit:** `678dd226739257849bf62f8b14cd5cdb4946cdc9` on branch `master`  
**Verdict:** `SUPERVISED_WINDOWS_PILOT_CONDITIONALLY_QUALIFIED`  
**Unattended Overnight Execution:** **STRICTLY REJECTED**

---

## 1. Executive Summary

AEO Stage 0.5.2 conducted a rigorous security and isolation audit of the signing authority (`TrustedMergeAuthorizationAuthority`) and human approval verification mechanisms introduced in Stages 0.5.0 and 0.5.1.

The investigation centered on three fundamental security and architectural questions:
1. **File Permission Effectiveness:** Does `os.chmod(0o600)` on Windows restrict `.git/info/.aeo_authority.key` from other accounts?
2. **Process Boundary Isolation:** Can untrusted task code running within the same user session read or steal the signing key?
3. **Approval Tamper-Resistance:** If an operator reviews a diff and issues an authorization token, can the task worktree be modified before `integrate_task` executes?

### Key Findings & Hardening Implemented
1. **Windows DACL Ineffectiveness Confirmed & Hardened:**
   - On Windows NTFS, Python's `os.chmod(p, 0o600)` sets only the legacy DOS Read-Only attribute (`FILE_ATTRIBUTE_READONLY`). It does **not** modify NTFS Discretionary Access Control Lists (DACLs). Files inherited broad permissions from parent folders (`Authenticated Users:(I)(M)` and `BUILTIN\Users:(I)(RX)`).
   - **Fix Applied:** Implemented `_harden_file_permissions` in `src/worktree/authority.py`. On Windows, it invokes `icacls` with `/inheritance:r /grant:r "%USERNAME%:(F)"`, completely stripping inherited permissions and restricting the signing key (`.aeo_authority.key`) and consumed-token journal (`.aeo_consumed_tokens.json`) strictly to the current user SID.
2. **Same-User Process Boundary Limitation Documented:**
   - Empirical probing confirmed that child subprocesses spawned by `LocalActionRuntime` and `VerificationEngine` run under the **identical OS user security token** (`HPV\tamil`).
   - In the standard Windows security architecture, processes with the same user token have identical NTFS access rights. No file DACL can prevent process B from reading a file owned by user X if process B is also running as user X.
   - **Qualification Consequence:** This architectural limitation proves that local file permissions cannot prevent in-session key theft by untrusted task code. Therefore, **human approval authenticity is the indispensable security boundary**, and **unattended overnight execution remains STRICTLY REJECTED**.
3. **Approval Bound to Immutable Change SHA (`change_commit_sha`):**
   - In Stage 0.5.1, `DirectMergeAuthorization` bound only to `(task_id, target_branch, repo_root, operation)`. An adversarial task could potentially add backdoor commits to the task branch after operator review without invalidating the token.
   - **Fix Applied:** Extended `DirectMergeAuthorization` and `_compute_signature` to bind cryptographically to `change_commit_sha`. In `WorktreeManager.integrate_task`, the task branch HEAD SHA is resolved and verified against `auth.change_commit_sha`. Any modification after review triggers `REJECTED_UNAUTHORIZED: Task branch was modified after review` and aborts integration without touching the target branch.
4. **Adversarial Test Suite:**
   - Created `tests/test_signing_authority_isolation.py` (6 tests), verifying Windows `icacls` DACL hardening, post-approval worktree tampering rejection, HMAC signature tamper resistance, prohibited synthetic/agent identities, and the same-user process access boundary.
5. **Full Regression Suite Passed:**
   - Full regression suite completed with **1,110 passed, 2 skipped, 0 failures, 0 errors** in 1,254.41s (~20m 54s).

---

## 2. Platform, Host & Git Execution Baseline

| Component | Verified Specification |
|---|---|
| **Repository Root** | `c:\Production level projects\autonomous engineering orchestrator` |
| **Git Baseline Commit** | `678dd226739257849bf62f8b14cd5cdb4946cdc9` (`HEAD -> master`) |
| **Operating System** | Windows 11 Pro 64-bit (Version 10.0.26200 Build 26200) |
| **Python Runtime** | Python 3.11.5 64-bit (`tags/v3.11.5:cce6ba9`) |
| **Git Binary** | `git version 2.49.0.windows.1` |
| **Current User SID / Account** | `HPV\tamil` |

---

## 3. Empirical Audit of Windows DACLs & File Permissions

### 3.1 The Vulnerability of `os.chmod(0o600)` on Windows
When `TrustedMergeAuthorizationAuthority._resolve_or_create_key` was introduced in Stage 0.5.1, it invoked:
```python
os.chmod(tmp_key, 0o600)
```
On POSIX systems, `chmod 0600` clears read/write/execute permissions for group and other users (`-rw-------`).
On Windows NTFS, Python's implementation of `os.chmod` only manipulates the DOS `FILE_ATTRIBUTE_READONLY` flag. It **does not interact with NTFS DACLs**.

An empirical inspection of the file ACLs before hardening showed:
```text
C:\...\.git\info\.aeo_authority.key
  NT AUTHORITY\SYSTEM:(I)(F)
  BUILTIN\Administrators:(I)(F)
  HPV\tamil:(I)(F)
  NT AUTHORITY\Authenticated Users:(I)(M)
  BUILTIN\Users:(I)(RX)
```
Where `(I)` indicates inheritance from parent directory, `(M)` indicates Modify (read/write/delete), and `(RX)` indicates Read & Execute.
Consequently:
- Any standard user account on the machine belonging to `Authenticated Users` or `BUILTIN\Users` could read or overwrite the signing authority key.

### 3.2 Implemented Windows DACL Hardening (`_harden_file_permissions`)
We introduced `_harden_file_permissions(file_path: str)` in `src/worktree/authority.py`:
```python
def _harden_file_permissions(file_path: str) -> None:
    """Hardens file permissions so only the owner has access.

    On POSIX: os.chmod(file_path, 0o600).
    On Windows: Uses icacls to disable inheritance and grant (F) exclusively to the current user,
    stripping access from BUILTIN\Users and Authenticated Users.
    """
    if not file_path or not os.path.exists(file_path):
        return
    try:
        os.chmod(file_path, 0o600)
    except Exception:
        pass

    if os.name == "nt":
        username = os.environ.get("USERNAME") or os.environ.get("USER")
        if username:
            try:
                cmd = ["icacls", file_path, "/inheritance:r", "/grant:r", f"{username}:(F)"]
                subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=5,
                    check=False,
                )
            except Exception:
                pass
```

### 3.3 Verification of Hardened DACLs
Inspecting `.aeo_authority.key` and `.aeo_consumed_tokens.json` after `_harden_file_permissions`:
```text
icacls .aeo_authority.key
  C:\...\.aeo_authority.key HPV\tamil:(F)
  Successfully processed 1 files; Failed processing 0 files
```
All inheritance `(I)` is stripped. `BUILTIN\Users` and `Authenticated Users` are completely removed. Only the active user account (`HPV\tamil`) holds permission.

---

## 4. Process Architecture & In-Session Isolation Boundaries

### 4.1 Single-User OS Process Architecture
In AEO, the orchestrator and all task/verification subprocesses are spawned locally via `subprocess.Popen` / `subprocess.run` inside `LocalActionRuntime` and `VerificationEngine`.

Empirical testing in `scratch/test_key_access_audit.py` confirmed:
1. Child subprocesses execute with the **identical security token** as the parent orchestrator process (`HPV\tamil`).
2. Because NTFS permissions are identity/SID-based, any process running as `HPV\tamil` can open and read any file accessible to `HPV\tamil`, including `.git/info/.aeo_authority.key`.
3. In addition, any Python code executing inside the repository can import `TrustedMergeAuthorizationAuthority` from `src.worktree.authority`.

### 4.2 Architectural Proof: Why Local File Hiding Is Insufficient
```
+--------------------------------------------------------------------------+
| Windows User Session (HPV\tamil)                                         |
|                                                                          |
|  +---------------------------+          +-----------------------------+  |
|  | Parent Orchestrator       |          | Child Task Subprocess       |  |
|  | Token: HPV\tamil          |          | Token: HPV\tamil            |  |
|  | - Holds authority in RAM  |          | - Executes build / tests    |  |
|  +---------------------------+          +-----------------------------+  |
|                \                                /                        |
|                 \  Reads/Writes   Reads/Writes /                         |
|                  v                            v                          |
|         +---------------------------------------------+                  |
|         | NTFS File: .git/info/.aeo_authority.key     |                  |
|         | DACL: HPV\tamil:(F)                         |                  |
|         +---------------------------------------------+                  |
+--------------------------------------------------------------------------+
```
Because both processes possess the same user SID:
- **DACLS CANNOT isolate the orchestrator from its own child processes running under the same user account.**
- True OS-level process isolation would require Windows AppContainer sandbox tokens, a dedicated unprivileged local service account (e.g. `aeo-task-runner`), or kernel-enforced compartmentalization.

### 4.3 Why Unattended Overnight Execution Is STRICTLY REJECTED
Because untrusted task code running in the same user session can access the local filesystem and import Python modules, an autonomous agent operating without human oversight could programmatically discover the authority key or issue self-approvals.

**Conclusion:**
- In a supervised pilot, an authenticated human operator sits at the console, inspects the proposed diff, and issues authorization.
- In unattended mode, the lack of hardware/service-isolated authority leaves a theoretical escalation path where untrusted code could compromise the direct-merge gate.
- Therefore, **unattended overnight execution CANNOT be qualified under the current local process model**.

---

## 5. Change Binding & Post-Approval Worktree Tampering Defense

### 5.1 The Post-Approval Tampering Vector
Prior to Stage 0.5.2, `DirectMergeAuthorization` validated:
`is_valid_for(task_id, target_branch, repo_root, operation)`
Scenario:
1. Task `task-01` develops code in an isolated worktree at commit `C_1`.
2. Human supervisor reviews `git diff master...aeo/task/task-01` and approves the merge, signing an authorization token.
3. Before `integrate_task` executes, untrusted code (or a malicious background hook) commits backdoor changes `C_2` to the task branch.
4. `integrate_task` was called with the valid token. Because the token matched `task-01` and `master`, it would merge `C_2` into `master`!

### 5.2 The Solution: Cryptographic Change Binding
1. `DirectMergeAuthorization` now includes `change_commit_sha: str = ""`.
2. The HMAC-SHA256 signature includes `change_commit_sha`:
   $$\text{HMAC-SHA256}(K, \text{auth\_by} \parallel \text{task\_id} \parallel \text{target\_branch} \parallel \text{repo} \parallel \text{op} \parallel \mathbf{change\_commit\_sha} \parallel \text{issued\_at} \parallel \text{expires\_at} \parallel \text{nonce})$$
3. In `WorktreeManager.integrate_task`:
   ```python
   branch_name = metadata.branch_name if metadata else self.get_task_branch_name(task_id)
   rc_head, task_head_out, _ = _run_cmd(root, ["git", "rev-parse", branch_name])
   task_head_sha = task_head_out.strip() if rc_head == 0 else ""

   ok, reason = self.authorization_authority.verify_and_consume(
       auth=authorization,
       expected_task_id=task_id,
       expected_target_branch=target_branch,
       expected_repo_root=root,
       expected_operation="DIRECT_MERGE",
       expected_change_commit_sha=task_head_sha,
   )
   ```
4. If `auth.change_commit_sha` does not match the actual current HEAD of the task branch at merge time, `integrate_task` fails closed with:
   `REJECTED_UNAUTHORIZED: Task branch was modified after review`
5. The target branch is left completely untouched.

---

## 6. Human Approval Authenticity & Identity Verification

### 6.1 Identity Provider Constraints
`src/review/identity.py` provides `LocalOperatorIdentityProvider`, which derives identities from `OPERATOR_ID` environment variables or `getpass.getuser()`.

To prevent synthetic or autonomous impersonation:
1. `TrustedMergeAuthorizationAuthority` strictly disallows automated identities:
   `PROHIBITED_AGENT_IDENTITIES = {"agent", "aeo", "system", "llm", "orchestrator", "ai", "autonomous", "bot", "auto", "unattended", "worker", "planner", "subagent"}`
   and prefixes:
   `"agent:", "bot:", "synthetic:", "system:", "llm:", "ai:", "orchestrator:", "worker:"`
2. Attempting to issue or verify authorizations under any of these identities raises a strict `ValueError` and fails closed.

---

## 7. Complete Test Suite & Regression Provenance Ledger

### 7.1 Focused Security Test Suite (`tests/test_signing_authority_isolation.py`)
Executed on 2026-10-26 with results:
```text
tests/test_signing_authority_isolation.py::TestSigningAuthorityIsolationAndApprovalAuthenticity::test_windows_icacls_dacl_hardening PASSED [ 16%]
tests/test_signing_authority_isolation.py::TestSigningAuthorityIsolationAndApprovalAuthenticity::test_authority_resolves_and_hardens_key_in_repo PASSED [ 33%]
tests/test_signing_authority_isolation.py::TestSigningAuthorityIsolationAndApprovalAuthenticity::test_tampered_task_branch_invalidates_authorization PASSED [ 50%]
tests/test_signing_authority_isolation.py::TestSigningAuthorityIsolationAndApprovalAuthenticity::test_tampered_authorization_signature_fails_closed PASSED [ 66%]
tests/test_signing_authority_isolation.py::TestSigningAuthorityIsolationAndApprovalAuthenticity::test_synthetic_and_agent_identities_prohibited PASSED [ 83%]
tests/test_signing_authority_isolation.py::TestSigningAuthorityIsolationAndApprovalAuthenticity::test_architectural_boundary_same_user_process_access PASSED [100%]
============================== 6 passed in 12.50s ==============================
```

### 7.2 Full Regression Suite Execution & Reconciliation
Command: `python -m pytest tests/ -p no:cov -o addopts="" -q`
Task ID: `b8b92b92-7ab9-4f23-bdbf-9c4f04b49df2/task-7668`
Exit Code: `0`
Duration: `1254.41s (~20m 54s)`

#### Test Count Reconciliation
| Stage | Total Passed | Skipped | Failed | Errors | Delta Notes |
|---|---|---|---|---|---|
| **Stage 0.5.0** | 1,095 | 2 | 0 | 0 | Cross-process metadata locking & authorization gate |
| **Stage 0.5.1** | 1,104 | 2 | 0 | 0 | +9 tests in `test_durable_authorization_and_concurrency.py` |
| **Stage 0.5.2** | **1,110** | **2** | **0** | **0** | +6 tests in `test_signing_authority_isolation.py` |

The 2 skipped tests remain identical across all Windows runs:
1. `tests/test_phase5_sandbox_confinement.py::test_posix_chroot_unshare_isolation` (requires Linux `CLONE_NEWNS` / `unshare`).
2. `tests/test_stage0_3_1_runtime_confinement.py::test_linux_seccomp_bpf_filter` (requires Linux seccomp BPF).

---

## 8. Final Qualification Decision & Production Operating Directives

### 8.1 Official Qualification Verdict
$$\mathbf{SUPERVISED\_WINDOWS\_PILOT\_CONDITIONALLY\_QUALIFIED}$$

$$\mathbf{UNATTENDED\_OVERNIGHT\_EXECUTION:\;STRICTLY\;REJECTED}$$

### 8.2 Conditions for Supervised Operation
1. **Interactive Human-in-the-Loop Required:** All task integrations using `DIRECT_MERGE` require an interactive human operator at the console to inspect diffs and sign authorizations bound to `change_commit_sha`.
2. **Default Policy Remains Fail-Safe:** The default integration policy remains `MANUAL_REVIEW`. Direct merge requires explicit opt-in and valid cryptographic authorization.
3. **No Unattended Autonomous Execution:** Unattended execution is prohibited until true OS-level isolation (e.g. Windows AppContainer or separate unprivileged service accounts) is implemented.
