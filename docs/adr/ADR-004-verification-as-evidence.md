# ADR-004: Verification as Evidence

## Status

Accepted

## Context

AI agents can claim that a task is complete even when implementation is incomplete or incorrect.

## Decision

Completion requires external evidence from deterministic or independent verification.

Examples:

- tests;
- builds;
- lint;
- static analysis;
- acceptance checks;
- documentation validation.

Agent statements are observations, not proof.

## Consequences

Positive:

- higher reliability;
- explicit failure handling;
- measurable completion.

Negative:

- additional execution cost;
- some properties remain difficult to verify automatically.
