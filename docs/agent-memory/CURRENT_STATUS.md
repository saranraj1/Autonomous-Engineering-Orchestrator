# AEO Current Status
*Branch:* `feat/ux-progressive-workbench` (branched from `feat/budget-aware-task-routing` @ `3734a51`)  
*Last Updated:* 2026-11-29

## Operational Summary
- **Direction A — Progressive Linear Workbench UX Decluttering:**
  - `frontend/src/components/Sidebar.tsx`, `TopBar.tsx`, `App.tsx`: Grouped 11 routes into 3 sections (`WORKFLOW`, `INTELLIGENCE & QA`, `ADMIN`) with `236px <-> 56px` `localStorage`-persisted collapse toggle (`Collapse`), replaced `(ACTIVE)` stage pill boxes with an underline TopBar stepper, and added dismissible contextual Next-Step Flow banners between milestones.
  - `frontend/src/views/OverviewView.tsx`, `ExecutionView.tsx`, `PlanDagView.tsx`: Folded secondary intake options behind a single-line `Execution & Git Options` summary drawer (`Customize`), replaced `ExecutionView`'s 9-pill status strip with a single-line ribbon + `Runtime Config` popover + connected vertical dot `Lifecycle` rail, and streamlined `TaskGraphNode` pills.
  - `frontend/src/views/SettingsEnvView.tsx`, `MorningReportView.tsx`: Split Settings into 4 tabs (`Project Preferences`, `API Keys & .env`, `Custom Models`, `Governance & Constitution`) and added Dossier section jump pills (`Summary & DAG`, `Sign-Off`, `Files`, `Task Diffs`).
  - `tests/test_aeo_100_completion.py`: Cleared `_OLLAMA_PROBE_CACHE` inside `test_ollama_factory_mode_and_health_check` to prevent order-dependent cache leaks after unmocked `/api/health` calls.
- **Latest Verification (`feat/ux-progressive-workbench`):**
  - `cd frontend && npm run build` (`tsc --noEmit && vite build`): passed cleanly (`26.89s`).
  - `python -m pytest -q tests/test_ui_server_api.py tests/test_budget_aware_routing.py tests/test_aeo_100_completion.py`: `25 passed in 78.10s`.
  - Live Browser QA (`1440x900`) on `http://127.0.0.1:8429` verified sidebar collapse persistence, underline stepper, collapsed intake drawer, `Runtime Config` popover, 4 Settings tabs, and Morning Dossier jump pills with `0` console/HTTP errors.
- **Prior Milestones on Ancestor Branches:** Budget-Aware Task Admission + Q1-A Model Rescue + Safe Pivot (`feat/budget-aware-task-routing` @ `3734a51`, `62 passed`); Split Live I/O + `celldag` live build + Morning Dossier v2 (`feat/aeo-live-io-preview` @ `6459cf5`).

## Host Environment Boundaries (Honest Notes)
- Host lacks standalone `psql`/PostgreSQL daemon, `qemu-system-x86_64`, and `stripe` CLI binaries (`PostgreSQLBackend` DDL/unit tests and HMAC-SHA256 webhook verification run via Python/SQLite/TestClient).
- Local Ollama daemon responds on `http://127.0.0.1:11434`, though cold model generation on low free host RAM (~1 GB) can exceed 30-45s (`ProviderTimeoutError`); keep `AEO_RUNTIME=local` for fast offline unit test runs.
