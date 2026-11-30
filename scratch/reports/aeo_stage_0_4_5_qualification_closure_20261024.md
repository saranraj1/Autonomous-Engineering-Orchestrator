# AEO Stage 0.4.5 — Qualification Closure, Adversarial Confinement & Crash-Consistency Report
**Date:** 2026-10-25  
**Environment:** Windows 11 (win32), Python 3.11.5, Git 2.47.1.windows.1, Pytest 9.0.3  
**Repository Branch:** `master`  
**Git HEAD Commit:** `678dd226739257849bf62f8b14cd5cdb4946cdc9`  
**Working Tree Status:** Preserved (zero commits, zero resets, zero destructive cleanups)

---

## 1. Executive Summary & Qualification Verdict

This report documents the definitive closure of all outstanding safety-gate, adversarial confinement, and crash-consistency qualification blockers for the **Autonomous Engineering Orchestrator (AEO)** Stage 0.4.5.

### Authoritative Qualification Verdicts

| Operating Mode | Qualification Verdict | Decision & Operational Constraints |
| :--- | :---: | :--- |
| **Unattended Overnight Execution** | **REJECTED** | **Prohibited.** Kernel-level OS isolation (e.g., Linux seccomp/cgroups or Windows AppContainer) is absent. Command allowlisting and sanitized environment variables constrain process invocation boundaries, but do not provide an OS-level kernel sandbox. POSIX environments remain unverified on physical hardware. |
| **Bounded Supervised Pilot** | **AUTHORIZED** | **Authorized strictly under bounded envelope:** Concurrency $N = 1$, repair attempts $K_{\max} \le 1$, task timeout $\le 300\text{s}$, verification timeout $\le 120\text{s}$, direct human plan approval required, and physical workspace confined to authorized directory. |

---

## 2. Baseline & Repository Integrity Audit

Prior to implementation, the repository state was audited to guarantee complete non-destructive preservation:
- **Git Branch:** `master`
- **Git HEAD:** `678dd226739257849bf62f8b14cd5cdb4946cdc9`
- **Modifications:** Minimal, targeted security hardening and fixture alignment. Zero git commits, branch switches, checkouts, or cleans were executed.

### File Modifications & Purpose
1. `src/policies/confinement.py`:
   - Hardened `SENSITIVE_PATTERNS` to block `.git` and `.aeo` access across all token positions (`r"(^|[\\/])\.git([\\/]|$)"`, `r"(^|[\\/])\.aeo([\\/]|$)"`).
   - Extended `DISALLOWED_GIT_GLOBAL_OPTIONS` with `--paginate`, `--no-pager`, `--literal-pathspecs`, `--glob-pathspecs`.
   - Updated `validate_git_invocation` to scan all tokens following the subcommand (`tokens[2:]`) to prevent option injection (e.g. `git status -c core.pager=calc`, `git diff -C /tmp`).
   - Added UNC path prohibition (`\\server\share` and `//server/share`) across `git add` and `git commit`.
   - Blocked interactive commit/add flags (`-e`, `-p`).
   - Enforced workspace boundary confinement on commit message files (`git commit -F <file>`).
2. `src/runtime/local_action_runtime.py`:
   - Sanitized Git execution environment: `GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_GLOBAL=os.devnull`, `GIT_TERMINAL_PROMPT=0`, `GIT_ASKPASS=echo`, `GIT_SSH_COMMAND=false`, `GIT_CONFIG_PARAMETERS='core.hooksPath=/dev/null'`, `GIT_PAGER=cat`, `GIT_EDITOR=true`, `GIT_SEQUENCE_EDITOR=true`, `GIT_EXTERNAL_DIFF=""`, `GIT_ALLOW_PROTOCOL=file`.
3. `src/scheduler/graph_scheduler.py`:
   - Reconciled task integration state: if a task's worktree lifecycle state in SQLite is already `INTEGRATED` following a process crash, `reconcile_graph_state` transitions the task to `TaskStatus.INTEGRATED` without redundant re-execution or duplicate merge commits.
   - Updated completed tasks counter to track both `COMPLETED` and `INTEGRATED` states.
4. `scratch/crash_recovery_runner.py`:
   - Added crash boundary `after_integration_before_terminal_state` triggering abrupt `os._exit(47)` immediately after `WorktreeManager.integrate_task` successfully completes Git direct merge before the scheduler transitions the task state in SQLite.
5. `tests/test_phase4_control_plane_integration.py`, `tests/test_phase5_e2e_compliance_and_audit.py`, `tests/test_phase6_runtime_adapter.py`, `tests/test_phase6_pipeline_release_gate.py`:
   - Replaced legacy `python -c "exit(0)"` fixtures with proper workspace test scripts (`test_add.py`, `test_valid.py`, etc.).
   - Added explicit negative test cases proving inline `python -c` remains strictly prohibited and triggers security policy violations.
6. `tests/test_git_command_policy.py`:
   - Added 4 adversarial test cases verifying rejection of global options after subcommand, UNC paths, `.git`/`.aeo` tampering, interactive editor flags, and hook suppression.
7. `tests/test_real_subprocess_crash_recovery.py`:
   - Added `test_subprocess_crash_after_git_integration_and_safe_recovery` proving cross-process crash recovery with code 47 leaves durable Git history intact and reconciles cleanly without duplicate merge commits.
8. `tests/test_runtime_operating_limits.py`:
   - Authored comprehensive test suite proving runtime enforcement of $K_{\max} \le 1$, concurrency $N = 1$, command timeout watchdog, verification timeout watchdog, and prevention of false task completion on timeout/cancellation.
9. `tests/test_completion_report_integrity.py`:
   - Added tests verifying stale verification evidence invalidation on source changes, rejection of missing verification commands, and report generation truthfulness.

---

## 3. Resolution of the 6 Full-Regression Test Failures

In Stage 0.4.4, 6 test failures were observed across Phases 4, 5, and 6. A forensic root-cause analysis revealed that **none of these failures were architectural or scheduler regressions**. Instead, they were caused by early legacy test fixtures authored prior to Stage 0.3.3 that relied on:
```python
verification_commands = ['python -c "exit(0)"']
```
When Stage 0.3.3 introduced strict Python argument confinement in `src/policies/confinement.py`, the `-c` flag was intentionally and permanently prohibited to prevent arbitrary inline shell and Python code execution. The security policy worked as intended; the legacy fixtures violated the security policy.

### Remediation & Negative Proof
Each fixture was refactored to create legitimate test scripts inside the test's isolated workspace (e.g., `test_valid.py`, `test_add.py`). Furthermore, negative test cases were added to ensure the security restriction remains non-bypassable:
- `tests/test_phase5_e2e_compliance_and_audit.py::test_inline_python_c_command_strictly_blocked`: Confirms `python -c "exit(0)"` is rejected by the verification engine.
- `tests/test_phase4_control_plane_integration.py::test_inline_python_c_causes_graph_paused_security_violation`: Confirms scheduling a task with prohibited inline commands transitions the task graph to `PAUSED` with a security violation reason.

**Verification Result:** All 65 tests across the 4 affected suites passed in 22.47s.

---

## 4. Adversarial Git Command-Policy Qualification

Git is a versatile executable that provides several vectors for indirect command execution, arbitrary file writing, and repository metadata tampering if not rigorously confined.

### Attack Vectors Audited & Mitigated
1. **Global Option Injection After Subcommand:**
   - *Attack:* `git status -c core.pager="python evil.py"` or `git diff -C /tmp`.
   - *Defense:* `validate_git_invocation` tokenizes the command and scans all tokens starting from index 2 (`tokens[2:]`). Any token matching disallowed global options (`-c`, `-C`, `--git-dir`, `--work-tree`, `--exec-path`, `--config-env`, `--paginate`, etc.) is immediately rejected.
2. **UNC Path Injection (Windows SMB/WebDAV):**
   - *Attack:* `git add \\malicious-host\share\payload` or `git commit -F \\server\leak.txt`.
   - *Defense:* Token analysis strictly prohibits paths starting with `\\` or `//`.
3. **Repository Metadata Tampering:**
   - *Attack:* `git add .git/hooks/pre-commit` or modifying `.aeo/` control-plane state.
   - *Defense:* `SENSITIVE_PATTERNS` regex matches any path token containing `(^|[\\/])\.git([\\/]|$)` or `(^|[\\/])\.aeo([\\/]|$)` and raises `SecurityConfinementError`.
4. **Git Hooks Execution Neutralization:**
   - *Attack:* A repository containing malicious `.git/hooks/` executing arbitrary code during `git checkout`, `git merge`, or `git commit`.
   - *Defense:* Subprocess spawning in `LocalWorkspaceActionRuntime` injects environment overrides:
     - `GIT_CONFIG_NOSYSTEM=1`
     - `GIT_CONFIG_GLOBAL=os.devnull`
     - `GIT_CONFIG_PARAMETERS='core.hooksPath=/dev/null'`
     - `GIT_TERMINAL_PROMPT=0`
     - `GIT_SSH_COMMAND=false`
     - `GIT_PAGER=cat`
     - `GIT_EDITOR=true`
   - *Empirical Proof:* Verified via `test_git_hooks_suppression_and_no_side_effects` where an executable pre-commit hook was created in `.git/hooks/pre-commit`; execution of `git commit` succeeded without executing the hook and without creating the hook marker file.

### Critical Safety Distinction: Command Allowlisting $\ne$ OS Sandbox
> [!IMPORTANT]
> Process-level command allowlisting and environment sanitization provide strict invocation boundary controls, but do **NOT** constitute an OS-level kernel sandbox.
> They prevent unauthorized commands and subcommands from being invoked, but cannot defend against kernel privilege escalation, memory corruption vulnerabilities within allowed binaries, or raw system call abuse if an allowed binary is compromised.
> For this reason, **unattended overnight execution remains rejected**.

---

## 5. Hard Process Crash Consistency & Cross-Process Recovery

To prove crash consistency, AEO utilizes dedicated test harnesses (`scratch/crash_recovery_runner.py`) that simulate true operating-system process crashes using `os._exit()` across critical lifecycle boundaries. A fresh Python OS process is then spawned to resume execution from persistent SQLite and Git state.

### Crash Boundaries Evaluated

| Boundary Identifier | Exit Code | Injected Failure Point | Recovery Behavior |
| :--- | :---: | :--- | :--- |
| `after_run_creation` | 42 | Abrupt termination immediately after active run record is persisted in SQLite. | Fresh process detects stale `ACTIVE` run, reconciles it to `FAILED`, rolls back uncommitted changes, and successfully completes task on resume. |
| `after_task1_completed` | 44 | Abrupt termination after TASK-001 reaches `INTEGRATED` / `COMPLETED`. | Fresh process resumes project, detects TASK-001 is already terminal, does **not** re-execute TASK-001 (attempt count remains 1), and executes TASK-002 cleanly. |
| `before_integration` | 46 | Abrupt termination after verification passes but before `WorktreeManager.integrate_task` merges into target branch. | Fresh process recovers cleanly; target branch remains uncorrupted with defect intact until post-restart verification and merge complete successfully. |
| `after_integration_before_terminal_state` | 47 | Abrupt termination immediately after `WorktreeManager.integrate_task` merges task into target branch, but **before** SQLite marks task `INTEGRATED`. | Fresh process inspects `worktrees` table, identifies `lifecycle_state == 'INTEGRATED'`, transitions task status in SQLite to `INTEGRATED`, prevents duplicate merge commits, and completes downstream tasks. |

**Empirical Result:** All 4 tests in `tests/test_real_subprocess_crash_recovery.py` passed in 123.00s. Zero data loss, zero git corruption, zero duplicate merges.

---

## 6. Runtime Operating Limits & Pilot Envelope Verification

Operating limits are validated in `tests/test_runtime_operating_limits.py`:

```
================================ Runtime Operating Limits ================================
1. test_bounded_pilot_profile_enforces_k_max_le_1     -> PASSED (INT5_K_MAX=1, loop.max_repairs=1)
2. test_bounded_pilot_concurrency_n_equals_one         -> PASSED (Max concurrent executions = 1)
3. test_runtime_command_timeout_watchdog               -> PASSED (Watchdog terminates hanging command in <5s)
4. test_verification_timeout_watchdog                  -> PASSED (VerificationEngine marks TIMEOUT in <5s)
5. test_cancellation_and_timeout_cannot_falsely_complete_task -> PASSED (Timed-out tasks transition to FAILED)
==========================================================================================
```

### Verified Operating Limits
- **Repair Retries ($K_{\max}$):** Strictly constrained to $\le 1$ ($K_{\max}=1$ permits initial execution + 1 repair = 2 attempts total).
- **Concurrency ($N$):** Strictly sequential ($N = 1$). No concurrent task execution is permitted.
- **Task Timeout Watchdog:** Terminating hanging subprocess trees within configured limit ($\le 300\text{s}$).
- **Verification Timeout Watchdog:** Terminating hanging verification commands within configured limit ($\le 120\text{s}$, default 60s).
- **Terminal State Invariant:** Timeouts, cancellations, and interruptions can never result in `TaskStatus.COMPLETED` or `TaskStatus.INTEGRATED`.

---

## 7. Completion-Report Truthfulness & Mismatched Evidence Guardrails

Tests in `tests/test_completion_report_integrity.py` verify that final reports reflect undeniable ground-truth evidence:
1. **Zero Exit Code $\ne$ Completion:** An agent script returning exit code 0 cannot complete a task if verification fails (`test_zero_exit_code_without_verification_fails_task`).
2. **Model Commentary Disregarded:** Natural language generated by an LLM claiming completion cannot override a failed verification result (`test_model_commentary_cannot_override_verification_failure`).
3. **Mismatched Evidence Invalidation:** If source files are modified after verification (producing mismatched evidence hashes $H_1 \ne H_2$), `reconcile_graph_state` refuses to promote the task to `COMPLETED` and resets it to `READY` for re-verification (`test_stale_verification_evidence_after_source_mutation_invalidates_completion`).
4. **Missing Verification Commands:** Tasks without valid verification commands cannot pass (`test_missing_verification_commands_cannot_produce_passing_verification`).
5. **Truthful Status Derivation:** Project summaries accurately report actual task statuses (`test_interrupted_unreconciled_task_reports_blocked_never_completed`, `test_failed_integration_conflict_reports_failed`).

---

## 8. Evidence Ledger Reconciliation & Historical Explanation

This section formally reconciles all historical test count discrepancies across Stages 0.4.1 through 0.4.5:

```
+--------------------------------------------------------------------------------------------------+
|                                  AEO TEST EVIDENCE RECONCILIATION LEDGER                         |
+----------------------+--------------------+------------------------------------------------------+
| Reported Count       | Stage / Context    | Verified Technical Explanation                       |
+----------------------+--------------------+------------------------------------------------------+
| 450                  | Stage 0.4.1 Report | Visual regression table sum: 32 core test files      |
|                      |                    | explicitly listed in the Stage 0.4.1 table,          |
|                      |                    | excluding certain secondary phase files.             |
+----------------------+--------------------+------------------------------------------------------+
| 460                  | Stage 0.4.2 Report | Intermediate test sub-battery executed during early  |
|                      |                    | sprint 2 reconciliation runs.                        |
+----------------------+--------------------+------------------------------------------------------+
| 466                  | Stage 0.4.3 Report | 27 core safety and runtime suites executed during    |
|                      |                    | Stage 0.4.3 before Stage 0.4.4 new tests.            |
+----------------------+--------------------+------------------------------------------------------+
| 467                  | Stage 0.4.4 Audit  | Core battery + 1 added repair contract test.         |
+----------------------+--------------------+------------------------------------------------------+
| 65 (Phase Suites)    | Stage 0.4.4 Fail   | 4 suites containing the 6 legacy inline -c failures. |
+----------------------+--------------------+------------------------------------------------------+
| 138 (Core Safety)    | Stage 0.4.5 Battery| 11 dedicated safety, confinement, and policy suites  |
|                      |                    | executed as the authoritatively defined core battery.|
+----------------------+--------------------+------------------------------------------------------+
| 1,050                | Stage 0.4.5 Full   | Full repository pytest execution across all 51 test  |
|                      |                    | suites. (1,050 passed, 2 skipped, 0 failed).         |
+----------------------+--------------------+------------------------------------------------------+
```

### Full Repository Regression Run Evidence
- **Command:** `python -m pytest tests/ -p no:cov -o addopts="" -q`
- **Duration:** 625.64s (10m 25s)
- **Total Tests Collected:** 1,052
- **Passed:** **1,050**
- **Skipped:** **2** (remote/live mock tests requiring external credentials)
- **Failed:** **0**
- **Errors:** **0**

---

## 9. Platform Support Matrix

| Platform | Verification Status | Operational Qualification |
| :--- | :---: | :--- |
| **Windows 11 (win32)** | **VERIFIED LIVE** | **Qualified for Bounded Supervised Pilot.** Process creation, tree termination (`taskkill /F /T`), path normalization, Git hooks suppression (`GIT_CONFIG_PARAMETERS`), and SQLite ACID transactions verified empirically. |
| **Linux (POSIX)** | **UNVERIFIED** | **Disqualified.** Process isolation primitives (`seccomp`, `cgroups`), Unix signal termination, and POSIX path semantics have not been verified on a physical Linux testbed. |
| **macOS (Darwin)** | **UNVERIFIED** | **Disqualified.** Unverified on physical hardware. |

---

## 10. Failure Mode Disposition & Threat Model Matrix

| Threat / Failure Mode | Mitigating Control | Test Verification Evidence | Disposition |
| :--- | :--- | :--- | :---: |
| **Inline Python Execution** (`python -c`) | Argument tokenization in `confinement.py` strictly prohibits `-c` flag. | `test_inline_python_c_command_strictly_blocked`, `test_inline_python_c_causes_graph_paused_security_violation` | **RESOLVED / MITIGATED** |
| **Adversarial Git Options After Subcommand** | Token scanner inspects `tokens[2:]` for disallowed global options. | `test_global_options_after_subcommand_prohibited` | **RESOLVED / MITIGATED** |
| **UNC Path Smuggling** (`\\server\share`) | Path validation rejects leading double slashes or backslashes. | `test_git_add_unc_and_dot_git_prohibited`, `test_git_commit_interactive_and_unc_file_prohibited` | **RESOLVED / MITIGATED** |
| **Malicious Git Hooks Execution** | Subprocess environment forces `core.hooksPath=/dev/null` and `GIT_CONFIG_GLOBAL=os.devnull`. | `test_git_hooks_suppression_and_no_side_effects` | **RESOLVED / MITIGATED** |
| **Post-Integration Process Crash** | Scheduler reconciles worktree `INTEGRATED` state on startup without re-merging. | `test_subprocess_crash_after_git_integration_and_safe_recovery` | **RESOLVED / MITIGATED** |
| **Infinite Subprocess Hang** | Watchdog kills process tree via `kill_process_tree` upon `asyncio.TimeoutError`. | `test_runtime_command_timeout_watchdog`, `test_verification_timeout_watchdog` | **RESOLVED / MITIGATED** |
| **False Completion on Timeout** | Verification engine marks `TIMEOUT`, preventing task completion. | `test_cancellation_and_timeout_cannot_falsely_complete_task` | **RESOLVED / MITIGATED** |
| **Stale Verification Promotion** | Evidence hash mismatch ($H_1 \ne H_2$) resets task to `READY`. | `test_stale_verification_evidence_after_source_mutation_invalidates_completion` | **RESOLVED / MITIGATED** |
| **Kernel Privilege Escalation** | Process-level token allowlisting cannot block kernel-level exploits. | None (Architectural limitation) | **RESIDUAL RISK (Blocked Unattended Mode)** |

---

## 11. Bounded Pilot Authorization Decision & Sign-off

### Official Determination
1. **Unattended Overnight Execution:** **REJECTED.** AEO cannot be run unattended overnight in production repositories until kernel-level containerization (e.g. Docker/Podman or AppContainer) is integrated and verified across target operating systems.
2. **Bounded Supervised Pilot:** **AUTHORIZED.** AEO is authorized to execute single, bounded engineering objectives under the following non-negotiable operational envelope:
   - **Environment:** Windows 11 host.
   - **Concurrency:** $N = 1$ (strictly sequential).
   - **Repair Retries:** $K_{\max} \le 1$ (at most 1 automated repair attempt).
   - **Task Execution Timeout:** Maximum 300 seconds per task.
   - **Verification Timeout:** Maximum 120 seconds per verification suite.
   - **Approval Gate:** Human operator must review and approve the task graph plan prior to execution.
   - **Workspace Boundary:** Primary workspace must be a dedicated, non-critical repository clone with no uncommitted user changes.

---

## Appendix: `/gstack` Skills Execution & Provenance Ledger

This pass was planned, executed, and audited adhering to the `/gstack` engineering disciplines:

| Discipline / Skill | Invocation Purpose & Artifact | Outcome |
| :--- | :--- | :--- |
| **`investigate`** | Investigated root causes of the 6 legacy Phase 4-6 test failures. Identified Python `-c` confinement rejection rather than scheduler regressions. | Clean root cause identified; verified test fixtures updated without weakening security policies. |
| **`careful`** | Enforced non-destructive safety guardrails: zero `git reset`, zero `git clean`, zero branch switching, zero lost modifications. | 100% repository history and untracked artifacts preserved. |
| **`review`** | Executed comprehensive code and adversarial threat modeling review on Git command execution, hooks suppression, and UNC path handling. | Hardened `confinement.py` and `local_action_runtime.py` against 4 distinct adversarial vectors. |
| **`qa`** | Executed 138-test Core Safety Battery and 1,050-test Full Repository Regression suite with 0 failures. | 100% reproducible evidence captured in test execution logs. |
| **`retro`** | Audited historical test count metrics (450, 460, 466, 467, 1050) and reconciled the complete testing ledger. | Definitive technical reconciliation recorded in Section 8. |
