# Product Requirements Document (PRD)
# Autonomous Engineering Orchestrator

## 1. Product Summary

The Autonomous Engineering Orchestrator is a persistent control plane that turns a high-level software project request into verified engineering progress.

The user provides a large project specification. The system analyzes it and the repository, creates a plan and dynamic task graph, invokes an officially supported Antigravity execution runtime, verifies changes, records evidence, recovers from failures, checkpoints state, resumes after interruptions, and maintains project documentation.

## 2. Core Product Loop

```text
Large project prompt
      |
      v
Requirements analysis
      |
      v
Architecture/implementation plan
      |
      v
Dynamic task graph
      |
      v
Scheduler
      |
      v
Antigravity SDK/CLI
      |
      v
Repository changes
      |
      v
Verification
      |
      +---- PASS ---> checkpoint ---> next task
      |
      +---- FAIL ---> recovery ---> verification
```

## 3. Primary Product Principle

> Models provide intelligence. Infrastructure provides discipline.

## 4. Runtime Principle

The product should use an officially supported Antigravity programmatic interface where feasible.

Preferred order:

1. Antigravity SDK;
2. Antigravity CLI;
3. another officially supported runtime if required.

The product must not use GUI automation against the consumer Antigravity application.

## 5. Authentication Principle

The product should avoid requiring a Gemini API key when the official Antigravity CLI/SDK supports account-based authentication for the user's entitlement.

The exact authentication and billing relationship must be verified during Phase 0.

## 6. Functional Requirements

### FR-01 Large prompt intake

Accept a high-level project specification.

### FR-02 Automatic decomposition

Turn the specification into smaller tasks without requiring the user to manually maintain a task graph.

### FR-03 Repository understanding

Inspect relevant repository code, tests, configuration and documentation.

### FR-04 Persistent task graph

Store tasks, dependencies, acceptance criteria and state.

### FR-05 Antigravity execution

Invoke the selected official Antigravity runtime.

### FR-06 Verification

Require evidence before task completion.

### FR-07 Recovery

Diagnose failures and perform bounded repair attempts.

### FR-08 Checkpoint

Persist recoverable state.

### FR-09 Resume

Continue after interruption.

### FR-10 Documentation

Create/update applicable engineering documentation.

### FR-11 Budget

Control internal execution time, retries, attempts, parallelism and model spend.

### FR-12 Human escalation

Stop for ambiguity, security concerns, destructive actions or unresolved failures.

## 7. MVP

MVP:

```text
One project
One repository
One task at a time
Antigravity SDK or CLI
Verification
SQLite
Checkpoint
Resume
Execution Budget
Structured logs
```

## 8. Deferred

- Ollama routing;
- dynamic model router;
- multi-agent system;
- dashboard;
- distributed workers;
- advanced documentation testing.

## 9. Success Criterion

The MVP succeeds when a real coding task can:

```text
be selected
-> execute through official Antigravity interface
-> modify repository
-> pass verification
-> checkpoint
-> survive interruption
-> resume
-> pass verification again
-> complete with evidence
```
