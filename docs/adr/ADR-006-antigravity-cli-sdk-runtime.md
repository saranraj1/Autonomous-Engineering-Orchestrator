# ADR-006: Antigravity SDK/CLI as the Primary Execution Runtime

## Status

Proposed — pending Phase 0 validation

## Context

The original design considered direct API providers and consumer-product GUI automation.

GUI automation is intentionally excluded.

The current official Antigravity ecosystem provides a CLI and SDK, making a supported programmatic execution boundary a better candidate.

## Decision

Test the official Antigravity SDK first and the official CLI second.

The runtime adapter will use whichever supported interface provides the required:

- authentication;
- task invocation;
- observation;
- interruption;
- state handling;
- resume;
- tool access.

The user's existing Google account/Antigravity entitlement should be preferred where officially supported, avoiding unnecessary API keys.

## Non-decisions

This ADR does not assume:

- Google AI Pro quota equals Gemini API quota;
- SDK and CLI have identical capabilities;
- every CLI feature is programmatically accessible;
- API keys are universally unnecessary.

Those are Phase-0 questions.

## Consequences

Positive:

- closer to the original subscription-based goal;
- avoids consumer GUI automation;
- leverages the official agent harness;
- keeps our system focused on orchestration rather than agent implementation.

Negative:

- dependent on documented runtime capabilities;
- authentication/billing relationships must be verified;
- CLI subprocess control may be less expressive than a native SDK.
