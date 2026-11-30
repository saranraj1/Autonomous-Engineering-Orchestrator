# ADR-001: Modular Monolith for MVP

## Status

Accepted

## Context

The platform has many conceptual components, but distributing them into services too early would increase operational complexity.

## Decision

Build the MVP as a modular monolith.

Use clear internal modules for:

- project;
- tasks;
- scheduling;
- providers;
- runtime;
- verification;
- persistence;
- checkpoints;
- budgets.

## Consequences

Positive:

- easier debugging;
- faster iteration;
- fewer deployment dependencies;
- simpler local development.

Negative:

- less independent scaling;
- eventual service boundaries may need extraction.

Service decomposition is deferred until real requirements justify it.
