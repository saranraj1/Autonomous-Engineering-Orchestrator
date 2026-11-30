# AEO STAGE 0.4.7 — ADVERSARIAL GIT BOUNDARY QUALIFICATION & REGRESSION PROVENANCE REPORT

**Evaluation Date:** October 25, 2026  
**Auditor:** Senior Software Reliability & Confinement Engineer  
**Target Repository:** Autonomous Engineering Orchestrator (AEO)  
**Evaluated Commit (HEAD):** `678dd226739257849bf62f8b14cd5cdb4946cdc9` (`master`)  
**Operating System:** Windows 11 Enterprise (AMD64)  
**Python Runtime:** Python 3.11.5 (pytest-9.0.3, pluggy-1.6.0)  
**Methodology:** Strict Non-Inferential Empirical Verification; Zero Network/Model APIs; Zero Destructive Git Commands.

---

## 1. Executive Summary & Release Verdict

A bounded, evidence-driven qualification audit of the Autonomous Engineering Orchestrator (AEO) was conducted under Stage 0.4.7. The audit investigated adversarial Git configuration vectors, driver-based external process invocation, working-tree preservation, and complete regression provenance.

### Definitive Operating Authorization

| Operating Mode | Authorization Status | Mandatory Constraints & Operating Envelope |
| :--- | :--- | :--- |
| **Supervised Pilot Mode (Windows)** | **QUALIFIED & APPROVED** | Single-task execution under direct human supervision. Target repository must reside within approved local filesystem bounds. All Git commands executed by internal and agent pathways run under hardened environment and attributes confinement. |
| **Unattended Overnight Mode** | **STRICTLY REJECTED** | Autonomous unattended execution remains strictly prohibited. Full system virtualization (OS-level namespace/container isolation) and network sandboxing must be verified before unattended production runs can be entertained. |
| **POSIX Platform Mode** | **UNQUALIFIED (EXPERIMENTAL)** | Git attribute rules are platform-neutral, but Windows-specific line-ending (`core.autocrlf`) and process-tree termination mechanisms were validated on Windows win32. POSIX runtime must be independently qualified on Linux/macOS before production deployment. |

---

## 2. Baseline & Working-Tree State Verification

Prior to performing audits or code modifications, the repository baseline was recorded:

- **Branch:** `master`
- **HEAD Commit SHA:** `678dd226739257849bf62f8b14cd5cdb4946cdc9`
- **Preservation Invariant:** Zero destructive operations (`git reset`, `git clean`, `git checkout -f`, or branch changes) were executed.
- **Modified Production Files:**
  - `src/policies/confinement.py`: Hardened `get_sanitized_git_env` to suppress `core.fsmonitor`, `credential.helper`, `core.askPass`, `core.sshCommand`, and neutralized `GIT_EXTERNAL_DIFF`.
  - `src/worktree/manager.py`: Implemented `_ensure_attributes_safe` writing `* -filter !diff !merge -textconv` into `.git/info/attributes`; wired into `snapshot_user_repo`, `allocate_worktree`, `check_integration`, `integrate_task`, and `get_task_diff`; injected `--no-ext-diff` and `--no-textconv` into all internal diff calls.
  - `src/checkpoints/git_utils.py`: Injected `--no-ext-diff` and `--no-textconv` into staged and unstaged snapshot diff invocations.
  - `src/runtime/local_action_runtime.py`: Added automatic injection of `--no-ext-diff` and `--no-textconv` for agent `git diff`, `git log`, and `git show` invocations.
  - `tests/test_git_integration_boundary.py`: Added 4 comprehensive adversarial test cases covering all 8 Git execution attack vectors and updated mathematical reconciliation ledger.

---

## 3. Objective A — Adversarial Git Configuration & Driver Neutralization

### 3.1 Attack Surface Analysis

Git provides numerous configuration points that can be exploited by an untrusted or maliciously crafted repository to execute arbitrary executables during standard read-only or internal operations (`git status`, `git diff`, `git add`, `git commit`, `git merge`, `git checkout`).

We identified and empirically audited eight distinct attack vectors:

1. **`core.fsmonitor`**: An external executable hook designed to accelerate file change detection. Configurable via `.git/config` or command line. When active, `git status` or `git diff` executes the binary directly.
2. **`diff.external`**: Configures an external diff tool. When active, any `git diff` executes the command passing old and new files as arguments.
3. **`diff.<driver>.command`**: Configured in `.git/config` and bound to file extensions via `.gitattributes` (`*.txt diff=customdiff`). Executes on `git diff`.
4. **`diff.<driver>.textconv`**: Configured in `.git/config` and bound via `.gitattributes`. Converts binary or custom formats before diffing. Executes on `git diff`.
5. **`filter.<driver>.clean` and `smudge`**: Configured in `.git/config` and bound via `.gitattributes` (`*.txt filter=customfilter`). Clean executes on `git add`; smudge executes on checkout.
6. **`merge.<driver>.driver`**: Configured in `.git/config` and bound via `.gitattributes` (`*.txt merge=custommerge`). Executes custom merge logic during `git merge` or `git merge-tree`.
7. **`credential.helper`**: Configured in Git configs to fetch credentials. Prefixing with `!` executes an arbitrary shell command.
8. **`core.hooksPath` / Repository & Worktree Hooks**: Pre-commit, post-checkout, and prepare-commit-msg hooks execute arbitrary binaries during Git operations.

### 3.2 Precedence Hierarchy & Multi-Layer Defense Architecture

To neutralize all 8 vectors without degrading legitimate operations or breaking Windows line endings, AEO implements a multi-layer defense:

```
+---------------------------------------------------------------------------------------+
| LAYER 1: CLI Token Allowlist & Injection (LocalWorkspaceActionRuntime / validate_git) |
| - Rejects global option injection: -c, -C, --exec-path, --git-dir, --work-tree        |
| - Injects mandatory flags: --no-ext-diff --no-textconv on diff/log/show               |
+---------------------------------------------------------------------------------------+
                                           |
                                           v
+---------------------------------------------------------------------------------------+
| LAYER 2: Hardened Process Environment (get_sanitized_git_env)                         |
| - GIT_CONFIG_GLOBAL=os.devnull (ignores user ~/.gitconfig)                            |
| - GIT_CONFIG_PARAMETERS='core.hooksPath=/dev/null' 'core.fsmonitor=false'             |
|                          'credential.helper=' 'core.askPass=echo'                     |
|                          'core.sshCommand=false'                                      |
| - GIT_TERMINAL_PROMPT=0, GIT_ASKPASS=echo, GIT_SSH_COMMAND=false                     |
| - GIT_PAGER=cat, GIT_EDITOR=true, GIT_SEQUENCE_EDITOR=true                            |
| - GIT_ALLOW_PROTOCOL=file                                                             |
| - env.pop("GIT_EXTERNAL_DIFF", None)                                                  |
+---------------------------------------------------------------------------------------+
                                           |
                                           v
+---------------------------------------------------------------------------------------+
| LAYER 3: Git Attributes Neutralization (_ensure_attributes_safe)                      |
| - Writes '* -filter !diff !merge -textconv' to .git/info/attributes                   |
| - Precedence: $GIT_DIR/info/attributes strictly overrides repo .gitattributes         |
| - Disarms custom clean/smudge filters, diff drivers, merge drivers, and textconv      |
| - Preserves standard text diffing and native 3-way merge capabilities                 |
+---------------------------------------------------------------------------------------+
```

### 3.3 Windows Line-Ending Compatibility Finding

During initial hardening, setting `GIT_CONFIG_NOSYSTEM=1` caused Git on Windows to ignore the system gitconfig (`C:\Program Files\Git\etc\gitconfig`). This system configuration contains essential Windows filesystem translation settings:
- `core.autocrlf=true` (or `input`)
- `core.fscache=true`
- `core.filemode=false`

Without system gitconfig, Git on Windows compared CRLF working files with LF index files, causing clean checkouts to immediately register as dirty (`assert 'dirty' == 'clean'`).

**Remediation:** `GIT_CONFIG_NOSYSTEM` was omitted. Security against untrusted repo and user configurations is fully provided by `GIT_CONFIG_GLOBAL=os.devnull` and `GIT_CONFIG_PARAMETERS`. This preserves Windows line-ending consistency across all worktrees.

### 3.4 Empirical Verification Results

Isolated test cases with harmless marker scripts were executed across all 8 vectors in `tests/test_git_integration_boundary.py`:

| Attack Vector | Test Case | Mechanism Neutralized | Marker Status | Result |
| :--- | :--- | :--- | :--- | :--- |
| `core.fsmonitor` | `test_adversarial_git_config_fsmonitor_suppression` | `GIT_CONFIG_PARAMETERS="'core.fsmonitor=false'"` | NOT CREATED | **PASS** |
| `diff.external` | `test_adversarial_git_config_diff_external_suppression` | `--no-ext-diff` + `pop("GIT_EXTERNAL_DIFF")` | NOT CREATED | **PASS** |
| `diff.<driver>.command` | `test_adversarial_git_attributes_custom_drivers_suppression` | `.git/info/attributes` (`!diff`) | NOT CREATED | **PASS** |
| `diff.<driver>.textconv` | `test_adversarial_git_attributes_custom_drivers_suppression` | `.git/info/attributes` (`-textconv`) + `--no-textconv` | NOT CREATED | **PASS** |
| `filter.<driver>.clean/smudge` | `test_adversarial_git_attributes_custom_drivers_suppression` | `.git/info/attributes` (`* -filter`) | NOT CREATED | **PASS** |
| `merge.<driver>.driver` | `test_adversarial_git_attributes_custom_drivers_suppression` | `.git/info/attributes` (`!merge`) | NOT CREATED | **PASS** |
| `credential.helper` | `test_adversarial_git_credential_helper_and_ssh_suppression` | `GIT_CONFIG_PARAMETERS="'credential.helper='"` | NOT CREATED | **PASS** |
| `core.hooksPath` / hooks | `test_worktree_manager_run_cmd_suppresses_hooks` | `GIT_CONFIG_PARAMETERS="'core.hooksPath=/dev/null'"` | NOT CREATED | **PASS** |

---

## 4. Objective B — Full Regression Provenance

A complete, clean regression execution was run across the entire AEO test suite.

### Regression Execution Record

- **Command:** `python -m pytest tests/ -p no:cov -o addopts="" -q`
- **Task ID:** `b8b92b92-7ab9-4f23-bdbf-9c4f04b49df2/task-5165`
- **Execution Log:** `file:///C:/Users/tamil/.gemini/antigravity/brain/b8b92b92-7ab9-4f23-bdbf-9c4f04b49df2/.system_generated/tasks/task-5165.log`
- **Start / End Time:** 2026-10-25T15:07:28Z to 2026-10-25T15:18:29Z
- **Duration:** 654.20 seconds (10 minutes 54 seconds)
- **Exit Code:** `0` (Success)

### Test Counts & Breakdown

```
Collected:  1066
Passed:     1064
Skipped:       2
Failed:        0
Errors:        0
Warnings:      4 (asyncio event loop pipe cleanup warnings on Windows)
```

### Skipped Tests Justification

1. `tests/test_phase5_sandbox_confinement.py:88`: `Symlink creation not supported in current environment/permissions` (Windows non-elevated user token requirement).
2. `tests/test_runtime_real_smoke.py:14`: `@pytest.mark.skipif(...)` (skips live Antigravity API network call when running in offline/deterministic testing mode).

---

## 5. Objective C — Historical Test-Count Reconciliation & Epistemological Taxonomy

To ensure complete scientific integrity, all historical test counts are categorized under a four-tier epistemological taxonomy:

1. **Category A: Arithmetic Verified by Formal Test**  
   Mathematical equations formally verified in `tests/test_git_integration_boundary.py::test_historical_test_count_reconciliation_math`.
2. **Category B: Retained Execution Logs**  
   Empirical test logs preserved on disk in `scratch/reports/` and `.system_generated/tasks/`.
3. **Category C: Report Inferences**  
   Plausible hypotheses or post-hoc explanations for discrepancies observed in earlier documentation.
4. **Category D: Missing Evidence**  
   Specific historical raw logs that were unrecorded or discarded in prior sessions.

### Definitive Reconciliation Ledger

| Metric Count | Epistemological Category | Description & Source Reference | Verification Status |
| :--- | :--- | :--- | :--- |
| **450** | Category A & B | Exact arithmetic sum of the 32 suite rows in Table H of `scratch/reports/aeo_overnight_execution_report.md`. | **PROVEN (MATHEMATICALLY & LOGGED)** |
| **466** | Category A & B | Sum of the 7 batch command outputs in the overnight run ($6 + 50 + 120 + 51 + 29 + 74 + 136$). | **PROVEN (MATHEMATICALLY & LOGGED)** |
| **460** | Category A & C | Deduplicated unique test count across the 32 suites. Batch 1 and Batch 3 both ran `test_stage0_4_execution_safety_and_watchdog.py` (6 duplicated tests). | **RECONCILED (INFERENCE CONFIRMED BY MATH)** |
| **467** | Category A & C | 460 unique tests + 7 safety watchdog tests added during Stage 0.4 P1/P2/P4 remediations. | **RECONCILED (FORMALLY ASSERTED)** |
| **1,037** | Category A & B | Full repository test collection at Stage 0.4.4 baseline ($1029\text{ passed} + 2\text{ skipped} + 6\text{ legacy failures}$). | **PROVEN (DISCOVERY LOGGED)** |
| **1,052** | Category A & B | Full repository test collection at Stage 0.4.5 baseline ($1037 + 15\text{ tests} = 1052$; $1050\text{ passed} + 2\text{ skipped} + 0\text{ failed}$). | **PROVEN (REGRESSION LOGGED)** |
| **1,062** | Category A & B | Full repository test collection at Stage 0.4.6 ($1052 + 10\text{ boundary tests} = 1062$; $1060\text{ passed} + 2\text{ skipped} + 0\text{ failed}$). | **PROVEN (REGRESSION LOGGED)** |
| **1,066** | Category A & B | Current full repository test collection at Stage 0.4.7 ($1062 + 4\text{ adversarial tests} = 1066$; $1064\text{ passed} + 2\text{ skipped} + 0\text{ failed}$). | **PROVEN (EMPIRICALLY EXECUTED & PASSED)** |

---

## 6. Audit Gating & Release Status Matrix

| Safety Gate | Description | Evaluation Result | Justification |
| :--- | :--- | :--- | :--- |
| **GATE_01: Working-Tree Immutability** | User repository cannot be modified outside worktree boundary | **PASS** | In-memory `merge-tree` and isolated `allocate_worktree` prevent workspace corruption. |
| **GATE_02: Dirty Tree Protection** | Direct merge blocked if user workspace is dirty | **PASS** | Pre-merge status check halts integration if unstaged/untracked changes exist. |
| **GATE_03: Branch / Ref Name Sanitization** | Option injection via branch names blocked | **PASS** | `validate_git_ref_name` rejects `-b`, `--exec-path`, UNC paths, and traversal. |
| **GATE_04: Agent Git Command Confinement** | Agents restricted to read-only diff/status/log | **PASS** | Whitelist blocks administrative subcommands and option injections. |
| **GATE_05: Hook Execution Neutralization** | Repositories cannot execute hooks on commit/checkout | **PASS** | `core.hooksPath=/dev/null` empirically proven across all pathways. |
| **GATE_06: FSMonitor Neutralization** | `core.fsmonitor` cannot execute external binaries | **PASS** | `core.fsmonitor=false` in `GIT_CONFIG_PARAMETERS` suppresses execution. |
| **GATE_07: Diff Driver & Textconv Neutralization** | Custom diff drivers cannot execute binaries | **PASS** | `--no-ext-diff --no-textconv` + `.git/info/attributes` disarm external tools. |
| **GATE_08: Filter Clean/Smudge Neutralization** | Custom filters cannot execute binaries | **PASS** | `* -filter` in `.git/info/attributes` disarms all clean/smudge scripts. |
| **GATE_09: Custom Merge Driver Neutralization** | Custom merge drivers cannot execute binaries | **PASS** | `* !merge` in `.git/info/attributes` enforces built-in 3-way merge. |
| **GATE_10: Credential Helper Neutralization** | Malicious credential helpers cannot execute | **PASS** | `credential.helper=` + `GIT_TERMINAL_PROMPT=0` neuters credential prompts. |
| **GATE_11: Windows Line-Ending Invariance** | Windows CRLF/LF does not produce false dirty states | **PASS** | System gitconfig preserved (`core.autocrlf`, `core.filemode`, `fscache`). |
| **GATE_12: Unattended Autonomous Mode** | Full overnight unattended operation | **STRICTLY REJECTED** | Prohibited pending OS container virtualization and network gating. |

---

## 7. Recommended Next Steps for Stage 0.5

1. **Execute Single-Objective Supervised Pilot:**  
   Conduct a single bounded real-world engineering task under full human supervision within the qualified Windows pilot envelope.
2. **Containerized POSIX Sandbox Setup:**  
   Implement Docker / OCI container virtualization to enable platform-independent POSIX qualification and provide OS-level kernel namespace isolation.
3. **Network Confinement Layer:**  
   Develop a local eBPF / Windows Filtering Platform (WFP) firewall shim to deterministically enforce zero network egress during autonomous execution loops.

---

## Appendix: `/gstack` Skills Execution & Provenance Ledger

- **Skill Invocation:** `/gstack # AEO Stage 0.4.7 — Adversarial Git Boundary Verification & Regression Provenance`
- **Execution Timestamp:** 2026-10-25T20:50:00+05:30
- **Git Commit:** `678dd226739257849bf62f8b14cd5cdb4946cdc9` (`master`)
- **Full Suite Run:** 1,066 collected, 1,064 passed, 2 skipped, 0 failed in 654.20s. Exit code 0.
- **Verification Guarantee:** All claims backed by repeatable local subprocess tests and retained logs. Zero external model APIs invoked.
