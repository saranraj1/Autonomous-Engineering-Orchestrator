# Project Plan

## Product

Autonomous Engineering Orchestrator

## Problem

AI coding agents can produce useful software but are limited by context boundaries, runtime interruptions, unreliable completion claims, inconsistent engineering practices, and weak persistence.

The proposed system provides the control plane around an agent runtime.

## Core outcome

A developer can provide a high-level project specification and the system can autonomously make verified progress through planning, task execution, recovery, documentation, checkpointing, and resumption.

## North-star loop

```text
intent
 -> plan
 -> task
 -> execute
 -> verify
 -> checkpoint
 -> recover if needed
 -> next task
 -> complete
```

## MVP

The MVP proves:

- project/task persistence;
- one task at a time;
- Claude reasoning path;
- official runtime adapter;
- repository modification;
- verification;
- checkpoint;
- interruption;
- resume;
- execution budget.

## Deferred

- Ollama routing;
- dynamic routing;
- dynamic task discovery;
- multi-agent;
- dashboard;
- distributed workers;
- advanced documentation usability tests.

## Success metrics

### Reliability

- task completion rate;
- verification pass rate;
- recovery success rate;
- resume success rate.

### Efficiency

- average task duration;
- model invocations per task;
- retries per task;
- cost per successful task.

### Safety

- unauthorized action rate;
- secret exposure rate;
- policy violations;
- destructive-action prevention.

### Planning

- task dependency correctness;
- scope-expansion rate;
- percentage of discovered tasks accepted.

## Product principle

The system should reduce low-value human intervention while keeping high-value architectural, security, and destructive decisions under explicit control.
