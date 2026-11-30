# Roadmap

## Phase 0 — Antigravity Runtime Feasibility

Primary question:

> Can our control plane legitimately and reliably orchestrate the official Antigravity SDK or CLI without GUI automation and without unnecessarily introducing an API key?

Test:

```text
SDK
 ↓
CLI
 ↓
real repository task
 ↓
verification
 ↓
checkpoint
 ↓
interruption
 ↓
resume
```

Resolve:

- authentication;
- programmatic invocation;
- lifecycle;
- tool access;
- quota;
- billing surface;
- Pro entitlement behavior.

## Phase 0B — Ollama Experiment

Independently benchmark the local 4B model.

If useful, it may later handle low-risk auxiliary reasoning.

If not, ignore it.

## Phase 1 — Minimal Autonomous Runner

Build:

- one repository;
- one task;
- Antigravity runtime adapter;
- verification;
- SQLite;
- checkpoint;
- resume;
- execution budget;
- structured logs.

## Phase 2 — Persistent Task Graph

Add:

- dependencies;
- priorities;
- acceptance criteria;
- multiple sequential tasks.

## Phase 3 — Recovery

Add:

- failure classification;
- repair;
- bounded retries;
- recovery checkpoints.

## Phase 4 — Dynamic Discovery

Turn large project specifications into bounded dynamically discovered tasks.

## Phase 5 — Engineering Constitution

Integrate `.agent/constitution` and policies into task execution.

## Phase 6 — Documentation Engine

Generate and validate applicable project documentation.

## Phase 7 — Auxiliary Model Routing

Only if Ollama/other providers prove useful.

## Phase 8 — Multi-Agent Evaluation

Only after single-agent reliability is measured.

## Phase 9 — Production Platform

Potential:

- remote workers;
- dashboard;
- PostgreSQL;
- distributed execution;
- multiple runtime adapters.
