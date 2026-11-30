# Technical Requirements Document (TRD)
# Autonomous Engineering Orchestrator

## 1. Technical Objective

Build a persistent modular control plane around the officially supported Antigravity SDK or CLI.

The control plane owns planning, task state, scheduling, budgets, verification, persistence and recovery.

Antigravity owns the coding-agent execution harness.

## 2. Proposed Stack

### Core

- Python
- FastAPI
- Pydantic
- asyncio

### Persistence

- SQLite MVP
- PostgreSQL later

### Runtime

Primary candidate:

- Antigravity SDK

Alternative:

- Antigravity CLI

Fallback:

- another officially supported coding-agent runtime

### Auxiliary model provider

- Claude API or Ollama may be added later for auxiliary reasoning.
- Neither is required for MVP if Antigravity supplies the required reasoning/execution capability.

## 3. Runtime Adapter

Conceptual interface:

```text
AgentRuntime
  + start_task()
  + send_instruction()
  + observe()
  + get_state()
  + interrupt()
  + resume()
  + terminate()
```

The implementation must reflect the actual supported SDK/CLI capabilities discovered in Phase 0.

If a capability does not exist, the adapter must represent that limitation explicitly.

## 4. CLI Adapter

If CLI is selected:

```text
Orchestrator
  |
  v
Official CLI subprocess/interface
  |
  v
Antigravity agent
```

Do not:

- scrape UI;
- emulate mouse/keyboard;
- inspect private browser state;
- reverse-engineer undocumented APIs.

## 5. SDK Adapter

If SDK is selected:

```text
Orchestrator
  |
  v
Official Antigravity SDK
  |
  v
Agent harness
```

Use supported authentication and lifecycle APIs only.

## 6. Core Modules

```text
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

## 7. Persistence Entities

```text
Project
Run
Task
TaskDependency
AgentSession
Checkpoint
Verification
Failure
Artifact
Decision
RuntimeState
ExecutionBudget
ModelInvocation
```

## 8. Checkpoint Metadata

Every checkpoint should contain:

```text
git_commit
runtime_version
orchestrator_version
project_config_version
model_provider
routing_policy_version
task_state
verification_evidence
resume_notes
```

## 9. Verification

Capture:

```text
command
exit_code
stdout
stderr
duration
timestamp
environment
```

Sensitive values must be redacted.

## 10. Budget

Internal controls:

```text
max_wall_clock
max_retries
max_task_attempts
max_parallel_tasks
max_model_spend
```

Provider quota is not fabricated.

Runtime-reported quota exhaustion becomes a pause/availability event.

## 11. Security

Use:

- least privilege;
- isolated workspace where practical;
- permission classes;
- secret redaction;
- policy validation;
- human gates for high-risk actions.

## 12. Non-Functional Requirements

### Reliability

State must survive process termination.

### Reproducibility

Checkpoint metadata must allow state reconstruction.

### Observability

All important state transitions and runtime invocations must be traceable.

### Maintainability

Provider-specific logic must remain inside adapters.

## 13. Phase-0 Technical Gate

Before implementation:

- official SDK/CLI verified;
- supported authentication verified;
- billing/quota surface identified;
- real coding task completed;
- verification succeeded;
- interruption/resume demonstrated;
- interface limitations documented.
