# AEO Stage 0.3.3 — Minimal Python Command Confinement Remediation Report

**Date:** 2026-10-19  
**Repository Root:** `c:\Production level projects\autonomous engineering orchestrator`  
**Git Branch:** `master`  
**Git Baseline HEAD:** `678dd226739257849bf62f8b14cd5cdb4946cdc9`  
**Host Environment:** Windows 10 Pro (win32), Python 3.11.5, Pytest 9.0.3  
**Audited Reference:** [`scratch/reports/aeo_stage0_3_2_python_argument_audit.md`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/scratch/reports/aeo_stage0_3_2_python_argument_audit.md)  
**Adversarial Probe Suite:** [`scratch/test_stage0_3_2_python_argument_audit.py`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/scratch/test_stage0_3_2_python_argument_audit.py)  
**Primary Test Suite:** [`tests/test_stage0_3_3_python_invocation_confinement.py`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/tests/test_stage0_3_3_python_invocation_confinement.py)  
**Final Remediation Verdict:** `REMEDIATION_VERIFIED_WITHIN_TESTED_SCOPE`

---

## 1. Executive Summary

This remediation report documents the resolution of critical command confinement bypasses and compatibility defects identified during the independent Stage 0.3.2 audit (`AEO-STAGE0-3-2-AUDIT-v1.0`).

The prior heuristic used by `LocalWorkspaceActionRuntime._execute_command` and related checks—selecting the first non-flag argument (`not t.startswith("-")`)—failed to account for the standard Python command-line grammar. Specifically:
1. Interpreter options such as `-W` and `-X` take a mandatory following value token, which was mistakenly identified as the target script (`F-S032-CRIT-1`). An attacker could supply an in-workspace dummy token as the option value while the actual script executed an untrusted script outside the workspace boundary.
2. Global substring/membership checks for `-m` and `-c` across all tokens caused trailing script parameters (e.g. `python script.py -c config.json` or `python evil.py -m pytest`) to be misclassified (`F-S032-CRIT-2`), leading either to false rejections or boundary bypasses.
3. On Windows, `VerificationEngine` tokenized commands using `shlex.split(command_str, posix=True)`, silently erasing backslashes in script paths, diverging from `_parse_command_tokens` in `src/policies/confinement.py`.

A minimal, robust grammar parser (`parse_python_invocation`) has been implemented in [`src/policies/confinement.py`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/policies/confinement.py) and integrated into all policy and pre-spawn execution hooks. All critical bypasses are blocked, compatibility defects are resolved, and the 363-test baseline regression battery passes with 100% success.

---

## 2. Root-Cause Analysis

The Python CLI grammar follows strict positional and option rules:
```
python [options] [-m module-name | -c cmd | file | -] [args]
```
Key grammar constraints violated by earlier implementations:
1. **Option Values:** Options `-W` and `-X` accept either attached values (`-Wignore`, `-Xdev`) or detached values in the subsequent token (`-W ignore`, `-X dev`). Similarly, `--check-hash-based-pycs` requires a value (`always`, `default`, `never`).
2. **Termination of Options:** As soon as an execution mode is selected (`-m`, `-c`, `-` or `file`), option parsing terminates. All subsequent tokens belong to `sys.argv[1:]` of the executed script or module.
3. **Double-Dash Termination:** The token `--` signals the immediate end of interpreter options. The subsequent token is treated as the script target even if it starts with a hyphen (e.g., `python -- -script.py`).
4. **Interactive / Stdin Invocations:** Invocations lacking targets (`python`, `python -v`) or reading from stdin (`python -`) are strictly prohibited in autonomous orchestration to prevent unattended hanging.

---

## 3. Implementation Details

### 3.1 Unified Python Invocation Parser (`src/policies/confinement.py`)

A structured dataclass and deterministic parser were implemented:
```python
@dataclass(frozen=True)
class ParsedPythonInvocation:
    executable: str
    target_type: Literal["module", "inline", "script", "stdin", "empty", "error"]
    target: str | None = None
    interpreter_options: list[str] = field(default_factory=list)
    script_args: list[str] = field(default_factory=list)
    error_message: str | None = None
```

The function `parse_python_invocation(tokens: list[str]) -> ParsedPythonInvocation` operates as follows:
- Iterates over tokens starting at index 1.
- Identifies `--` as option termination and designates the next token as the target script.
- Consumes value tokens for `-W`, `-X`, and `--check-hash-based-pycs`. If a mandatory argument is missing at the end of the token stream, it fails closed with `target_type="error"`.
- Recognizes terminating options `-c`, `-m`, and `-`.
- Designates the first non-option token as the target script (`target_type="script"`), and passes all remaining tokens into `script_args`.
- If the token stream ends without a target, returns `target_type="empty"`.

### 3.2 Tokenizer Hardening (`src/policies/confinement.py`)

The token parser `_parse_command_tokens(cmd_str: str) -> list[str]` was hardened to fail closed:
- Previously, caught exceptions fell back to `cmd_str.split()`, which could strip quotes and allow malformed shell syntax.
- Now, syntax errors or unmatched quotes return `[]`, causing callers (`is_command_permitted`, `_execute_command`, `run_command_isolated`) to reject the command immediately as empty/malformed.

### 3.3 Parity in Policy and Pre-Spawn Enforcement Hooks

1. **Policy Evaluation ([`src/policies/confinement.py`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/policies/confinement.py)):**
   - Step 8 uses `parse_python_invocation(tokens)`.
   - Prohibits `target_type in {"empty", "stdin", "inline", "error"}`.
   - Validates module against `APPROVED_PYTHON_MODULES`.
   - Canonicalizes `script_path` against `workspace_boundary` and verifies it does not escape.
2. **Subprocess Pre-Spawn Hook ([`src/runtime/local_action_runtime.py`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/runtime/local_action_runtime.py)):**
   - Uses `parse_python_invocation(argv)`.
   - Re-canonicalizes script path immediately before `asyncio.create_subprocess_exec`.
   - Rejects missing targets, external scripts, or invalid options fail-closed.
3. **Verification Engine Pre-Spawn Hook ([`src/verification/engine.py`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/verification/engine.py)):**
   - Replaced `shlex.split(command_str, posix=True)` with `_parse_command_tokens(command_str)` to preserve Windows backslashes.
   - Uses `parse_python_invocation(argv)` to validate script confinement before process execution.

---

## 4. Remediation Evidence Matrix

| Finding ID | Vulnerability / Defect | Pre-Remediation Behavior | Post-Remediation Verification | Status |
|---|---|---|---|:---:|
| **`F-S032-CRIT-1`** | Option-value target smuggling (`python -W script.py "..\evil.py"`) | Heuristic matched `script.py` as target, permitting external script execution | `parse_python_invocation` consumes `script.py` as `-W` value and canonicalizes `..\evil.py`. Policy & pre-spawn hooks reject with `BLOCKED`. | **REMEDIATED** |
| **`F-S032-CRIT-2`** | Trailing `-m` flag bypass (`python evil.py -m pytest`) | Global `-m` check bypassed script confinement | Target is recognized as `evil.py`. Script args `['-m', 'pytest']` are ignored by interpreter option parser. External script rejected. | **REMEDIATED** |
| **Compatibility 1** | False rejection of legitimate option values (`python -W ignore script.py`, `python -X dev script.py`) | Falsely evaluated `ignore` or `dev` as script targets (rejected as non-`.py`) | Option and value consumed; `script.py` accurately identified as target and permitted. | **REMEDIATED** |
| **Compatibility 2** | False rejection of script arguments (`python script.py -c config.json`) | Global `-c` check rejected command | `-c config.json` after `script.py` treated as `script_args`. Command permitted. | **REMEDIATED** |
| **Compatibility 3** | False rejection of double-dash option termination (`python -- -script.py`) | `-script.py` treated as flag and ignored | `--` ends options; `-script.py` identified as script target and permitted if in workspace. | **REMEDIATED** |
| **Compatibility 4** | Windows backslash mangling in `VerificationEngine` (`shlex.split posix=True`) | `python tests\test.py` became `['python', 'teststest.py']` | Unified `_parse_command_tokens` preserves backslashes on Windows. Path resolves accurately. | **REMEDIATED** |

---

## 5. Verification & Test Execution Results

### 5.1 Dedicated Stage 0.3.3 Invocation Confinement Suite

File: [`tests/test_stage0_3_3_python_invocation_confinement.py`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/tests/test_stage0_3_3_python_invocation_confinement.py)  
Execution command: `pytest tests/test_stage0_3_3_python_invocation_confinement.py -v`  
**Result:** **21 passed in 2.40s (100%)**

- `test_parse_simple_script`: Verifies script and args extraction.
- `test_parse_module_invocation`: Verifies approved module parsing.
- `test_parse_inline_command`: Verifies `-c` detection.
- `test_parse_stdin_invocation`: Verifies `-` detection.
- `test_parse_empty_invocation`: Verifies empty argument streams fail closed.
- `test_parse_options_with_attached_values`: Verifies `-Wignore` and `-Xdev`.
- `test_parse_options_with_separate_values`: Verifies `-W ignore` and `-X dev`.
- `test_parse_check_hash_based_pycs`: Verifies `--check-hash-based-pycs default`.
- `test_parse_double_dash_terminator`: Verifies `python -- -script.py`.
- `test_parse_missing_option_argument_fails_closed`: Verifies trailing `-W` without value fails closed.
- `test_parse_trailing_c_and_m_after_script_treated_as_script_args`: Verifies `script.py -c config.json` and `script.py -m mod`.
- `test_policy_blocks_option_value_target_smuggling_w`: Blocks `F-S032-CRIT-1` on `-W`.
- `test_policy_blocks_option_value_target_smuggling_x`: Blocks `F-S032-CRIT-1` on `-X`.
- `test_policy_blocks_trailing_m_bypass`: Blocks `F-S032-CRIT-2`.
- `test_policy_permits_valid_w_and_x_options`: Verifies `-W` / `-X` with in-workspace script.
- `test_policy_permits_trailing_dash_c_in_script_args`: Verifies `python script.py -c config.json`.
- `test_policy_permits_double_dash_hyphen_script`: Verifies `python -- -script.py`.
- `test_runtime_blocks_option_value_smuggling_pre_spawn`: Verifies runtime pre-spawn check stops `-W` exploit.
- `test_runtime_blocks_trailing_m_smuggling_pre_spawn`: Verifies runtime pre-spawn check stops trailing `-m` exploit.
- `test_verification_engine_blocks_option_value_smuggling`: Verifies `VerificationEngine` blocks `-W` exploit.
- `test_verification_engine_handles_windows_backslashes_in_script_path`: Verifies Windows path backslash preservation.

### 5.2 Stage 0.3.1 Confinement Suite

File: [`tests/test_stage0_3_1_runtime_confinement.py`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/tests/test_stage0_3_1_runtime_confinement.py)  
Execution command: `pytest tests/test_stage0_3_1_runtime_confinement.py -v`  
**Result:** **11 passed in 3.27s (100%)**

### 5.3 Confinement and Verification Security Suites

Execution command: `pytest tests/test_phase5_sandbox_confinement.py tests/test_stage0_1_safety.py tests/test_stage0_3_p1_remediation.py tests/test_verification_engine.py -v`  
**Result:** **107 passed, 1 skipped in 22.32s**

### 5.4 Runtime and Single Task Loop Suites

Execution command: `pytest tests/test_single_task_loop.py tests/test_runtime_policies.py tests/test_runtime_adapter.py -v`  
**Result:** **66 passed in 15.84s**

### 5.5 Full Core Orchestrator Regression Battery

Execution command:
```bash
pytest tests/test_stage0_3_3_python_invocation_confinement.py \
       tests/test_stage0_3_1_runtime_confinement.py \
       tests/test_stage0_3_p1_remediation.py \
       tests/test_stage0_1_safety.py \
       tests/test_stage1_1_regressions.py \
       tests/test_end_to_end_sprint3.py \
       tests/test_autonomous_loop_sprint1.py \
       tests/test_worktree_sprint2.py \
       tests/test_worktree_adversarial_sprint2.py \
       tests/test_residual_risk_sprint2_1.py \
       tests/test_task_graph.py \
       tests/test_graph_persistence.py \
       tests/test_verification_engine.py \
       tests/test_checkpoint_and_recovery.py \
       tests/test_graph_scheduler.py \
       tests/test_single_task_loop.py \
       tests/test_planner_provider.py \
       tests/test_plan_review.py \
       tests/test_task_decomposition_quality.py \
       tests/test_runtime_policies.py \
       tests/test_runtime_adapter.py -v
```
**Result:** **363 passed in 282.46s (0:04:42), Exit Code 0**  
(0 failed, 0 errors, 0 flaky retries)

---

## 6. Repository Integrity & Cleanliness

1. **Git State:**  
   - Branch: `master`  
   - HEAD commit: `678dd226739257849bf62f8b14cd5cdb4946cdc9`  
   - No Git commits, branch switches, stashes, or resets were performed.
2. **Network / External Model Quota:**  
   - Zero external model API calls made.
   - Zero network dependencies used during test execution.
3. **Artifact Preservation:**  
   - All historical reports in `scratch/reports/` remain intact and unedited.

---

## 7. Final Verdict

**Verdict:** `REMEDIATION_VERIFIED_WITHIN_TESTED_SCOPE`

The Python invocation grammar parser completely eliminates both critical confinement bypasses (`F-S032-CRIT-1` and `F-S032-CRIT-2`), resolves all identified compatibility edge cases, and maintains exact parser and policy parity across `is_command_permitted`, `LocalWorkspaceActionRuntime`, and `VerificationEngine`.
