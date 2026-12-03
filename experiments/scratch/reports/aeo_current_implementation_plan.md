# AEO Current Implementation & Completion Plan

**Document Version**: 1.0.0  
**Date**: October 18, 2026  
**Role**: Principal Software Engineer & Technical Project Planner  
**Project**: Autonomous Engineering Orchestrator (AEO)  

---

## 1. Overview & Strategy

This completion plan defines the shortest defensible path to bring AEO from its current uncommitted Sprint 2.1 / partial Sprint 3 state into a fully validated, end-to-end autonomous engineering product that fulfills the original vision: **an unattended overnight engineering worker**.

The strategy is sequenced by strict dependency and risk:
1. **Stage 1 (Immediate Defect Closure)**: Fix the 5 localized integration bugs and 2 test fixture mismatches blocking Sprint 3 acceptance without modifying architectural patterns.
2. **Stage 2 (Sprint 3 End-to-End Acceptance)**: Verify all 12/12 end-to-end scenarios in `tests/test_end_to_end_sprint3.py` and achieve 100% pass across Sprint 1, 2, 2.1, and 3 suites.
3. **Stage 3 (Unattended Overnight Worker Pipeline)**: Implement single-command intake-to-report execution (`aeo start` / `--auto-approve`), startup orphan reconciliation, and evidence-backed final summary reports.
4. **Stage 4 (Autonomous Context Acquisition & Browsing)**: Integrate a secure, prompt-injection resistant, read-only technical documentation and search subsystem.

---

## Stage 1: Immediate Defect Closure & Interface Harmonization

### Objective
Close the 5 localized code defects and 2 test fixture mismatches that currently prevent the complete execution of the Sprint 3 integration suite.

### Current Evidence & Rationale
Forensic analysis proved that AEO's core architecture (worktree isolation, process locking, SQLite persistence, verification, and graph scheduling) is fully operational. The 6 failing tests in `tests/test_end_to_end_sprint3.py` are caused by small, localized bugs:
1. Missing `import subprocess` in `src/service/orchestrator.py` (causes `current_branch = None`).
2. Conflation of dirty-repo merge refusal with `INTEGRATION_CONFLICT` in `single_task_loop.py`.
3. Pydantic `min_length=10` on `objective` in `src/planner/schema.py` triggering silent single-task fallback.
4. Missing `raw_output` property on `VerificationResult` in `src/verification/models.py`.
5. Untracked `.env.production` in `disposable_git_repo` fixture triggering dirty-repo refusal.
6. Hardcoded `reviewer_id` in `test_scenario_3`.
7. Summary string mismatch in `test_autonomous_loop_sprint1.py`.

### Work Items
- **W1.1**: Add `import subprocess` to `src/service/orchestrator.py`.
- **W1.2**: In `src/scheduler/single_task_loop.py`, inspect `integ_res.integration_status` before setting `INTEGRATION_CONFLICT`. If refusal was due to dirty working tree, retain `TaskStatus.READY_FOR_INTEGRATION` and record diagnostic.
- **W1.3**: In `src/planner/schema.py`, relax `ProposedTask.objective` to `min_length=3`. In `src/planner/antigravity_provider.py`, log explicit validation diagnostics when falling back.
- **W1.4**: In `src/verification/models.py`, add `@property def raw_output(self) -> str:` returning `f"{self.stdout}\n{self.stderr}".strip()`.
- **W1.5**: In `tests/test_end_to_end_sprint3.py`, update `disposable_git_repo` fixture to write `.env*` to `.git/info/exclude`.
- **W1.6**: In `tests/test_end_to_end_sprint3.py`, update `test_scenario_3` to accept `local-user:` identity prefix.
- **W1.7**: In `tests/test_autonomous_loop_sprint1.py`, align summary label check to `"Total files discovered:"`.

### Acceptance Criteria
- All 12 scenarios in `tests/test_end_to_end_sprint3.py` collect and pass with exit code 0.
- All 7 tests in `tests/test_autonomous_loop_sprint1.py` pass with exit code 0.
- Zero regressions in Sprint 2 (14 tests), Sprint 2 Adversarial (9 tests), and Sprint 2.1 (14 tests).

---

## Stage 2: Sprint 3 Product Completion & Evidence Baseline

### Objective
Formalize Sprint 3 completion, commit the uncommitted working tree changes safely, and establish a clean, verified Git baseline.

### Current Evidence & Rationale
Currently, 22 core source files are modified in working copy, and several critical modules (`src/worktree/`, `tests/test_end_to_end_sprint3.py`) remain untracked. Once Stage 1 tests pass cleanly, this state must be committed with full traceability to close Sprint 3.

### Work Items
- **W2.1**: Execute full regression run across all active test suites.
- **W2.2**: Generate Sprint 3 completion report (`scratch/reports/sprint3_product_completion_report.md`).
- **W2.3**: Stage and commit all Sprint 1-3 changes (`src/`, `tests/`, `docs/`) with a clean descriptive commit message.

### Acceptance Criteria
- Working directory is clean (`git status` shows clean working tree).
- Pytest suite executes 56+ core sprint tests with 100% pass rate.
- Historical evidence preserved without alteration.

---

## Stage 3: Unattended Overnight Worker Pipeline (North-Star Realization)

### Objective
Enable a developer to leave the computer with a single command (`aeo start` / `aeo run --auto-approve`) and return to a comprehensive, evidence-backed report detailing completed, blocked, and verified work.

### Current Evidence & Rationale
Currently, running a project requires 4 manual CLI steps: `init` -> `plan` -> `review approve` -> `run`. An autonomous orchestrator must support unattended operation while preserving safety invariants.

### Work Items
- **W3.1**: Implement `aeo start` CLI command that accepts repository path, specification, and execution budget, chaining inspection, planning, policy audit, approval, and execution into one command.
- **W3.2**: Add `--auto-approve` flag to `aeo plan` and `aeo run` that automatically approves plans satisfying pre-registered budget ceilings and policy compliance rules.
- **W3.3**: Add automatic orphaned worktree reconciliation (`reconcile_orphaned_worktrees`) on orchestrator startup in `execute_project` and `resume_project`.
- **W3.4**: Build comprehensive final summary report generator formatting:
  - Original objective & constraints.
  - Tasks completed, failed, paused, and integrated.
  - Files modified and Git diff summaries.
  - Genuine test verification command results and exit codes.
  - INT-5 repairs attempted and outcomes.
  - Total duration, model token consumption, and budget status.
  - Recommended next human actions.

### Acceptance Criteria
- Executing `aeo start -p <repo> -s <spec>` runs end-to-end to completion without human interaction.
- If interrupted by `SIGINT` or power failure, `aeo resume <project_id>` recovers cleanly without losing or repeating work.
- Final report is emitted in markdown and JSON format with full cryptographic audit provenance.

---

## Stage 4: Autonomous Context Acquisition & Documentation Browsing Subsystem

### Objective
Equip AEO with the ability to autonomously fetch technical documentation, library reference manuals, and API specifications when facing unfamiliar dependencies or complex error messages.

### Current Evidence & Rationale
Currently, AEO operates strictly within local repository boundaries. For modern polyglot projects, agents frequently encounter framework deprecations or API syntax errors that cannot be resolved from local files alone. This capability must be added as a sandboxed, prompt-injection resistant subsystem.

### Non-Negotiable Boundaries for Browsing Subsystem
1. **Read-Only Context Acquisition**: Browsing tools must NEVER perform external write operations, authenticate with user sessions, or submit forms.
2. **SSRF & Private Network Protection**: Strictly forbid resolution of `localhost`, `127.0.0.1`, RFC 1918 private IP ranges (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`), and AWS/cloud metadata endpoints (`169.254.169.254`).
3. **Indirect Prompt Injection Defense**: External web content must be sanitized, converted to plain markdown text, wrapped in untrusted data delimiters (`<untrusted_web_evidence>`), and explicitly excluded from system prompt instructions.
4. **Evidence Retention & Provenance**: Every web query, URL fetched, HTTP response code, and SHA-256 content hash must be recorded in SQLite `web_evidence` table.
5. **Strict Quota & Timeouts**: Maximum request timeout (15s), maximum response size (100KB), maximum queries per task (3).

### Work Items
- **W4.1**: Implement `src/context/web_fetcher.py` using `urllib` / `httpx` with IP validation and SSRF blocking.
- **W4.2**: Implement `src/context/sanitizer.py` extracting clean text/markdown and neutralizing code injection vectors.
- **W4.3**: Integrate `SearchAndFetchDocsTool` into `LocalWorkspaceActionRuntime` under explicit project permissions.
- **W4.4**: Persist web evidence records in SQLite database under migration v9.
- **W4.5**: Author adversarial test suite verifying SSRF blocking, prompt injection containment, and token bounding.

### Acceptance Criteria
- Adversarial SSRF tests reject internal network access attempts.
- Injected prompts inside fetched web pages are treated strictly as untrusted data and do not alter task execution flow.
- Retrieved documentation successfully resolves compilation/verification errors in dependent tasks.

---

## 5. Master Timeline & Sequencing

| Stage | Focus | Primary Deliverable | Risk Level |
| :--- | :--- | :--- | :--- |
| **Stage 1** | Immediate Defect Closure | 5 targeted bug fixes in existing files; 2 fixture updates | Low (Local edits only) |
| **Stage 2** | Sprint 3 Acceptance & Clean Git Tree | 12/12 passing Sprint 3 E2E tests; clean Git baseline | Low |
| **Stage 3** | Unattended Overnight Pipeline | `aeo start` CLI; auto-reconciliation; evidence report | Medium (UX & recovery) |
| **Stage 4** | Autonomous Browsing Subsystem | SSRF-safe documentation retrieval tool & test suite | Medium (Security & injection) |
