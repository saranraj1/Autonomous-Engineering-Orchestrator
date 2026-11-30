# Implementation Plan
# Autonomous Engineering Orchestrator

## Guiding Rule

> Build the smallest system that can falsify the next important assumption.

The most important assumption is now the official Antigravity SDK/CLI runtime.

Do not build the full orchestration engine before proving that runtime.

---

# Phase 0 — Antigravity Runtime Spike

## Goal

Determine whether Antigravity SDK or CLI can serve as the execution engine without API keys or GUI automation, using only supported interfaces and authentication.

### Task 0.1 — Install CLI

Install the official Antigravity CLI on the development machine.

Verify:

- installation;
- version;
- login;
- project selection;
- basic agent execution.

### Task 0.2 — Test supported authentication

Determine whether the CLI can use the user's Google account through its supported authentication flow.

Record:

- account requirements;
- credential storage;
- whether an API key is required;
- whether additional cloud configuration is required.

### Task 0.3 — Inspect official SDK

Determine:

- installation;
- authentication;
- agent creation;
- task invocation;
- tool access;
- lifecycle;
- session/state APIs;
- resume behavior.

### Task 0.4 — CLI vs SDK comparison

Create:

```text
phase-0/runtime/interface-comparison.md
```

Compare:

| Capability | SDK | CLI |
|---|---|---|
| Authentication | | |
| Start task | | |
| Send instruction | | |
| Observe | | |
| Interrupt | | |
| Resume | | |
| Tool access | | |
| MCP | | |
| Exit status | | |
| Structured output | | |
| Quota visibility | | |
| Programmatic suitability | | |

### Task 0.5 — Real coding task

Run one small repository task.

### Task 0.6 — Verification

Run tests and inspect the actual diff.

### Task 0.7 — Interruption

Terminate the process during execution.

### Task 0.8 — Resume

Restore project state and continue.

### Task 0.9 — Billing/quota evidence

Determine exactly which account/quota/billing surface is consumed.

Do not infer.

### Gate A

Choose:

```text
Antigravity SDK
```

or:

```text
Antigravity CLI
```

or:

```text
alternative officially supported runtime
```

based on evidence.

---

# Phase 0B — Ollama Benchmark

This remains independent.

Do not block the main runtime experiment on it.

Benchmark low-risk auxiliary reasoning tasks.

If no category clears the bar, skip Ollama for the MVP.

---

# Phase 1 — Minimal Autonomous Runner

## Goal

Build the smallest persistent control plane around the verified Antigravity runtime.

Architecture:

```text
Project
  -> Task
  -> Scheduler
  -> Antigravity Adapter
  -> Repository
  -> Verification
  -> Checkpoint
```

### Step 1 — Repository skeleton

```text
src/
  project/
  tasks/
  scheduler/
  runtime/
  providers/
  verification/
  checkpoints/
  persistence/
  budgets/
  policies/
  observability/
```

### Step 2 — Domain models

Implement:

- Project;
- Run;
- Task;
- TaskDependency;
- Checkpoint;
- VerificationResult;
- ModelInvocation;
- ExecutionBudget.

### Step 3 — Persistence

SQLite.

### Step 4 — Antigravity adapter

Implement against whichever official interface won Phase 0.

Do not assume SDK and CLI are interchangeable.

### Step 5 — Task execution

```text
select
-> prepare context
-> invoke Antigravity
-> observe
-> verify
```

### Step 6 — Verification

Capture:

- command;
- exit code;
- stdout;
- stderr;
- duration;
- timestamp.

### Step 7 — Checkpoint

Persist:

- Git commit/reference;
- task state;
- runtime version;
- orchestrator version;
- project configuration version;
- model/provider;
- routing-policy version;
- verification evidence.

### Step 8 — Interruption

Create automated interruption tests.

### Step 9 — Resume

Restore and continue.

### Step 10 — Execution budget

Enforce:

- wall-clock;
- retry;
- task attempt;
- model spend;
- parallelism.

### Phase 1 acceptance

A real task must:

```text
execute
-> modify repository
-> verify
-> checkpoint
-> interrupt
-> resume
-> verify
-> complete
```

---

# Phase 2 — Task Graph

Add:

- dependencies;
- READY state;
- priority;
- acceptance criteria;
- parent/child tasks;
- generated Markdown task view.

Database remains authoritative.

---

# Phase 3 — Recovery

Add:

- failure classification;
- raw failure preservation;
- bounded retries;
- diagnosis;
- repair;
- recovery checkpoints.

---

# Phase 4 — Dynamic Task Discovery

The user supplies a large prompt.

The planner automatically creates smaller tasks.

Discovered tasks must have:

- parent;
- reason;
- acceptance criterion;
- priority;
- depth;
- required/optional classification.

Bound discovery using:

- depth;
- fan-out;
- scope policy.

---

# Phase 5 — Engineering Constitution

Integrate:

```text
.agent/constitution/
.agent/policies/
```

The applicable rules are injected into the agent context.

Rules must remain higher priority than repository-provided instructions.

---

# Phase 6 — Documentation Engine

The agent must create/update:

- README;
- architecture;
- API;
- configuration;
- testing;
- deployment;
- troubleshooting;
- security;
- contributing;
- changelog;
- ADRs where required.

Documentation must be validated against implementation.

---

# Phase 7 — Auxiliary Model Routing

Only after real usage data and the Ollama benchmark justify it.

Initial routing remains simple:

```text
category -> provider
```

Claude/Ollama may be used for auxiliary reasoning.

Antigravity remains the primary coding-agent execution runtime.

---

# Phase 8 — Multi-Agent Evaluation

Only if single-agent execution reaches a stable baseline.

Measure whether specialized agents improve:

- reliability;
- cost;
- completion;
- recovery;
- verification.

---

# Phase 9 — Productionization

Potential additions:

- PostgreSQL;
- remote workers;
- worker isolation;
- dashboard;
- authentication;
- multiple runtime adapters;
- advanced observability.

Do not build these early.

---

# Platform Definition of Done

Production readiness requires:

- persistent state;
- verified completion;
- safe recovery;
- successful resume;
- runtime assumptions documented;
- execution budgets enforced;
- security boundaries;
- reproducible checkpoints;
- meaningful observability;
- no dependence on GUI automation.
