# Task Graph

## Purpose

The task graph converts project intent into executable, verifiable work.

## User interaction

The user supplies a project specification.

The system generates the task graph.

The user should not be required to manually maintain `TASKS.md`.

## Task lifecycle

```text
PENDING
  |
  v
READY
  |
  v
RUNNING
  |
  v
VERIFYING
  |
  +--> COMPLETED
  |
  +--> FAILED -> RECOVERING -> RUNNING
  |
  +--> PAUSED
```

## Task fields

Minimum conceptual model:

```text
id
title
description
parent_id
dependency_ids
status
priority
acceptance_criteria
estimated_complexity
required_frameworks
retry_count
discovery_depth
evidence
```

## Ready-task selection

A task is READY when:

- all required dependencies are completed;
- it is not blocked;
- its project is active;
- its policy requirements are satisfied.

## Dynamic discovery

A running task may discover additional work.

A discovered task must contain:

- parent task;
- reason;
- linked requirement or acceptance criterion;
- priority;
- complexity estimate;
- whether it is required or optional.

## Scope protection

Use:

- fan-out limit;
- discovery-depth limit;
- required justification;
- optional-work classification;
- escalation for scope changes.

## `TASKS.md`

A generated Markdown view may be useful for humans:

```text
- [x] TASK-001 ...
- [ ] TASK-002 ...
```

But it is a projection.

The database remains authoritative.

## Task granularity

Tasks should be:

- independently verifiable;
- small enough to checkpoint;
- large enough to create meaningful progress;
- explicit about completion criteria.

Avoid both extremes:

```text
"Build the entire application"
```

and:

```text
"Rename variable x"
```

unless the latter is genuinely the appropriate atomic task.

## Dependency graph

Example:

```text
Schema
  |
  +--> User model
          |
          +--> Authentication
                  |
                  +--> Integration tests
```

The scheduler should never execute a task before required dependencies are complete.
