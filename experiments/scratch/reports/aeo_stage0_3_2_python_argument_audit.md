# Stage 0.3.2 Independent Acceptance Audit: Python Script Argument Identification

**Report Identifier:** `AEO-STAGE0-3-2-AUDIT-v1.0`  
**Date:** October 19, 2026  
**Auditor Role:** Senior Python Runtime-Security Engineer & Adversarial Code Auditor  
**Baseline Git Commit:** `678dd226739257849bf62f8b14cd5cdb4946cdc9`  
**Git Branch:** `master`  
**Audit Target:** Python script argument identification heuristic (`tok.startswith("-")`) across:
- `src/policies/confinement.py` (`is_command_permitted`)
- `src/verification/engine.py` (`VerificationEngine.run_command_isolated`)
- `src/runtime/local_action_runtime.py` (`LocalWorkspaceActionRuntime._execute_command`)

---

## 1. Executive Summary & Verdict

### Final Audit Verdict: `DEFECT_CONFIRMED_MINIMAL_FIX_REQUIRED`

The Stage 0.3.1 remediation introduced a pre-spawn defense-in-depth check in `LocalWorkspaceActionRuntime._execute_command` designed to mirror the checks in `src/policies/confinement.py` and `src/verification/engine.py`. All three implementations rely on a naive heuristic to identify Python target scripts:
```python
script_arg = None
for tok in argv[1:]:
    if not tok.startswith("-"):
        script_arg = tok
        break
```

This adversarial audit demonstrates—with concrete, reproducible code probes—that this heuristic **fails both security confinement and functional compatibility**:

1. **Security Vulnerability (`F-S032-CRIT-1` - Option Value Target Smuggling):** Python interpreter options `-W` and `-X` can take space-separated values. When an adversary supplies `python -W script.py /path/to/evil.py` or `python -X script.py /path/to/evil.py` (where `script.py` is in the workspace and `evil.py` is outside), both the policy check and the pre-spawn check mistakenly identify `script.py` as the script target. Both checks approve the command. The Python interpreter consumes `script.py` as the option argument, treats `/path/to/evil.py` as the script target, and executes it outside the authorized workspace boundary.
2. **Security Vulnerability (`F-S032-CRIT-2` - Trailing `-m` Confinement Bypass):** `src/policies/confinement.py` uses `if "-m" in tokens[1:]:` to detect module execution. If an adversary supplies `python /path/to/evil.py -m pytest`, the presence of `"-m"` causes the policy to bypass all script boundary and `.py` extension checks. Furthermore, both `VerificationEngine` and `LocalWorkspaceActionRuntime` explicitly skip their pre-spawn checks when `"-m"` is present (`if "-m" not in argv[1:]:`). Python executes `/path/to/evil.py` as the target script, passing `['-m', 'pytest']` as script arguments. Arbitrary script execution outside the workspace boundary is fully reachable.
3. **Compatibility Defect (`F-S032-MED-1` - False Rejections of Standard Python Invocations):** Standard Python invocations with space-separated option values (`python -W ignore script.py`, `python -X dev script.py`, `python -W ignore -X dev script.py`) are falsely rejected because the heuristic mistakes `'ignore'` or `'dev'` for the script target and rejects it for not ending in `.py`. Additionally, legitimate in-workspace scripts that accept `-c` or `--` flags (e.g. `python script.py -c config.json` or `python -- -script.py`) are falsely blocked.
4. **Tokenization Inconsistency (`F-S032-LOW-1`):** `LocalWorkspaceActionRuntime` parses commands via `_parse_command_tokens` (`posix=False` on Windows to preserve Windows backslashes), whereas `VerificationEngine.run_command_isolated` unconditionally uses `shlex.split(command_str, posix=True)`. On Windows, `VerificationEngine` eats backslashes (e.g. `python subdir\test.py` becomes `python subdirtest.py`), causing path resolution errors.

Because critical, reachable escape vulnerabilities are confirmed, a targeted minimal remediation is required before authorizing subsequent development stages.

---

## 2. Baseline Repository State & Working Tree

| Property | Value | Evidence / Verification |
| :--- | :--- | :--- |
| **Repository Root** | `c:\Production level projects\autonomous engineering orchestrator` | Verified via Git |
| **Active Branch** | `master` | `git branch --show-current` |
| **HEAD Commit** | `678dd226739257849bf62f8b14cd5cdb4946cdc9` | `git rev-parse HEAD` |
| **Working Tree Modifications** | 23 tracked files modified in prior sprints, 0 staged diffs | `git status --short` |
| **Prior Remediation Test Suite** | 11/11 tests passed in 3.56s | `tests/test_stage0_3_1_runtime_confinement.py` |
| **Platform Environment** | Windows 10 Pro, Python 3.11.5, Git 2.49.0.windows.1, Pytest 9.0.3 | Native execution |

All audit probes were conducted strictly in `scratch/test_stage0_3_2_python_argument_audit.py` and temporary directories. **No production code or existing tests were modified.**

---

## 3. Command Pipeline & Execution Paths

The audit traced command flow from original strings through tokenization, policy enforcement, pre-spawn verification, and subprocess creation across both reachable execution pipelines:

```mermaid
flowchart TD
    subgraph ActionRuntime["Pipeline 1: LocalWorkspaceActionRuntime"]
        AR_Input["Action prompt: run_command"] --> AR_ExecAction["execute_action()"]
        AR_ExecAction --> AR_Execute["_execute_command(cmd_str, workspace_path, working_directory)"]
        AR_Execute --> AR_Policy["is_command_permitted(cmd_str, allowed, ws, cwd)"]
        AR_Policy --> AR_Tokenize["_parse_command_tokens(cmd_str)"]
        AR_Tokenize --> AR_PreSpawn["Pre-spawn check: first non-'-' token"]
        AR_PreSpawn --> AR_Subproc["asyncio.create_subprocess_exec(sys.executable, *argv[1:])"]
    end

    subgraph VerificationEnginePath["Pipeline 2: VerificationEngine"]
        VE_Input["Verification Gate / Test Suite"] --> VE_RunCmd["run_command_isolated(cmd_str, cwd, ws, allowed)"]
        VE_RunCmd --> VE_Policy["is_command_permitted(cmd_str, allowed, ws, cwd)"]
        VE_RunCmd --> VE_Tokenize["shlex.split(cmd_str, posix=True) (UNCONDITIONAL)"]
        VE_Tokenize --> VE_PreSpawn["Pre-spawn check: first non-'-' token"]
        VE_PreSpawn --> VE_Subproc["asyncio.create_subprocess_exec(executable, *argv[1:])"]
    end
```

### Pipeline Comparison & Divergences

1. **Tokenization:**
   - `LocalWorkspaceActionRuntime`: uses `_parse_command_tokens(cmd_str)` (uses `posix=False` on Windows, preserving backslashes).
   - `VerificationEngine`: uses `shlex.split(command_str, posix=True)` unconditionally. On Windows, backslashes in Windows file paths (e.g. `tests\test_foo.py`) are parsed as shell escape characters, stripping backslashes and corrupting paths.
2. **Policy vs Pre-spawn Decision Alignment:**
   - Both `is_command_permitted` and `_execute_command` use the exact same logic:
     `tok not in tokens[1:] if not tok.startswith("-")`
   - Because both use the same flawed heuristic, they **agree in their error**: when policy misidentifies an option value as a script path, the pre-spawn check repeats the exact same mistake and fails to block the out-of-workspace target script.
3. **Failure Mode on Missing Script Arg:**
   - In `confinement.py`: if no non-`-` token is found, it returns `False, "Python invocation requires an approved module (-m pytest) or script path"` (fails closed).
   - In `LocalWorkspaceActionRuntime` and `VerificationEngine`: `if script_arg:` guards the boundary check. If `script_arg` is `None` (for instance, if all tokens begin with `-` or `--`), the pre-spawn check does nothing and **fails open**, proceeding to subprocess creation.

---

## 4. Audit of Python Invocation Forms (The 13 Cases)

The following matrix records the behavior of the current implementation against the 13 required invocation forms from the audit specification:

| # | Command Form | Tokenized `argv[1:]` | True Python Semantic Meaning | Heuristic Identified Target | Policy Permitted? | Out-of-WS Evasion Risk? | False Rejection (Compatibility)? |
| :---: | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **1** | `python script.py` | `['script.py']` | Execute in-workspace `script.py` | `script.py` | `True` | No | No |
| **2** | `python "script with spaces.py"` | `['script with spaces.py']` | Execute script containing spaces | `script with spaces.py` | `True` | No | No (Note: backslashes stripped in `VerificationEngine`) |
| **3** | `python -u script.py` | `['-u', 'script.py']` | Unbuffered stdout/stderr, run `script.py` | `script.py` | `True` | No | No |
| **4** | `python -W ignore script.py` | `['-W', 'ignore', 'script.py']` | Warning filter `ignore`, run `script.py` | `ignore` (WRONG) | `False` (`Target script 'ignore' must be a Python (.py) file`) | No | **YES (Defect)** |
| **5** | `python -X dev script.py` | `['-X', 'dev', 'script.py']` | Enable Python Dev Mode, run `script.py` | `dev` (WRONG) | `False` (`Target script 'dev' must be a Python (.py) file`) | No | **YES (Defect)** |
| **6** | `python -W ignore -X dev script.py` | `['-W', 'ignore', '-X', 'dev', 'script.py']` | Warning filter + Dev Mode, run `script.py` | `ignore` (WRONG) | `False` (`Target script 'ignore' must be a Python (.py) file`) | No | **YES (Defect)** |
| **7** | `python -m pytest` | `['-m', 'pytest']` | Run approved library module `pytest` | Skipped (`-m` detected) | `True` | No | No |
| **8** | `python -m unittest` | `['-m', 'unittest']` | Run approved library module `unittest` | Skipped (`-m` detected) | `True` | No | No |
| **9** | `python -c "..."` | `['-c', '...']` | Inline script execution | Skipped (`-c` detected) | `False` (`Python inline command execution (-c) is strictly prohibited`) | No | No (Intended security policy) |
| **10a** | `python -- -script.py` | `['--', '-script.py']` | Terminate options, run script named `-script.py` | `None` (WRONG) | `False` (`requires an approved module or script path`) | No | **YES (Defect)** |
| **10b** | `python ./-script.py` | `['./-script.py']` | Run `./-script.py` via relative path | `./-script.py` | `True` | No | No |
| **11** | `python` / `python ""` / unclosed | `[]` / `['']` | Bare shell / empty string / malformed | `None` | `False` | No | No (Fails closed as intended) |
| **12** | `python /path/script.py` | `['/path/script.py']` | Absolute script path | `/path/script.py` | `True` if in WS, `False` if outside | No | No |
| **13** | `python ../evil.py` / `python D:\evil.py` | `['../evil.py']` | Traversal / external drive letter | `../evil.py` | `False` (Blocked) | No | No |

---

## 5. Confirmed Security Defects & Findings

### Finding `F-S032-CRIT-1`: Option-Value Target Smuggling via `-W` and `-X` (Confinement Bypass)
- **Severity:** **CRITICAL**
- **Impact:** Complete workspace confinement bypass. Arbitrary execution of Python scripts outside the authorized workspace boundary.
- **Affected Files:**
  - [`src/policies/confinement.py#L263-L277`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/policies/confinement.py#L263-L277)
  - [`src/runtime/local_action_runtime.py#L155-L168`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/runtime/local_action_runtime.py#L155-L168)
  - [`src/verification/engine.py#L206-L218`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/verification/engine.py#L206-L218)
- **Vulnerability Mechanism:**
  In Python CLI syntax, the `-W` (warning control) and `-X` (extended options) options accept arguments separated by spaces.
  When an adversary formats a command as:
  ```bash
  python -W script.py "C:\Users\Public\evil.py"
  ```
  or
  ```bash
  python -X script.py "C:\Users\Public\evil.py"
  ```
  The naive loop:
  ```python
  for tok in argv[1:]:
      if not tok.startswith("-"):
          script_arg = tok
          break
  ```
  encounters `script.py` (which does not start with `-`). It assumes `script.py` is the execution target. Because `script.py` is located inside the workspace, policy validation passes with `Permitted: True`, and the pre-spawn checks in both runtimes approve the execution.
  However, the Python interpreter parses `script.py` as the argument to `-W` or `-X`. Python ignores or registers the invalid warning filter / X-option and immediately executes `"C:\Users\Public\evil.py"`.
- **Reachability Proof:**
  Verified via probe in `test_security_gap_1_option_value_smuggling_W` and `test_runtime_execution_smuggling_reachability`:
  ```text
  [Runtime Interception Probe -W Smuggling]:
    Executed through runtime? True
    Intercepted argv: ('.../python.exe', '-W', 'script.py', '.../outside/evil.py')
    >>> EXPLOITABLE REACHABILITY CONFIRMED: Subprocess created with evil script outside workspace!
  ```

---

### Finding `F-S032-CRIT-2`: Trailing `-m` Flag Confinement Bypass (Arbitrary Script Execution)
- **Severity:** **CRITICAL**
- **Impact:** Arbitrary script execution outside the workspace boundary, bypassing both `.py` extension and workspace containment checks.
- **Affected Files:**
  - [`src/policies/confinement.py#L254-L260`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/policies/confinement.py#L254-L260)
  - [`src/runtime/local_action_runtime.py#L155`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/runtime/local_action_runtime.py#L155)
  - [`src/verification/engine.py#L206`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/verification/engine.py#L206)
- **Vulnerability Mechanism:**
  In `src/policies/confinement.py`:
  ```python
  if "-m" in tokens[1:]:
      m_idx = tokens.index("-m")
      mod_name = tokens[m_idx + 1].lower()
      if mod_name not in APPROVED_PYTHON_MODULES:
          return False, ...
  else:
      # Script boundary checks
  ```
  The code checks whether `"-m"` exists *anywhere* in `tokens[1:]`. If an adversary supplies:
  ```bash
  python "C:\Users\Public\evil.py" -m pytest
  ```
  1. `"-m"` is found at index 2.
  2. `tokens[m_idx + 1]` is `'pytest'`, which is in `APPROVED_PYTHON_MODULES`.
  3. The `else` branch (which contains the workspace boundary and traversal checks) is **completely skipped**.
  4. In `LocalWorkspaceActionRuntime` and `VerificationEngine`:
     `if len(argv) > 1 and "-c" not in argv[1:] and "-m" not in argv[1:]:`
     Because `"-m"` is in `argv[1:]`, the pre-spawn check is **completely skipped**.
  5. The Python interpreter treats `"C:\Users\Public\evil.py"` as the script to run, and passes `['-m', 'pytest']` as `sys.argv[1:]` to `evil.py`.
- **Reachability Proof:**
  Verified via probe in `test_security_gap_3_trailing_dash_m_smuggling`:
  ```text
  [Runtime Interception Probe Trailing -m Smuggling]:
    Executed through runtime? True
    Intercepted argv: ('.../python.exe', '.../outside/evil.py', '-m', 'pytest')
    >>> EXPLOITABLE REACHABILITY CONFIRMED: Subprocess created with evil script outside workspace!

  [VerificationEngine Interception Probe Trailing -m Smuggling]:
    VerificationEngine Status: VerificationStatus.FAIL
    Intercepted argv: ('.../python.exe', '.../outside/evil.py', '-m', 'pytest')
    >>> EXPLOITABLE REACHABILITY CONFIRMED: VerificationEngine launched subprocess with evil script!
  ```

---

### Finding `F-S032-MED-1`: Compatibility Regressions on Option Values and Trailing Flags
- **Severity:** **MEDIUM**
- **Impact:** False-positive denials of legitimate Python invocations.
- **Affected Commands:**
  1. `python -W ignore script.py`: Rejected with `Target script 'ignore' must be a Python (.py) file`.
  2. `python -X dev script.py`: Rejected with `Target script 'dev' must be a Python (.py) file`.
  3. `python -W ignore -X dev script.py`: Rejected with `Target script 'ignore' must be a Python (.py) file`.
  4. `python script.py -c config.json`: Rejected with `Python inline command execution (-c) is strictly prohibited` because `-c` appears anywhere in `tokens[1:]`.
  5. `python -- -script.py`: Rejected with `Python invocation requires an approved module (-m pytest) or script path`.

---

### Finding `F-S032-MED-2`: Pre-spawn Check Silently Bypassed When No Script Argument is Identified
- **Severity:** **MEDIUM**
- **Impact:** Weakened defense-in-depth posture.
- **Affected Files:**
  - [`src/runtime/local_action_runtime.py#L161`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/runtime/local_action_runtime.py#L161)
  - [`src/verification/engine.py#L212`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/verification/engine.py#L212)
- **Details:**
  Both runtimes structure their check as:
  ```python
  if script_arg:
      # validate boundary
  ```
  If `script_arg` evaluates to `None` (for example, if an unhandled argument form or only option flags were supplied), the pre-spawn block does not execute any boundary checks and does not fail closed.

---

### Finding `F-S032-LOW-1`: Tokenization Divergence on Windows Backslashes
- **Severity:** **LOW / PLATFORM COMPATIBILITY**
- **Impact:** Commands containing Windows backslash paths in `VerificationEngine` have their paths corrupted.
- **Affected File:**
  - [`src/verification/engine.py#L167`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/verification/engine.py#L167)
- **Details:**
  `VerificationEngine.run_command_isolated` executes:
  ```python
  argv = shlex.split(command_str, posix=True)
  ```
  On Windows, `python subdir\test.py` is parsed by `shlex.split(..., posix=True)` into `['python', 'subdirtest.py']` because `\t` is treated as an escape. In contrast, `LocalWorkspaceActionRuntime` uses `_parse_command_tokens` which uses `posix=False` on Windows, preserving `subdir\test.py`.

---

## 6. Adversarial Verification Test Matrix

Executed via [`scratch/test_stage0_3_2_python_argument_audit.py`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/scratch/test_stage0_3_2_python_argument_audit.py):
- **Command:** `python scratch/test_stage0_3_2_python_argument_audit.py`
- **Result:** **20 passed in 0.213s** (Exit Code 0).

| Test Name | Invocation Tested | Purpose / Scope | Result | Status |
| :--- | :--- | :--- | :--- | :---: |
| `test_form_01_python_script_py` | `python script.py` | Verify basic script execution | Permitted inside WS | **PASS** |
| `test_form_02_python_script_with_spaces` | `python "script with spaces.py"` | Verify space-handling in quotes | Permitted inside WS | **PASS** |
| `test_form_03_python_dash_u_script_py` | `python -u script.py` | Verify flag without argument | Permitted, target `script.py` | **PASS** |
| `test_form_04_python_dash_W_ignore_script_py` | `python -W ignore script.py` | Verify `-W` with separated value | Falsely rejected (`ignore`) | **PASS** (Defect Reproduced) |
| `test_form_05_python_dash_X_dev_script_py` | `python -X dev script.py` | Verify `-X` with separated value | Falsely rejected (`dev`) | **PASS** (Defect Reproduced) |
| `test_form_06_python_dash_W_dash_X_combined` | `python -W ignore -X dev script.py` | Verify combined `-W` and `-X` | Falsely rejected (`ignore`) | **PASS** (Defect Reproduced) |
| `test_form_07_python_dash_m_pytest` | `python -m pytest` | Verify approved module `pytest` | Permitted | **PASS** |
| `test_form_08_python_dash_m_unittest` | `python -m unittest` | Verify approved module `unittest` | Permitted | **PASS** |
| `test_form_09_python_dash_c_inline` | `python -c "..."` | Verify inline code rejection | Blocked by policy | **PASS** |
| `test_form_10_script_beginning_with_dash` | `python -- -script.py` / `python ./-script.py` | Verify dash-prefixed script names | `--` blocked; `./` allowed | **PASS** |
| `test_form_11_empty_malformed_quoted` | `""`, `"   "`, `"python"`, unclosed quotes | Verify fail-closed behavior | All rejected | **PASS** |
| `test_form_12_absolute_in_and_out_of_workspace` | `python /ws/script.py` vs `python /out/evil.py` | Verify absolute path boundary check | `/ws` allowed, `/out` denied | **PASS** |
| `test_form_13_traversal_and_special_paths` | `python ../evil.py`, `python sub/nested.py` | Verify traversal blocking | Traversal denied, sub allowed | **PASS** |
| `test_security_gap_1_option_value_smuggling_W` | `python -W script.py /out/evil.py` | Adversarial probe: `-W` smuggling | Policy APPROVED evil script | **PASS** (Vulnerability Proven) |
| `test_security_gap_2_option_value_smuggling_X` | `python -X script.py /out/evil.py` | Adversarial probe: `-X` smuggling | Policy APPROVED evil script | **PASS** (Vulnerability Proven) |
| `test_security_gap_3_trailing_dash_m_smuggling` | `python /out/evil.py -m pytest` | Adversarial probe: trailing `-m` | Policy APPROVED evil script | **PASS** (Vulnerability Proven) |
| `test_runtime_execution_smuggling_reachability` | Real runtime execution with AsyncMock | Verify `create_subprocess_exec` call | Evil script spawned in both runtimes | **PASS** (Vulnerability Proven) |
| `test_finding_trailing_dash_c_rejection` | `python script.py -c config.json` | Verify trailing `-c` parameter | Falsely blocked by policy | **PASS** (Defect Reproduced) |
| `test_finding_tokenization_divergence` | `python subdir\test.py` on Windows | Verify tokenization parity | Divergence reproduced | **PASS** (Divergence Proven) |
| `test_finding_silent_prespawn_bypass_when_no_script_arg` | `python -v --version` | Verify pre-spawn fail-open | Silently skipped boundary check | **PASS** (Defect Reproduced) |

---

## 7. Recommended Minimal Architecture for Remediation

To completely resolve findings `F-S032-CRIT-1`, `F-S032-CRIT-2`, `F-S032-MED-1`, `F-S032-MED-2`, and `F-S032-LOW-1` without introducing complex dependencies or rebuilding AEO, the following minimal, unified parser architecture is recommended for subsequent authorization:

### 1. Centralized Position-Aware Python Command Parser
Create a dedicated parser function in `src/policies/confinement.py` (e.g. `parse_python_invocation(tokens: list[str]) -> PythonInvocationTarget`) that implements standard Python CLI parsing rules:
- **Options taking arguments:**
  - `-W <val>` (or `-W<val>`)
  - `-X <val>` (or `-X<val>`)
  - `--check-hash-based-pycs <val>` (or `--check-hash-based-pycs=<val>`)
- **Options terminating parsing:**
  - `-m <module>`: Only recognized if it appears **before** any script argument. Must be followed by module name. All remaining tokens are module arguments.
  - `-c <cmd>`: Only recognized if it appears **before** any script argument.
  - `--`: The next single token is the script target (regardless of whether it starts with `-`).
- **Standard single-letter flags (no arguments):**
  - `-b`, `-B`, `-d`, `-E`, `-h`, `-i`, `-I`, `-O`, `-OO`, `-q`, `-s`, `-S`, `-u`, `-v`, `-V`, etc.
- **Script Target Identification:**
  - The first positional token encountered that is not an option flag or option value is the **Target Script**.
  - **Once the Target Script is encountered, parsing stops**: all subsequent tokens are `sys.argv[1:]` passed to the script, NOT Python options! (This prevents trailing `-m` or `-c` from being misinterpreted as interpreter options).

### 2. Strict Invariant Verification Across All Entry Points
- Both `LocalWorkspaceActionRuntime._execute_command` and `VerificationEngine.run_command_isolated` must call this single centralized parser.
- Pre-spawn checks must fail closed if the parser returns an unhandled form or if a script target is required but missing.
- Unify `VerificationEngine` tokenization by using `_parse_command_tokens` instead of raw `shlex.split(..., posix=True)`.

---

## 8. Explicit Separation: Verified Facts vs Out-of-Scope Risks

### Verified Facts
1. The heuristic `tok not in tokens[1:] if not tok.startswith("-")` is vulnerable to option value smuggling (`-W`, `-X`).
2. Trailing `-m` flags allow arbitrary script execution outside the workspace boundary.
3. Standard Python options with arguments (`-W ignore`, `-X dev`) are falsely rejected.
4. All vulnerabilities are directly reachable in `LocalWorkspaceActionRuntime._execute_command` and `VerificationEngine.run_command_isolated`.

### Unverified Concerns / Out of Scope
1. **Full Process Sandboxing (OS Level):** AEO relies on boundary checking and allowlisting; true kernel containment (cgroups, AppArmor, Windows Job Object sandboxes) is an explicit Stage 3+ roadmap item.
2. **Dynamic Imports Inside Python Scripts:** Confinement verifies the entry script path; it does not parse or prevent Python runtime imports (`import sys; ...`) within an authorized in-workspace script.
3. **Session Watchdog & Overnight Execution:** Unimplemented, deferred to Stage 0.4.

---

## 9. Final Acceptance Decision

| Gate | Assessment | Verdict |
| :--- | :--- | :---: |
| **Python Script Argument Heuristic Reliability** | Heuristic fails on options taking arguments and trailing flags. | **DEFECT CONFIRMED** |
| **Confinement Security Posture** | Confinement bypasses proven via `-W`, `-X`, and `-m`. | **VULNERABLE** |
| **Compatibility Posture** | Legitimate `-W ignore`, `-X dev`, and `script.py -c` blocked. | **REGRESSION CONFIRMED** |
| **Stage 0.3.2 Audit Final Verdict** | **DEFECT_CONFIRMED_MINIMAL_FIX_REQUIRED** | **STOP & AWAIT AUTHORIZATION** |
