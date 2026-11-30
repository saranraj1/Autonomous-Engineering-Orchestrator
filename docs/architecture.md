# System Architecture

## 1. Overview

The Autonomous Engineering Orchestrator is a control plane around an officially supported coding-agent runtime.

The current runtime hypothesis is **Antigravity CLI / Antigravity SDK**, using supported account-based authentication where available. The project must verify the exact capabilities, authentication model, billing surface, and lifecycle controls during Phase 0.

```text
USER
  |
  v
PROJECT ANALYZER
  |
  v
PLANNER
  |
  v
TASK GRAPH
  |
  v
SCHEDULER
  |
  v
ANTIGRAVITY ADAPTER
  | \
  |  \
  v   v
CLI  SDK
  \   /
   \ /
    v
ANTIGRAVITY AGENT HARNESS
    |
    v
REPOSITORY
    |
    v
VERIFICATION
  |       \
 PASS     FAIL
  |         |
  v         v
CHECKPOINT RECOVERY
  |         |
  +----+----+
       |
       v
  NEXT TASK
```

## 2. Control plane vs execution plane

### Control plane

Owns:

- project state;
- requirements;
- task graph;
- scheduling;
- policies;
- execution budgets;
- persistence;
- checkpoints;
- recovery;
- verification orchestration;
- observability.

### Execution plane

Owns:

- Antigravity agent lifecycle;
- model reasoning;
- terminal/file tooling;
- repository interaction;
- MCP/tool execution;
- agent-specific behavior.

The control plane should orchestrate the runtime rather than reimplement the agent harness.

## 3. Runtime adapter

The core system uses an `AgentRuntime` abstraction.

Conceptual responsibilities:

```text
start_task()
send_instruction()
observe()
get_state()
interrupt()
resume()
terminate()
```

Phase 0 must determine which operations are actually supported by the official Antigravity SDK and CLI.

### Runtime preference

1. **Antigravity SDK** if its supported programmatic lifecycle is sufficient.
2. **Antigravity CLI** if it provides the required supported control surface.
3. A second officially supported runtime adapter if neither is sufficient.

The project must not fall back to consumer GUI automation.

## 4. Antigravity CLI/SDK boundary

The orchestrator should treat Antigravity as the execution engine.

It should NOT:

- simulate mouse/keyboard interaction;
- scrape the consumer UI;
- reverse-engineer undocumented endpoints;
- attempt to bypass quota or account controls.

The preferred integration is:

```text
Orchestrator
    |
    v
Official Antigravity SDK
    |
    +---- fallback/alternative ----> Official Antigravity CLI
```

If the SDK and CLI expose different capabilities, the adapter must record those capabilities explicitly rather than pretending they are equivalent.

## 5. Model provider abstraction

The MVP does not require a separate Claude/OpenRouter model layer if Antigravity itself supplies the required agent/model execution.

The abstraction remains available for future auxiliary reasoning:

```text
ModelProvider
  + generate()
  + stream()
  + health_check()
```

Potential future providers:

- Claude API;
- Ollama;
- other officially supported providers.

The model provider is deliberately separate from the coding-agent runtime.

## 6. Model routing

Ollama is **not** in the MVP critical path.

The future architecture may become:

```text
Orchestrator
      |
      +--> local reasoning for benchmark-cleared low-risk tasks
      |
      +--> Antigravity for engineering execution
```

This is an optimization, not a prerequisite for the core autonomous loop.

## 7. Modular monolith

The MVP should remain one deployable application with internal modules:

```text
orchestrator/
  project/
  tasks/
  scheduler/
  providers/
  runtime/
  verification/
  persistence/
  checkpoints/
  budgets/
  policies/
  observability/
```

Do not introduce distributed services until real requirements justify them.

## 8. Source of truth

The repository plus persistent orchestration state are authoritative.

Model context is temporary.

`TASKS.md`, `PROGRESS.md`, and other Markdown views may be generated projections, not the primary database.

## 9. State flow

```text
PENDING
  -> READY
  -> RUNNING
  -> VERIFYING
  -> COMPLETED
```

Failure:

```text
RUNNING
  -> FAILED
  -> RECOVERING
  -> RUNNING
```

Interruption:

```text
RUNNING
  -> PAUSED
  -> CHECKPOINTED
  -> RESUMING
  -> RUNNING
```

## 10. Architecture constraints

Core orchestration must not depend on:

- GUI coordinates;
- UI scraping;
- undocumented provider APIs;
- undocumented quota calculations;
- model-specific prompt hacks.

Provider/runtime adapters may contain provider-specific logic, but that logic must remain isolated.
