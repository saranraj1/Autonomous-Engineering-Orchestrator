# ADR-007: Phase 0 Runtime Selection Decision (Gate A Final)

## Status: ACCEPTED (Gate A Passed with Explicit Auth Constraints)

## Selected Runtime: **PRIMARY RUNTIME — TECHNICAL GO: Google Antigravity SDK (`google-antigravity`)**

---

### 1. Decision Summary & Clear Distinction

Based on rigorous empirical experiments (Tasks 0.1 through 0.9) and exhaustive SDK source audits:

1. **TECHNICAL RUNTIME VERDICT: `PRIMARY RUNTIME — TECHNICAL GO (Google Antigravity SDK v0.1.12)`**
   - Headless programmatic Python execution is verified.
   - Bundled `localharness.exe` provides robust wire-level policy controls and builtin engineering tools.
   - Independent verification, Tier B SQLite task reconstruction, Tier C Git recovery, and 6-point interruption handling are 100% functional without GUI automation.

2. **AUTHENTICATION & ECONOMICS VERDICT: `API-KEY / VERTEX CREDENTIAL PATH REQUIRED`**
   - **Direct Consumer Google AI Pro Entitlement Integration**: **NOT AVAILABLE** in the tested `google-antigravity` SDK (v0.1.12).
   - `GeminiAPIEndpoint` requires `GEMINI_API_KEY`.
   - `VertexEndpoint` requires `GOOGLE_CLOUD_PROJECT` + `GOOGLE_CLOUD_LOCATION` (ADC) or Express API key.
   - `LocalOpenAIAgentConfig` connects to local/proxy/gateway endpoints via `base_url`.
   - The user's consumer Google AI Pro subscription entitlement does **NOT** automatically grant API-key-free headless SDK access.

```text
Orchestrator Control Plane (Python / SQLite / AsyncIO)
                      │
                      ▼
        google-antigravity SDK (Agent)
        [Auth: GEMINI_API_KEY / Vertex ADC / Local base_url]
                      │
                      ▼
     localharness.exe (Official Agent Harness)
         ├── Wire-Level Policy Engine
         ├── Builtin Engineering Tools
         └── Workspace Containment
```

---

### 2. Quota Visibility Verdict

- **External Provider Quotas (RPM / TPM / RPD)**: **NOT PROGRAMMATICALLY QUERYABLE**.
- **Internal Resource Budget**: Authoritatively tracked and enforced by our orchestrator (`ExecutionBudget`: wall-clock timeout, max task retries, max task attempts, and model invocation counters).
- **Failure Policy**: External rate limiting or quota exhaustion triggers immediate state checkpoint, task pause, and graceful exit—never blind retry loops.

---

### 3. Known Limitations & Explicit Assumptions

1. **Limitation**: Native session memory in `localharness.exe` (Tier A) is ephemeral across standalone process restarts. The orchestrator must always rely on Tier B (SQLite DB task reconstruction) + Tier C (Git commit reconciliation).
2. **Limitation**: The legacy `@google/gemini-cli` is sunsetted (`IneligibleTierError` / `UNSUPPORTED_CLIENT`).
3. **Limitation**: `antigravity-ide chat` launches desktop GUI windows and cannot be used for headless background orchestration.
4. **Assumption**: The developer/operator provides either a valid `GEMINI_API_KEY`, Vertex AI credentials, or a local OpenAI-compatible endpoint URL for the Antigravity SDK runtime.

---

### 4. Evidence-Based Verification Checklist

- [x] **SDK Surface & Packaging Verified**: `google-antigravity` (v0.1.12) installs cleanly, bundles `localharness.exe`, and exposes native Python async `Agent` and `Conversation` interfaces.
- [x] **End-to-End Real Task Executed**: Created minimal FastAPI service (`main.py`, `test_main.py`, `requirements.txt`, `README.md`) in isolated sandbox in `14.49s`.
- [x] **Independent Verification Passed**: Pytest ran outside the agent process, achieving 100% green passing tests.
- [x] **Fail-Closed Security Policies Enforced**: Denied sensitive paths (`.env`, `.ssh`) and destructive shell commands at the protobuf wire layer.
- [x] **Tier B Orchestrator Reconstruction Proven**: Reconstructed and advanced task context from SQLite database + git commit SHA without relying on native session memory. Pytest passed (2/2).
- [x] **Tier C Git Recovery Proven**: Wiped corrupted uncommitted files and reconciled workspace to checkpoint SHA deterministically.
- [x] **6-Point Interruption Suite Passed**: Verified safety across all 6 key lifecycle interruption points.
- [x] **Zero GUI Automation**: 100% headless programmatic API execution.

---

### 5. Gate A Status: **OFFICIALLY CLEARED FOR PHASE 1**
