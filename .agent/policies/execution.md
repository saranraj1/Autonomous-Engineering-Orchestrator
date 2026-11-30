# Execution Policy

## Budgets

Every run should have configurable limits for:

- wall-clock time;
- retries;
- task attempts;
- parallelism;
- API/model spend.

## Retry

Default retry ceiling:

```text
3 attempts
```

This is a starting policy, not a universal law.

Repeated failures require a new diagnosis or escalation.

## Checkpoint

Create a checkpoint after meaningful verified progress and before known interruption boundaries.

## Runtime unavailable

When a runtime reports rate limiting, quota exhaustion, or service unavailability:

1. stop issuing unnecessary calls;
2. persist state;
3. mark the run paused;
4. resume only when the runtime is available and state is valid.
