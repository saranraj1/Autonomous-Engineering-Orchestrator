# Development Guide

## Current phase

The project is in Phase 0. The first engineering objective is not to build the entire platform. It is to falsify or validate the two highest-risk assumptions:

1. The intended official coding-agent runtime can execute a real task headlessly and support checkpoint/resume behavior.
2. The local Ollama model can reliably handle a useful subset of low-risk reasoning tasks.

## MVP philosophy

Build the smallest system that proves:

```text
task selected
  -> model invoked
  -> agent executes
  -> repository changes
  -> verification runs
  -> checkpoint persists
  -> process interruption
  -> state restored
  -> task resumes
```

## Engineering style

Prefer:

- explicit state machines;
- typed schemas;
- deterministic control logic;
- structured logs;
- small modules;
- reproducible experiments;
- evidence-backed decisions.

Avoid:

- implicit state hidden in prompts;
- long-lived in-memory assumptions;
- provider-specific logic inside core orchestration;
- premature distributed services.

## Local development

The exact commands should be added when the implementation stack is finalized. Do not document commands that have not been verified.

## Testing expectation

Every meaningful behavior should have at least one deterministic verification path.

For orchestration code, test:

- state transitions;
- retries;
- checkpoint creation;
- checkpoint restoration;
- budget enforcement;
- runtime failure handling;
- malformed provider output;
- task dependency selection.

## Phase 0 evidence

Keep experiment artifacts outside the production state machine. Phase 0 should produce:

- runtime capability notes;
- billing-surface notes;
- task execution measurements;
- checkpoint/resume results;
- Ollama benchmark dataset;
- routing benchmark results;
- cost measurements;
- decision log.
