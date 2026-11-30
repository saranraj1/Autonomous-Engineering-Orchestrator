# Persistence and Checkpointing

## Principle

The model context is temporary.

The project must remain understandable after:

- context reset;
- process termination;
- machine restart;
- runtime interruption;
- provider outage;
- long pauses.

## Persistent entities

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

## Checkpoint contents

A checkpoint should include:

- Git commit/reference;
- task state;
- active task;
- relevant agent output;
- verification evidence;
- changed files;
- failure state;
- runtime version;
- orchestrator version;
- project configuration version;
- model/provider;
- routing-policy version.

## Sensitive data

Never persist:

- raw API keys;
- passwords;
- credentials;
- secret environment values.

## Resume protocol

```text
PAUSED
  |
  v
Load checkpoint
  |
  v
Verify repository state
  |
  v
Verify runtime compatibility
  |
  v
Verify project configuration
  |
  v
Verify task validity
  |
  v
Resume
```

## Conflict handling

If repository state differs from the checkpoint:

```text
do not blindly resume
```

Instead:

1. detect conflict;
2. preserve evidence;
3. classify the conflict;
4. require recovery or human review.

## Storage

MVP:

```text
SQLite
```

Production:

```text
PostgreSQL
```

The persistence interface should allow migration without changing orchestration logic.
