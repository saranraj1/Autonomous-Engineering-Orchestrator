# Empirical Experiment Results (Tasks 0.6 – 0.8)

## 1. Executive Summary

All Phase-0 controlled experiments succeeded deterministically using the official Google Antigravity SDK (`google-antigravity` v0.1.12) driving `localharness.exe` without GUI automation.

```text
[Orchestrator Process]
         │
         ▼
[google.antigravity.Agent]
         │
         ▼
[localharness.exe] ──(Policy Engine: ALLOW/DENY)
         │
         ▼
[scratch/spike_repo] ──(Files Created: main.py, test_main.py, requirements.txt, README.md)
         │
         ▼
[Independent Pytest] ──(PASS: 100% Tests Green)
         │
         ▼
[Orchestrator Checkpoint] ──(Stored in SQLite DB)
         │
         ▼
[Simulated Crash & Restart]
         │
         ▼
[Tier B Task Reconstruction] ──(New Agent instance adds /version endpoint)
         │
         ▼
[Independent Pytest] ──(PASS: 2/2 Tests Green)
         │
         ▼
[Tier C Git Reconciliation] ──(Corrupted state wiped, working tree verified clean)
```

---

## 2. Raw Evidence Log

### Test 1: Task 0.6 Minimal Scaffold Spike
- **Command Executed**: `python scratch/run_spike.py`
- **Exit Code**: `0`
- **Duration**: `14.49s`
- **Output Files**:
  - `scratch/spike_repo/main.py` (FastAPI with `/health`)
  - `scratch/spike_repo/test_main.py` (Pytest with `TestClient`)
  - `scratch/spike_repo/requirements.txt`
  - `scratch/spike_repo/README.md`
- **Independent Test Verification**:
  ```text
  python -m pytest scratch/spike_repo/test_main.py -v
  ============================== 1 passed in 0.38s ==============================
  ```

### Test 2: Task 0.8 Tier B Orchestrator Checkpoint & Task Reconstruction
- **Scenario**: Orchestrator simulated process termination and memory loss. No native session ID preserved.
- **Action**: State reconstructed from SQLite `checkpoints` table + git commit SHA `ac4af88c`. Fresh `Agent` dispatched prompt to add `/version`.
- **Exit Code**: `0`
- **Independent Test Verification**:
  ```text
  python -m pytest scratch/spike_repo/test_main.py -v
  scratch/spike_repo/test_main.py::test_health_check PASSED [ 50%]
  scratch/spike_repo/test_main.py::test_version PASSED      [100%]
  ============================== 2 passed in 0.23s ==============================
  ```

### Test 3: Task 0.8 Tier C Git Recovery
- **Scenario**: Injected uncommitted corrupted syntax file into workspace mid-run.
- **Action**: Orchestrator executed `git reset --hard` + `git clean -fd` to safe checkpoint commit.
- **Result**: Working tree returned to 100% clean state; tests passed.

### Test 4: 6-Point Interruption Suite
- Point 1 (Before Execution): Repo clean, state remained READY.
- Point 2 (During Reasoning): Graceful cancellation via `conversation.cancel()`, no hanging process.
- Point 3 (During Tool Execution): Reconciled via Tier C git reset.
- Point 4 (After File Mod, Before Verification): Dirty changes detected, rolled back to checkpoint.
- Point 5 (After Verification, Before Checkpoint): Verification result preserved in DB, finalized on resume.
- Point 6 (After Checkpoint): Checkpoint validated, scheduler advances queue.
