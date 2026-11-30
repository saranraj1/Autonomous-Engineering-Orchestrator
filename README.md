# Autonomous Engineering Orchestrator (AEO)

> A persistent engineering control plane that turns a software specification into verified Git commits through dependency-aware planning, cryptographic human review, isolated Git worktree execution, subprocess verification, self-repair, checkpoint/resume recovery, and a live Control-Plane Web Workbench.

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE.md)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB.svg)](pyproject.toml)
[![FastAPI](https://img.shields.io/badge/Backend-FastAPI-009688.svg)](src/ui_server/app.py)
[![React](https://img.shields.io/badge/Frontend-React%2019%20%2B%20Vite-61DAFB.svg)](frontend/package.json)

---

## Overview

AEO separates **model intelligence** from **engineering discipline**: models propose plans and edits, while deterministic infrastructure enforces human approval gates, workspace confinement, real test execution, budget caps, and tamper-evident provenance.

```text
User / Specification
 ↓
Project Analyzer & Planning Engine
 ↓
Cryptographic Plan Review Gate (SHA-256 Graph Hash)
 ↓
Task Graph Scheduler & Budget Admission
 ↓
Isolated Git Worktree Execution (Antigravity SDK/CLI, Gemini, Dahl, Ollama, Custom)
 ↓
Independent Subprocess Verification & Bounded Self-Repair
 ↓
Morning Engineering Dossier (Mermaid DAG / Sequence / XY Charts, Diffs, Evidence)
 ↓
Pure-Plumbing Git Integration
```

## Key Capabilities

- **Control-Plane Web Workbench (`aeo ui`):** React 19 + FastAPI + SSE live workbench with interactive Task Graph, Run & Worktree inspection, Living Docs Audit, Economics & Policy Governance, and **Morning Engineering Dossier** (with rendered Mermaid DAG flowcharts, repair sequence diagrams, and attempt charts).
- **Persistence & Crash Recovery:** SQLite with WAL durability and schema migrations (`PostgreSQLBackend` available via `[postgres]` extra), plus durable outbox/attempt recovery across control-plane and worker crashes.
- **Cryptographic Human Review Gate:** Plans cannot execute until approved against a canonical SHA-256 graph hash (`aeo review show` / `approve`).
- **Isolated Git Worktrees:** Tasks run in isolated worktrees and integrate via pure Git plumbing (`aeo run`, `aeo integrate`).
- **Multi-Provider LLM Fallback:** Resilient failover across `AntigravitySDKAdapter`, multi-key `GeminiProviderAdapter` (header-authenticated `x-goog-api-key`), `DahlInferenceProviderAdapter`, custom OpenAI-compatible endpoints, and local runtimes.
- **STRIDE-Hardened Security:** Fail-closed session secrets, GitHub OAuth + RBAC (`ADMIN` / `OPERATOR` / `REVIEWER` / `VIEWER`), scoped API tokens, CSRF origin checks, SSRF URL validation, webhook replay protection, and command/path confinement.
- **Living Documentation Audits:** AST drift detection, anchor checking, and secret-sanitized doctests (`aeo doc audit`, `aeo doc doctest`).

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

Edit `.env` to configure your provider keys (e.g., `GEMINI_API_KEY`, `AEO_RUNTIME=auto`) and optional team-auth settings (`AEO_TEAM_AUTH_ENABLED`, `AEO_SESSION_SECRET`).

### Run the Workbench & CLI

```bash
# Start the Control-Plane Web UI (default: http://127.0.0.1:8420)
aeo ui

# Or inspect CLI commands
aeo --help
```

See [HOW_TO_USE_AEO.md](HOW_TO_USE_AEO.md) for the complete operator walkthrough.

---

## Development & Testing

```bash
# Run targeted security, RBAC, and provider tests
pytest tests/test_security_hardening.py tests/test_github_oauth_rbac.py tests/test_multi_provider_fallback.py tests/test_noninferential_guard.py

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

- [Operator Guide](HOW_TO_USE_AEO.md) — CLI & Workbench workflows, configuration, and troubleshooting
- [Contributing](CONTRIBUTING.md) — Development workflow, PR expectations, and design rules
- [Security Policy](SECURITY.md) — Threat boundaries, secrets handling, and vulnerability reporting
- [Code of Conduct](CODE_OF_CONDUCT.md) — Community standards
- [License](LICENSE.md) — MIT License
