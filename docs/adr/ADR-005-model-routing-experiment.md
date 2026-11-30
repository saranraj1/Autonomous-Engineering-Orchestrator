# ADR-005: Model Routing Must Earn Its Place

## Status

Accepted

## Context

A local Ollama 4B model may reduce cloud model usage, but its reliability is unknown for the project's actual workload.

Building routing into the MVP before validation would create another unproven dependency.

## Decision

Keep the `ModelProvider` abstraction but make Ollama optional.

Run an offline benchmark using real task examples.

Only enable a task category for local routing after it clears the defined benchmark bar.

Claude remains the default MVP reasoning path.

## Consequences

Positive:

- MVP remains simple;
- routing is evidence-driven;
- local inference can be added later.

Negative:

- initial cloud usage may be higher;
- benchmark work is required before savings can be realized.
