# ADR-003: Execution Budget Instead of Undocumented Live Quota Tracking

## Status

Accepted

## Context

Provider quota introspection may not be available through supported APIs.

Building around undocumented quota information would create brittle dependencies.

## Decision

Use an internal Execution Budget.

Track:

- maximum runtime;
- retries;
- task attempts;
- parallelism;
- model/API spend.

Treat provider-reported exhaustion as a runtime availability event.

## Consequences

Positive:

- provider-agnostic;
- deterministic;
- no undocumented API dependency.

Negative:

- cannot accurately predict external provider quota unless officially exposed;
- requires conservative budgeting.
