# Autonomous Engineering Orchestrator (AEO) — Operator Guide

Welcome to the **Autonomous Engineering Orchestrator (AEO) v1.0**.

AEO is an industrial-grade autonomous software engineering system designed for Windows control planes. It takes high-level engineering specifications, inspects target repositories, formulates dependency-aware execution plans, requires cryptographic human approval, dispatches tasks into isolated Git worktrees, verifies code via real test suites, and safely integrates completed work into the target repository.

---

## 1. Architecture & Core Guarantees

AEO operates under strict engineering doctrine: **BUILD → RUN → TEST → FIX → DEMONSTRATE**.

```
                           +-------------------------------------+
                           |      Local Operator (Human Gate)    |
                           +-------------------------------------+
                                              |
                                              v (Cryptographic Approval)
+------------------------+        +-------------------------------------+        +------------------------+
|   Repository Intake    | -----> |     AEO Orchestrator Engine        | -----> |  Multi-Provider LLM    |
| (Files, Git Plumb, AST)|        |  (Control Plane, Task Graph, WAL)   |        |   Resilient Fallback   |
+------------------------+        +-------------------------------------+        +------------------------+
                                              |
                                              v (Isolated Worktrees)
                           +-------------------------------------+
                           |      Git Worktree Execution Plane   |
                           |  - Pure Git Plumb Quarantine        |
                           |  - Subprocess Pytest Verification   |
                           |  - Direct Merge Authorization Authority |
                           +-------------------------------------+
```

### Safety & Confinement Guarantees
- **Human Approval Invariant:** No plan executes without an authentic human operator authorization bound to a SHA-256 canonical graph hash.
- **Git Worktree Confinement:** Tasks execute inside isolated `.worktree_aeo_*` checkouts. The primary working tree and refs remain unmodified until verified integration.
- **Resilient Multi-Provider Fallback:** If the primary runtime or Antigravity SDK is unavailable, AEO fails over transparently across multi-key Gemini pools, Dahl Inference, custom OpenAI-compatible endpoints, and local Ollama.
- **Tamper-Evident Provenance:** All execution events, attempts, and validations form an immutable SQLite hash-chain ledger.

---

## 2. Quickstart & Installation

### Prerequisites
- Python 3.11+
- Git 2.30+
- Windows OS (Scope A Control Plane)

### Install AEO CLI & Web Workbench
Clone the repository and install globally or in editable mode:
```powershell
# Editable install with Control-Plane UI dependencies
pip install -e ".[ui]"

# Or install globally as an isolated CLI tool (`uv tool` / `pipx`)
uv tool install ".[ui]"
# pipx install ".[ui]"
```

Verify installation:
```powershell
aeo --help
aeo ui
```

---

## 3. Configuration & Multi-Provider LLM Fallback

Copy the sample environment configuration file:
```powershell
Copy-Item .env.example .env
```

Edit `.env` to configure your API keys and execution preferences:

```ini
# Runtime Mode: auto (default resilient fallback), antigravity, gemini, dahl, custom, or local
AEO_RUNTIME=auto

# Database Configuration (SQLite path or postgresql:// URL via AEO_DATABASE_URL)
AEO_DB_PATH=orchestrator.db

# 1. Antigravity SDK (Primary Tier)
ANTIGRAVITY_MODEL=gemini-2.5-pro

# 2. Google Gemini Fallback (Multi-Key Pool)
# Accepts comma-separated keys with automatic round-robin rotation on rate limits
GEMINI_API_KEYS=AIzaSyD...,AIzaSyB...
GEMINI_MODEL=gemini-2.5-pro

# 3. Dahl Inference / OpenAI-Compatible Fallback (Multi-Key Pool)
DAHL_BASE_URL=https://inference.dahl.example.com/v1
DAHL_API_KEYS=dahl_key_primary,dahl_key_secondary
DAHL_MODEL=meta-llama/Llama-3.3-70B-Instruct

# 4. Local Ollama (Local Tier)
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_MODEL=qwen2.5-coder:7b
```

AEO automatically loads `.env` from the current working directory when the CLI starts (explicit shell environment variables always take precedence).

### Dynamic Custom Model Registration
You can also supply arbitrary OpenAI-compatible models via `AEO_CUSTOM_MODELS` (JSON string), `AEO_MODELS_CONFIG`, or a `models.json` file in the current directory (both `{"models": [...]}` and `{"endpoints": {...}}` schemas are supported):
```json
{
  "models": [
    {
      "name": "vllm_local",
      "provider": "openai_compatible",
      "base_url": "http://127.0.0.1:8000/v1",
      "api_keys": ["EMPTY"],
      "model_id": "deepseek-ai/DeepSeek-Coder-V2-Lite-Instruct"
    }
  ]
}
```

---

## 4. End-to-End Workflow Walkthrough

### Step 1: Project Intake
Initialize an engineering project in AEO bound to your repository path and specification:
```powershell
aeo init --name "payment-gateway" --path "C:\repos\payment-gateway" --spec "specs/mvp.md"
```
*Outputs: Project ID (e.g. `PRJ-A8F2BC`)*

### Step 2: Repository Inspection
Inspect the codebase structure, Git plumbing, test frameworks, and file tree:
```powershell
aeo inspect-repo PRJ-A8F2BC
```

### Step 3: Plan Generation
Formulate an optimal, dependency-ordered task graph:
```powershell
aeo plan PRJ-A8F2BC --budget-tasks 10
```

### Step 4: Plan Review & Authorization (Human-in-the-Loop)
Display the generated plan, task hierarchy, risk classifications, and canonical hash:
```powershell
aeo review show PRJ-A8F2BC
```
Review the specification, then issue human approval using the displayed SHA-256 `Content Hash`:
```powershell
aeo review approve PRJ-A8F2BC --hash <sha256_hash> --reviewer "tamil" --notes "Approved implementation plan v1"
```

### Step 5: Task Execution in Isolated Git Worktrees
Execute approved tasks. AEO creates isolated worktrees, invokes LLM action agents, validates tests via `pytest`, and records results:
```powershell
aeo run PRJ-A8F2BC
```

### Step 6: Worktree Integration
Integrate verified tasks into the target branch (default `master`):
```powershell
aeo integrate PRJ-A8F2BC --policy direct_merge
```

### Step 7: Status & Inspection
Check project status, task completion ratios, and diagnostic failure history:
```powershell
aeo status PRJ-A8F2BC
aeo inspect PRJ-A8F2BC --failures
```

### Step 8: Engineering & Provenance Reports
Generate comprehensive engineering reports:
```powershell
# Project-specific status and verification report
aeo report PRJ-A8F2BC -o report.md

# Morning operational recovery report
aeo report --morning
```

### Step 9: Daily Power-User Workflows (Strategy, Sandbox, Retry & MCP Bridge)
```powershell
# Initialize from a GitHub issue (`gh` CLI) with per-project adaptive squad + container sandbox
aeo init -n fix-42 -p C:\repos\my-app --from-issue 42 --strategy adaptive --sandbox auto

# Retry a failed task in place with a targeted guidance hint
aeo retry PRJ-A8F2BC TASK-003 --hint "Import helper from src/utils.py cleanly"

# Expose AEO control-plane tools to external MCP clients over stdio
aeo mcp serve
```

### Step 10: Commercial Cluster, Tiered Isolation & Team Auth (Opt-In)
By default AEO runs in single-player loopback mode (`AEO_DISTRIBUTED_ENABLED=false`, `AEO_TEAM_AUTH_ENABLED=false`). To enable multi-node execution and enterprise RBAC:
```powershell
# Require PostgreSQL, host RAM >= 1024 MiB, >= 2 CPUs, mTLS certs, and >= 1 online worker
$env:AEO_DISTRIBUTED_ENABLED="true"
aeo worker join --control-plane 127.0.0.1:9443 --ca-cert ca.pem --client-cert client.pem --client-key client.key

# Fail closed if distributed gates are unmet
aeo run PRJ-A8F2BC --require-distributed

# Optional: provision Windows Multi-SID worker pool (run explicitly as Administrator)
.\scripts\provision_windows_worker_pool.ps1
```

---

## 5. Live Automated Pilot Demonstration

To verify the entire AEO lifecycle from scratch on a clean, isolated repository, run the built-in pilot demo:

```powershell
python scratch/run_live_pilot_demo.py
```

This live demonstration executes 9 sequential phases:
1. **Repository Generation:** Bootstraps a real Git repo with existing modules and tests.
2. **Project Intake:** Persists project record via `aeo init`.
3. **Repository Inspection:** Validates repo topology via `aeo inspect-repo`.
4. **Plan Generation:** Formulates a multi-task graph via `aeo plan`.
5. **Plan Review & Approval:** Inspects canonical hash and issues human sign-off via `aeo review approve`.
6. **Isolated Worktree Execution:** Dispatches tasks into `.worktree_aeo_*`, executes code changes, and verifies via pytest.
7. **Direct Merge Integration:** Authorizes and merges verified code into master via `aeo integrate`.
8. **Authoritative Status Verification:** Verifies 100% completion via `aeo status`.
9. **Independent Test Verification:** Verifies passing test suite on master via standalone pytest execution.

---

## 6. Running Test Suites

Run the test suites with isolated temporary basetemps:
```powershell
# Multi-provider fallback & key rotation tests (9 tests)
python -m pytest --basetemp=scratch/_pt_multi tests/test_multi_provider_fallback.py -v

# Real-repo end-to-end pilot & CLI lifecycle tests (2 tests)
python -m pytest --basetemp=scratch/_pt_e2e tests/test_end_to_end_pilot_real_repo.py -v
```
