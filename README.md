# Autonomous Engineering Orchestrator (AEO)

> A persistent engineering control plane that turns a software specification into verified Git commits through dependency-aware planning, cryptographic human review, isolated Git worktree execution, real subprocess verification, bounded self-repair, and a live Control-Plane Web Workbench.

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Release: v1.0.0](https://img.shields.io/badge/Release-v1.0.0-0ea5e9.svg)](CHANGELOG.md)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB.svg)](pyproject.toml)
[![Backend: FastAPI](https://img.shields.io/badge/Backend-FastAPI-009688.svg)](src/ui_server/app.py)
[![Frontend: React 19](https://img.shields.io/badge/Frontend-React%2019%20%2B%20Vite-61DAFB.svg)](frontend/package.json)

---

## Why AEO?

Most autonomous coding agents treat a model's final message (*"All tests pass!"*) as proof of completion. In real repositories, that leads to silent regressions, dirty main branches, unverified code, and lost state when a process crashes.

**AEO separates model intelligence from engineering discipline.** LLMs propose plans and code; deterministic infrastructure enforces human sign-off, workspace isolation, real test execution, budget limits, and tamper-evident provenance.

---

## Architecture & Control-Plane Loop

```text
User Specification
  │
  ▼
Project Analyzer & Planning Engine
  │  (Inspects repo structure, builds dependency DAG)
  ▼
Cryptographic Plan Review Gate (SHA-256 Graph Hash)
  │  (Blocked until human operator approves exact hash)
  ▼
Task Graph Scheduler & Budget Admission
  │
  ▼
Isolated Git Worktree Execution (.worktree_aeo_*)
  │  (Antigravity SDK/CLI · Multi-Key Gemini · Dahl · Ollama · Custom)
  ▼
Independent Subprocess Verification & Bounded Self-Repair
  │  (Classifies failures: Repairable / Security Halt / Workspace Rollback)
  ▼
Morning Engineering Dossier + Pure-Plumbing Git Integration
     (Mermaid DAG, Sequence & XY Charts, Diffs, Token Telemetry)
```

---

## Key Capabilities

- **Cryptographic Human Review Gate:** Every plan produces a canonical SHA-256 graph hash (`aeo review show` / `aeo review approve`). Execution cannot begin without operator approval.
- **Isolated Git Worktree Execution:** Tasks execute in isolated worktrees and integrate into your target branch only through pure Git plumbing after verification passes.
- **Real Subprocess Verification & Bounded Repair:** Runs real `pytest` (or configured verification commands) in a subprocess. An evidence-based classifier distinguishes repairable defects (`CLASS_A`), workspace corruption (`CLASS_B`), security violations (`CLASS_C` — halts immediately), and transient infra errors (`CLASS_D`).
- **Multi-Provider LLM Failover:** Fails over across `AntigravitySDKAdapter`, multi-key `GeminiProviderAdapter` (header-authenticated via `x-goog-api-key`), `DahlInferenceProviderAdapter`, custom OpenAI-compatible endpoints, and local runtimes.
- **Crash-Safe Persistence:** SQLite with WAL durability and schema migrations (`PostgreSQLBackend` available via `[postgres]` extra), durable dispatch outbox, worker heartbeat watchdog, and checkpoint/resume recovery.
- **Control-Plane Web Workbench (`aeo ui`):** React 19 + FastAPI + SSE live UI featuring interactive Task Graphs, Worktree Diff inspection, Living Docs Audit, Economics & Policy Governance, and the **Morning Engineering Dossier** with rendered Mermaid SVG diagrams.
- **STRIDE-Hardened Security:** Fail-closed session secrets in team mode, GitHub OAuth + RBAC (`ADMIN`, `OPERATOR`, `REVIEWER`, `VIEWER`), scoped API tokens, CSRF origin checks, SSRF URL validation, GitHub webhook replay protection, and command/path confinement.
- **Living Documentation Audits:** AST drift detection, anchor verification, and secret-sanitized doctests (`aeo doc audit`, `aeo doc doctest`).

---

## Quickstart

### Prerequisites

- **Python** 3.11+
- **Git** 2.30+
- **Node.js** 18+ *(only required if rebuilding the frontend UI)*

### Installation

```bash
git clone https://github.com/saranraj1/Autonomous-Engineering-Orchestrator.git
cd Autonomous-Engineering-Orchestrator

# Install with Control-Plane Web UI dependencies
pip install -e ".[ui]"

# Optional: include PostgreSQL backend support
pip install -e ".[ui,postgres]"
```

### Configuration

```bash
cp .env.example .env
```

Key environment variables in `.env`:

| Variable | Purpose | Default |
| :--- | :--- | :--- |
| `AEO_RUNTIME` | Runtime mode (`auto`, `antigravity`, `gemini`, `dahl`, `custom`, `local`) | `auto` |
| `GEMINI_API_KEY` | Gemini API key(s) for `GeminiProviderAdapter` | — |
| `AEO_DB_PATH` | SQLite database path (or `AEO_DATABASE_URL` for PostgreSQL) | `orchestrator.db` |
| `AEO_TEAM_AUTH_ENABLED` | Enable GitHub OAuth + RBAC team mode | `false` |
| `AEO_SESSION_SECRET` | Required when `AEO_TEAM_AUTH_ENABLED=true` (fails closed if unset) | — |

### Launch the Workbench or CLI

```bash
# Start the Control-Plane Web Workbench at http://127.0.0.1:8420
aeo ui

# Inspect all CLI commands
aeo --help
```

### Core CLI Workflow

```bash
aeo init -n "My Project" -p /path/to/repo -s "Build feature X"
aeo plan <project_id>
aeo review show <project_id>
aeo review approve <project_id> --hash <content_hash>
aeo run <project_id>
aeo inspect <project_id>
aeo report <project_id>
aeo integrate <project_id>
```

See [HOW_TO_USE_AEO.md](HOW_TO_USE_AEO.md) for the complete operator walkthrough.

---

## Project Structure

```text
├── src/
│   ├── cli/             # Click CLI entrypoints (`aeo`) & service factory
│   ├── planner/         # PlanningEngine, schema validation & providers
│   ├── review/          # SHA-256 cryptographic plan review gate
│   ├── scheduler/       # TaskGraph scheduler & single-task execution loop
│   ├── worktree/        # Isolated Git worktree & pure-plumbing integration
│   ├── runtime/         # Antigravity, Gemini, Dahl, custom & local adapters
│   ├── verification/    # Subprocess verification & provenance collector
│   ├── diagnostics/     # Evidence-based failure classifier & secret redactor
│   ├── persistence/     # SQLite WAL / PostgreSQL repository & migrations
│   ├── policies/        # Command/path confinement & sandbox policies
│   ├── reporting/       # Morning Engineering Dossier (JSON, MD, HTML, Mermaid)
│   └── ui_server/       # FastAPI + SSE server, OAuth/RBAC & static UI bundle
├── frontend/            # React 19 + Vite + Tailwind + Mermaid UI source
├── tests/               # Unit, integration, STRIDE security & recovery suites
├── experiments/         # Quarantined Phase-0 & research/benchmark scripts
└── docs/                # Living architecture docs, ADRs & archived phase reports
```

---

## Development & Testing

```bash
# Run targeted security, RBAC, and provider suites
pytest tests/test_security_hardening.py tests/test_github_oauth_rbac.py tests/test_multi_provider_fallback.py tests/test_noninferential_guard.py

# Run CLI & control-plane integration suites
pytest tests/test_cli.py tests/test_phase4_control_plane_integration.py

# Rebuild the frontend UI bundle (outputs to src/ui_server/static/)
npm install --prefix frontend
npm run build --prefix frontend
```

---

## Core Principles

1. Models provide intelligence; infrastructure provides discipline.
2. Agent claims are not evidence.
3. Verification is required for completion.
4. Raw evidence must be preserved.
5. Persistent state must survive model context loss.
6. Runtime/provider boundaries must remain explicit.
7. Never bypass provider access controls.
8. Build the smallest system that can prove the next assumption.

---

## Documentation & Community

- [Operator Guide](HOW_TO_USE_AEO.md) — End-to-end CLI & Workbench workflows
- [Changelog](CHANGELOG.md) — Release history (`v1.0.0`)
- [Contributing](CONTRIBUTING.md) — Development workflow and PR standards
- [Security Policy](SECURITY.md) — Threat boundaries and vulnerability reporting
- [Code of Conduct](CODE_OF_CONDUCT.md) — Community standards
- [License](LICENSE) — MIT License
