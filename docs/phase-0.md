# Phase 0 — Feasibility Specification

## Objective

Prove the execution runtime before building the full orchestrator.

The primary hypothesis is:

> The officially supported Antigravity SDK or CLI can serve as the execution engine for our autonomous engineering control plane without requiring us to automate the consumer GUI.

A secondary hypothesis is:

> The local Ollama 4B model can reliably handle a narrow subset of auxiliary reasoning tasks.

---

# Track A — Antigravity SDK/CLI Runtime

## A1. Official interface verification

Determine:

- official SDK documentation;
- official CLI documentation;
- supported authentication;
- supported account types;
- supported operating systems;
- supported programmatic invocation;
- supported lifecycle controls;
- supported project/session behavior;
- supported tool access;
- supported MCP behavior.

Do not infer SDK behavior from CLI behavior.

## A2. Authentication

Test the normal supported authentication path.

The project preference is:

> Use the user's existing Google account/session where the official CLI/SDK permits it, rather than introducing a Gemini API key unnecessarily.

Do not attempt to extract or reuse private browser credentials.

Do not automate the consumer UI.

Record exactly what credentials/authentication the supported interface requires.

## A3. Billing and quota

Determine which resource/billing surface is consumed by:

- Antigravity CLI;
- Antigravity SDK;
- the user's Google AI Pro entitlement;
- any separate Google Cloud/API integration.

Do not assume that generic Gemini API free-tier limits apply to Antigravity runtime calls.

Do not assume that a Google AI Pro subscription automatically grants every programmatic API entitlement.

Record evidence.

## A4. Minimal real task

Use a tiny repository.

Example:

```text
Create a small FastAPI project with:
- /health endpoint
- pytest test
- README
- dependency file
```

Run it through the official Antigravity interface.

Measure:

- startup time;
- task duration;
- files changed;
- test result;
- agent output;
- runtime errors.

## A5. Programmatic control

Determine whether our own process can:

- launch an agent task;
- provide instructions;
- observe execution;
- receive completion/failure;
- interrupt;
- resume;
- obtain sufficient state;
- obtain usable exit/result information.

If CLI subprocess control is the only supported mechanism, document its limitations.

## A6. Checkpoint/resume

Test:

```text
start
  -> execute
  -> create repository checkpoint
  -> interrupt
  -> restart orchestrator
  -> restore state
  -> resume
  -> verify
```

Do not assume that Antigravity's own conversation/session resume is identical to our application checkpoint.

Our control plane must own its own persistent task state.

## A7. Runtime selection gate

Preferred:

```text
SDK sufficient
    -> use SDK

SDK insufficient
    -> CLI sufficient
        -> use CLI

Both insufficient
    -> evaluate another officially supported runtime
```

Never use consumer GUI automation as the fallback.

---

# Track B — Ollama benchmark

Run independently of the orchestrator.

Use 10–15 real examples/category:

- classification;
- extraction;
- summarization;
- log compression;
- task tagging;
- structured JSON output.

Measure:

- correctness;
- agreement with Claude/reference;
- JSON validity;
- schema compliance;
- latency;
- local resource use;
- failure rate.

A category becomes eligible for local routing only if it clears the defined benchmark bar.

If every category fails, remain Claude/Ollama-free in the MVP. This does not block the Antigravity-based core.

---

# Phase-0 Deliverables

```text
phase-0/
  README.md
  runtime/
    interface-comparison.md
    authentication.md
    capabilities.md
    experiment-results.md
  routing/
    dataset.md
    benchmark-results.md
  economics/
    billing-surface.md
    usage-measurements.md
  decisions/
    runtime-decision.md
```

## Final Phase-0 decision

The runtime decision must answer:

1. SDK or CLI?
2. What authentication is officially supported?
3. Can it be driven by our orchestrator without GUI automation?
4. Can it execute a real coding task?
5. Can we observe completion/failure?
6. Can our own checkpoint/resume system work around it?
7. What quota/billing surface is actually consumed?
8. What limitations remain?

Only after these questions are answered should Phase 1 begin.
