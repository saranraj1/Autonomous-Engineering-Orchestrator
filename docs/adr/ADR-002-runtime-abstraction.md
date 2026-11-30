# ADR-002: Runtime Abstraction

## Status

Accepted

## Context

The orchestrator must remain independent from the internal implementation of a coding-agent product.

The current candidate is the officially supported Antigravity SDK or CLI.

## Decision

Introduce an `AgentRuntime` abstraction.

Preferred runtime selection:

1. Antigravity SDK if sufficient;
2. Antigravity CLI if sufficient;
3. another officially supported runtime if needed.

Do not use GUI automation against consumer Antigravity.

## Consequences

Positive:

- provider/runtime independence;
- clean control-plane boundary;
- ability to test SDK vs CLI;
- avoids UI automation fragility and policy risk.

Negative:

- abstraction overhead;
- SDK and CLI capabilities may differ;
- some runtime capabilities may not map cleanly to a generic interface.
