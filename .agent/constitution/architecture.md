# Architecture Rules

1. Keep core orchestration provider-agnostic.
2. Keep model providers behind a small interface.
3. Keep coding-agent runtimes behind a runtime adapter.
4. Do not place provider-specific quota logic in the core.
5. Prefer modular monolith architecture during MVP.
6. Avoid new services unless a concrete requirement justifies them.
7. Preserve explicit state transitions.
8. Avoid hidden state inside prompts.
9. Persistent state must be external to model context.
10. Architectural changes require documentation and, when material, an ADR.
11. Do not treat model output as authoritative system state.
