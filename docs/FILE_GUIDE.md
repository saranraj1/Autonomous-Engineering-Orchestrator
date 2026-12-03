# Documentation File Guide

## Product

- `PRD.md` — what the product must do and why.
- `TRD.md` — technical architecture and requirements.
- `IMPLEMENTATION_PLAN.md` — phased implementation sequence.

## Core architecture

- `docs/architecture.md` — control-plane/execution-plane architecture.
- `docs/task-graph.md` — automatic decomposition and scheduling.
- `docs/verification.md` — evidence and completion.
- `docs/persistence.md` — checkpoints and resume.
- `docs/security.md` — security boundaries.
- `docs/model-routing.md` — future auxiliary model routing.
- `docs/economics.md` — execution budgets.
- `docs/documentation-system.md` — documentation engineering.
- `docs/roadmap.md` — product evolution.
- `docs/PROJECT_PLAN.md` — concise project-level plan.

## Archived Reports & Experiments

- `docs/archive/phases/` — historical phase closeouts, pilot reports, and forensic audits (`phase-0.md`, `PHASE_7_5_*`, `PHASE_8D_*`, `PILOT_PROTOCOL.md`, `REAL_AGENT_BASELINE.md`).
- `docs/archive/logs/` — historical session logs (`findings.md`, `progress.md`).
- `experiments/` — quarantined Phase-0 notes (`experiments/phase-0/`) and research/benchmark harnesses (`experiments/scratch/`).

## Persistent agent context

- `.claude/CLAUDE.md` — operating contract for Claude Code.
- `.claude/MEMORY.md` — durable project decisions and lessons.
- `.agent/constitution/` — engineering rules.
- `.agent/policies/` — operational policies.
- `.agent/workflows/` — procedures.
- `.agent/templates/` — reusable artifacts.

## Architecture decisions

`docs/adr/` contains durable architectural decisions.

## Authority

```text
User requirements
  -> PRD
  -> TRD
  -> ADRs
  -> Constitution
  -> Policies
  -> Implementation
```

When sources conflict, do not silently resolve the conflict.
