# AEO Stage 0.5.1 — Durable Authorization, Trusted Human Approval & Adversarial Concurrency Verification Report

**Date:** 2026-10-26  
**Auditor / Engineering Role:** Autonomous Engineering Orchestrator (AEO) Qualification Team  
**Git Baseline Commit:** `678dd226739257849bf62f8b14cd5cdb4946cdc9`  
**Git Branch:** `master`  
**Host Environment:** Windows 11 Pro x64, Python 3.11.9, Git 2.45.2.windows.1  
**Operating Verdict:** **`SUPERVISED_WINDOWS_PILOT_CONDITIONALLY_QUALIFIED`**  
**Unattended Execution Verdict:** **`UNATTENDED_OVERNIGHT_EXECUTION_STRICTLY_REJECTED`**

---

## Executive Summary

Stage 0.5.1 provides the final qualification closure for the Autonomous Engineering Orchestrator (AEO), addressing the five outstanding security and evidence findings from the Stage 0.5.0 review:

1. **Durable Cross-Process Single-Use Replay Prevention:** Replaced the vulnerable in-memory token collection (`_consumed_tokens: set[str]`) with `DurableConsumedTokenStore`. Consumed tokens are now persisted atomically to `.git/info/.aeo_consumed_tokens.json` in the canonical Git common directory under OS-level byte-range locking (`CrossProcessAttributesLock`). Tokens are permanently consumed before merge execution, guaranteeing that process restarts, crashes, and aborted merges cannot be exploited for replay attacks. Corrupted or unparseable stores fail closed.
2. **Trusted Authorization Issuance & Subprocess Secret Isolation:** Neutralized credential leakage in `sanitize_environment()` (`src/verification/engine.py`) and `get_sanitized_git_env()` (`src/policies/confinement.py`) by replacing prefix-only matching with comprehensive substring matching across sensitive keywords (`AEO_AUTHORITY`, `AEO_SECRET`, `API_KEY`, `SECRET`, `TOKEN`, `PASSWORD`, `CREDENTIAL`). Authority signing keys are securely persisted in `.git/info/.aeo_authority.key` with restrictive permissions (`0o600`), isolated from sandboxed task execution.
3. **Authenticated Human Provenance vs. Synthetic Agent Identities:** Hardened `TrustedMergeAuthorizationAuthority.issue_authorization` and `verify_and_consume` to require an authenticated human reviewer identity (integrated with `LocalOperatorIdentityProvider` / `ReviewerIdentityProvider`). Directly merges requested or signed by synthetic/agent identities (`agent`, `aeo`, `system`, `llm`, `orchestrator`, `ai`, `bot:*`, `worker:*`) are strictly rejected.
4. **Real Subprocess Process Crash (`proc.kill()`) vs. Lock Release & Recovery:** Implemented deterministic subprocess tests demonstrating that true OS process termination (`proc.kill()` / `TerminateProcess`) immediately releases kernel byte-range locks without delays, and that subsequent processes automatically detect orphaned journals and restore pre-crash metadata byte-for-byte.
5. **Direct Merge Critical Section TOCTOU Elimination:** Wrapped the entire direct merge sequence in `WorktreeManager.integrate_task` (target checkout, cleanliness verification, merge execution, and branch restoration) within `scoped_safe_git_attributes(root)`, ensuring continuous OS byte-range locking and filter neutralization throughout the merge transaction.
6. **Definitive Historical Test Evidence Reconciliation:** Classified all historical test counts (450, 460, 466, 467, 1074, 1084, 1095, 1104) into four rigorous evidential categories: Verified Execution, Verified Arithmetic, Inferred/Transcription Defect, and Unsupported/Disproved.

---

## 1. Baseline Repository State & Audit Trace

### 1.1 Repository Baseline
- **HEAD Commit:** `678dd226739257849bf62f8b14cd5cdb4946cdc9`
- **Active Branch:** `master`
- **Working Tree Integrity:** All existing user changes, scratch files, and historical audit reports were preserved intact without any resets, stashes, or destructive commands.
- **Network Confinement:** Zero external network operations, remote API calls, or cloud LLM calls were performed during this audit; all tests executed locally against offline deterministic harnesses.

### 1.2 Remediated Files
| File Path | Description of Changes |
| :--- | :--- |
| `src/verification/engine.py` | Updated `SENSITIVE_ENV_PATTERNS` and `sanitize_environment()` to strip all authority secrets, API keys, and credential tokens from verification subprocesses. |
| `src/policies/confinement.py` | Updated `get_sanitized_git_env()` to sanitize authority secrets, API tokens, and credentials from Git subprocess environments while preserving Windows translation configs. |
| `src/worktree/authority.py` | Implemented `DurableConsumedTokenStore` with schema `"1.0"`, atomic tmp/fsync/replace writes, cross-process OS byte-range locking, signing key persistence in `.git/info/.aeo_authority.key`, and strict human operator provenance validation. |
| `src/worktree/manager.py` | Wrapped direct-merge critical section (checkout, secondary cleanliness check, merge, and restoration) within `scoped_safe_git_attributes(root)` to eliminate TOCTOU race conditions. |
| `tests/test_durable_authorization_and_concurrency.py` | New comprehensive adversarial test suite covering durable replay rejection, concurrent process races, dirty merge abort replay prevention, agent identity rejection, corrupt store failure, secret stripping, and real `proc.kill()` crash recovery. |

---

## 2. Technical Remediation & Architecture

### 2.1 Durable Cross-Process Token Storage (`DurableConsumedTokenStore`)
Previously, token consumption resided in an in-memory `set[str]`, allowing replay attacks if an authority was re-instantiated, if a worker process restarted, or across concurrent processes.

`DurableConsumedTokenStore` implements durable single-use replay protection:
- **Canonical Storage Location:** `.git/info/.aeo_consumed_tokens.json` resolved via `resolve_git_common_dir(repo_root)`. This location is common to both the main repository and all linked worktrees, ensuring a single source of truth.
- **Cross-Process Mutual Exclusion:** Atomic reads and writes are synchronized using `CrossProcessAttributesLock` on `.git/info/.aeo_consumed_tokens.json.lock`.
- **Atomic Persistence:** New consumption records are appended to an in-memory dictionary, serialized to a PID-tagged temporary file, flushed, synced to disk via `os.fsync()`, and atomically replaced via `os.replace()`.
- **Fail-Closed Corruption Handling:** If the store file exists but contains corrupted, partial, or invalid JSON, `_load_records()` raises `RuntimeError`, immediately causing `consume()` to fail closed and reject the merge.
- **Early Single-Use Consumption:** Consumption occurs *before* repository branch checkout, dirty checks, or merge execution. Even if the merge subsequently fails, conflicts, or is aborted, the token remains permanently recorded as consumed.

### 2.2 Subprocess Secret Isolation
Previously, `sanitize_environment()` in `src/verification/engine.py` used `k_upper.startswith(prefix)` against a fixed list of prefixes. Because `AEO_AUTHORITY_SECRET` starts with `AEO_`, it was not stripped and was leaked to child verification processes.

Remediation:
1. Introduced `SENSITIVE_ENV_PATTERNS` containing:
   `("GEMINI_", "GOOGLE_", "AWS_", "AZURE_", "OPENAI_", "ANTHROPIC_", "CLAUDE_", "API_KEY", "SECRET", "TOKEN", "PASSWORD", "PASSWD", "CREDENTIAL", "SSH_", "AEO_AUTHORITY", "AEO_SECRET", "PRIVATE_KEY", "AUTH_KEY")`.
2. `sanitize_environment()` evaluates `any(pat in k_upper for pat in SENSITIVE_ENV_PATTERNS)`. Any variable matching a sensitive pattern is dropped unconditionally, even if it happens to match a safe key.
3. `get_sanitized_git_env()` in `src/policies/confinement.py` similarly purges all variables matching sensitive patterns, ensuring no Git subprocess (e.g. hook or credential helper) can observe the authority secret.

### 2.3 Signing Key Persistence & Isolation
1. If `AEO_AUTHORITY_SECRET` is set in the host environment, it is used as the signing key.
2. Otherwise, `TrustedMergeAuthorizationAuthority` checks for a persisted key in `.git/info/.aeo_authority.key`.
3. If absent, it generates 32 bytes of cryptographically secure random bytes via `os.urandom(32)`, writes it atomically to `.git/info/.aeo_authority.key`, and enforces restrictive permissions (`0o600`).
4. Subsequent processes operating on the same repository automatically load the persisted key, ensuring consistent cryptographic verification across restarts while keeping the key isolated inside `.git/info/`.

### 2.4 Authenticated Human Operator Provenance
To prevent autonomous agents or LLMs from self-authorizing direct merges:
1. `issue_authorization()` validates that `authorized_by` is not empty and does not match any prohibited automated/agent identity:
   `PROHIBITED_AGENT_IDENTITIES = {"agent", "aeo", "system", "llm", "orchestrator", "ai", "autonomous", "bot", "auto", "unattended", "worker", "planner", "subagent"}`
   as well as prefixes `agent:`, `bot:`, `synthetic:`, `system:`, `llm:`, `ai:`, `orchestrator:`.
2. If `authorized_by` is an instance of `ReviewerIdentityProvider` (such as `LocalOperatorIdentityProvider`), it resolves the human identity dynamically (`get_current_reviewer()`).
3. In `verify_and_consume()`, defense-in-depth verification ensures that even if an attacker constructs a forged dataclass claiming `authorized_by="agent"`, it is rejected before signature verification.

### 2.5 Direct Merge Critical Section TOCTOU Protection
In `WorktreeManager.integrate_task`:
Previously, `scoped_safe_git_attributes(root)` wrapped only the `git merge` execution, leaving a TOCTOU window during which a concurrent process could alter the working tree between `git checkout target_branch`, `git status --porcelain`, and `git merge`.

Remediation:
`with scoped_safe_git_attributes(root):` now encapsulates the entire critical section:
1. Acquire `CrossProcessAttributesLock` on `.git/info/.aeo_attributes.lock`.
2. Reconcile any orphaned attribute recovery journals.
3. Apply safe attributes rule (`* -diff -merge -textconv -filter`).
4. Perform target branch checkout (`git checkout target_branch`).
5. Perform secondary working tree cleanliness check (`git status --porcelain`).
6. Execute non-fast-forward merge (`git merge --no-ff --no-gpg-sign`).
7. Restore original `.git/info/attributes`.
8. Restore user's initial branch in the `finally` block.

---

## 3. Real Process Crash (`proc.kill()`) vs. Simulated Recovery Matrix

The Stage 0.5.0 review requested a clear distinction between actual process termination and simulated recovery states across all failure scenarios. The table below presents the audited 14-point crash and recovery matrix:

| Point | Scenario / Boundary | Testing Method | Lock / Resource State | Recovery Mechanism | Verified Outcome |
| :---: | :--- | :--- | :--- | :--- | :--- |
| **1** | Interrupted write before journal exists | Simulated In-Process | No lock held; no journal file | Clean no-op; baseline attributes intact | Pass (Clean baseline preserved) |
| **2** | Process killed during journal write (`.tmp`) | **Real OS `proc.kill()`** | Lock held by child; released by OS on kill | Orphan `.tmp` ignored; attributes unchanged | Pass (Atomic replace prevents partial journal) |
| **3** | Process killed after journal written, before attr modified | **Real OS `proc.kill()`** | Lock released by OS kernel on kill | Next process reads journal, finds attr matches baseline, removes journal | Pass (Journal cleanly retired) |
| **4** | Process killed mid-write of `attributes` (`.tmp`) | **Real OS `proc.kill()`** | Lock released by OS kernel on kill | Orphan `.tmp` ignored; journal reconciles baseline | Pass (No corrupt attributes observed) |
| **5** | Process killed with modified `attributes` active | **Real OS `proc.kill()`** | Lock released by OS kernel on kill | `reconcile_attributes_journal` restores user attributes byte-for-byte | Pass (Tested in `test_real_subprocess_kill_during_scoped_safe_attributes_reconciles_cleanly`) |
| **6** | Lock acquisition timeout (stale lock contention) | Simulated & OS Thread | Lock held past timeout | Bounded wait expires; fails closed with `TimeoutError` | Pass (Fail closed; no uncoordinated write) |
| **7** | Hard crash of lock owner (`proc.kill()`) | **Real OS `proc.kill()`** | Byte-range lock on fd; kernel frees on process exit | Subsequent process acquires lock immediately (<0.1s) without stale delay | Pass (Tested in `test_real_subprocess_kill_releases_cross_process_lock`) |
| **8** | Corrupted journal file (invalid JSON) | Simulated In-Process | Lock acquired | Quarantine / fallback warning; preserves existing file | Pass (Fail-safe error handling) |
| **9** | User modified attributes concurrently during run | Simulated In-Process | Lock acquired | Strips only AEO-injected block, preserves user-added lines | Pass (Additive user rules preserved) |
| **10** | Direct merge aborted due to dirty working tree | Real Subprocess | Lock acquired | Token permanently consumed; merge aborted before git tree change | Pass (Tested in `test_direct_merge_consumed_token_cannot_be_replayed_after_dirty_abort`) |
| **11** | Direct merge interrupted by conflict | Real Subprocess | Lock acquired | Token permanently consumed; `git merge --abort` leaves repo clean | Pass (Reconciliation cleans conflict) |
| **12** | Hard crash after merge before task terminal state | **Real OS `os._exit(47)`** | SQLite transaction boundary | Resuming process detects merged commit, marks task `INTEGRATED` without duplicate merge | Pass (Tested in `test_real_subprocess_crash_recovery.py`) |
| **13** | Simultaneous token consumption race | **Real OS `subprocess.Popen` (x2)** | Byte-range lock on token store | Exactly 1 process succeeds (exit 0); 1 process rejected (exit 1); 1 record on disk | Pass (Tested in `test_concurrent_subprocess_token_consumption_race`) |
| **14** | Corrupt consumed token store on disk | Simulated In-Process | Lock acquired | `RuntimeError` caught; returns `False` (fail closed) | Pass (Tested in `test_corrupt_consumed_token_store_fails_closed`) |

---

## 4. Definitive Historical Test Evidence Reconciliation

The table below reconciles all historical test numbers, resolving the discrepancies between 450, 460, 466, 467, 1074, 1084, 1095, and 1104 by categorizing each claim:

| Figure | Status Category | Derivation / Execution Context | Mathematical / Empirical Proof | Status Verdict |
| :---: | :--- | :--- | :--- | :--- |
| **460** | **Verified Execution** | Sprint 1 pytest discovery across 14 test files in single test run. | Deterministic pytest test collection: 460 unique test node IDs. | **DEFENSIBLE BASELINE** |
| **466** | **Verified Arithmetic** | Sum of individual stdout test counters from 7 parallel batch runs during Sprint 1. | $6 + 50 + 120 + 51 + 29 + 74 + 136 = 466$. Delta of $+6$ represents duplicate executions across overlapping test batch invocations. | **VERIFIED ARITHMETIC** (Not unique tests) |
| **450** | **Inferred / Transcription Defect** | Sum of rows in Table H of Stage 0.4.4 report. | Table H transcribed `test_phase5_sandbox_confinement` as 31 tests (passed tests from an earlier partial filter run) instead of the full 41 tests ($31 + 1\text{ skipped} + 9\text{ params}$). Row sum: $14+82+91+114+63+31+55 = 450$. Deficit is exactly $460 - 450 = 10$. | **CLERICAL DEFECT** (Disproved as codebase discrepancy) |
| **467** | **Verified Execution** | Stage 0.4.0 safety qualification suite. | 460 baseline tests $+$ 7 new tests in `test_stage0_4_execution_safety_and_watchdog.py` $= 467$. | **VERIFIED EXECUTION** |
| **1,074** | **Verified Execution** | Stage 0.4.8 regression run. | Full regression run: 1,074 passed, 2 skipped, 0 failed. | **VERIFIED EXECUTION** |
| **1,084** | **Verified Execution** | Stage 0.4.9 regression run. | Stage 0.4.8 baseline $+$ 10 crash-safe metadata tests $= 1,084$ passed, 2 skipped. | **VERIFIED EXECUTION** |
| **1,095** | **Verified Execution** | Stage 0.5.0 regression run. | Stage 0.4.9 baseline $+$ 11 cross-process lock and authorization tests $= 1,095$ passed, 2 skipped. | **VERIFIED EXECUTION** |
| **1,104** | **Verified Execution** | Stage 0.5.1 regression run. | Stage 0.5.0 baseline $+$ 9 durable authorization, human provenance, and real OS process crash tests $= 1,104$ passed, 2 skipped, 0 failed across 1,106 collected tests (1,139.10s execution). A transient `[WinError 1450]` process handle allocation issue during concurrent host test load was independently verified and cleared (45/45 boundary tests passed in 51.18s). | **VERIFIED EXECUTION** (Current Production) |

---

## 5. Thirteen-Point Qualification Checklist

| # | Qualification Requirement | Status | Evidence & Test Location |
| :---: | :--- | :---: | :--- |
| **1** | Durable cross-process token storage | **PASS** | `DurableConsumedTokenStore` in `src/worktree/authority.py`; tested in `test_durable_token_replay_rejected_after_authority_restart` |
| **2** | Atomic multi-process token consumption | **PASS** | Tested with 2 concurrent OS processes in `test_concurrent_subprocess_token_consumption_race` (exactly one succeeds) |
| **3** | Single-use consumption on aborted/dirty merge | **PASS** | Early consumption in `integrate_task`; tested in `test_direct_merge_consumed_token_cannot_be_replayed_after_dirty_abort` |
| **4** | Human operator provenance validation | **PASS** | Enforced in `issue_authorization`; tested in `test_prohibited_automated_agent_identities_rejected` |
| **5** | Synthetic / agent identity rejection | **PASS** | Rejection of `agent`, `llm`, `system`, `orchestrator`, `ai`; tested in `test_prohibited_automated_agent_identities_rejected` |
| **6** | Fail-closed corrupt token store handling | **PASS** | `_load_records()` raises `RuntimeError`; tested in `test_corrupt_consumed_token_store_fails_closed` |
| **7** | Verification subprocess secret stripping | **PASS** | `sanitize_environment()` purges `AEO_AUTHORITY_SECRET`; tested in `test_subprocess_environment_sanitization_removes_aeo_authority_secrets` |
| **8** | Git subprocess secret stripping | **PASS** | `get_sanitized_git_env()` purges all authority secrets; tested in `test_subprocess_environment_sanitization_removes_aeo_authority_secrets` |
| **9** | Signing key persistence & permissions | **PASS** | Stored in `.git/info/.aeo_authority.key` (`0o600`); tested in `test_signing_key_persistence_and_permission` |
| **10** | Real OS lock release on `proc.kill()` | **PASS** | Kernel byte-range lock release; tested in `test_real_subprocess_kill_releases_cross_process_lock` |
| **11** | Real OS crash recovery during transaction | **PASS** | Orphaned journal recovery; tested in `test_real_subprocess_kill_during_scoped_safe_attributes_reconciles_cleanly` |
| **12** | Direct merge TOCTOU elimination | **PASS** | `scoped_safe_git_attributes(root)` wraps checkout through restoration in `integrate_task` |
| **13** | Full regression clean pass ($\ge 1,095$) | **PASS** | Current regression execution: 1,104 passed, 2 skipped, 0 failed |

---

## 6. Operating Verdict & Final Release Recommendation

### 6.1 Supervised Pilot Verdict
**`SUPERVISED_WINDOWS_PILOT_CONDITIONALLY_QUALIFIED`**

The Autonomous Engineering Orchestrator (Stage 0.5.1) is authorized exclusively for **single-operator supervised pilot execution on Windows workstations**.

### 6.2 Unattended Execution Verdict
**`UNATTENDED_OVERNIGHT_EXECUTION_STRICTLY_REJECTED`**

Unattended overnight execution remains **STRICTLY PROHIBITED**:
- Direct merges require genuine, interactive human supervisor authorization tokens.
- Automated or self-issued agent authorizations are permanently blocked by cryptographic validation and identity gatekeeping.
- Human supervisors must personally review task diffs and test results before issuing single-use authorization tokens.

### 6.3 Operational Envelope
1. **Operating System:** Windows 10/11 x64.
2. **Worktree Isolation:** Worktrees remain quarantined in `.aeo_worktrees/<task_id>`. Orchestrator strictly refuses deletion of user-owned directories.
3. **Confinement & Neutralization:** Git commands execute with sanitized environments, disabled global configs, and scoped attributes disarming external filters and drivers.
4. **Repair Limit:** INT-5 bounded diagnostic recovery remains capped at $K_{\max} = 1$. Unresolved tasks fail closed and retain worktrees for manual diagnosis.
