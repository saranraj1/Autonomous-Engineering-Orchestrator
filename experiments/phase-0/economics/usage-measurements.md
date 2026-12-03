# Usage Measurements & Empirical Metrics (Task 0.9)

## 1. Experiment Measurements Log

### Experiment A: Minimal FastAPI Scaffold Spike (Task 0.6 & 0.7)
- **Runtime**: `google.antigravity.Agent` (`LocalOpenAIAgentConfig` -> `localharness.exe`)
- **Model**: `gemma4:31b-cloud` (Tool-capable)
- **Wall-Clock Duration**: 14.49 seconds
- **Files Created**: 4 (`main.py`, `test_main.py`, `requirements.txt`, `README.md`)
- **Tools Invoked**: `CREATE_FILE` (4 calls)
- **Independent Verification**: `pytest` passed (1 test: `test_health_check` in 0.38s)

### Experiment B: Task Reconstruction from Checkpoint (Task 0.8 Tier B)
- **Runtime**: Fresh `google.antigravity.Agent` instance (reconstructed from SQLite checkpoint + git commit `ac4af88c`)
- **Model**: `gemma4:31b-cloud`
- **Wall-Clock Duration**: 18.12 seconds
- **Files Modified**: 2 (`main.py`, `test_main.py` adding `/version` endpoint and test)
- **Independent Verification**: `pytest` passed (2 tests: `test_health_check`, `test_version` in 0.23s)

### Experiment C: Workspace Dirty State & Git Rollback (Task 0.8 Tier C)
- **Interruption Injected**: Corrupted half-written file on disk
- **Reconciliation Action**: `git reset --hard` + `git clean -fd`
- **Duration**: 0.05 seconds
- **Status After Recovery**: 100% clean working tree, verification passed

---

## 2. Execution Budget Controls

The orchestrator enforces the following limits:
- `max_wall_clock_seconds`: 300s per task
- `max_retries`: 3 attempts
- `max_parallel_tasks`: 1 (MVP)
- `max_tool_calls`: 50 per task
