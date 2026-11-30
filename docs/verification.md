# Verification

## Core principle

> **Agent claims are not evidence. Tool results are evidence.**

An agent saying "done" is not a completion signal by itself.

## Verification layers

Depending on the task:

1. Static checks.
2. Unit tests.
3. Integration tests.
4. Build.
5. Lint/type checks.
6. Security checks.
7. Acceptance tests.
8. Documentation validation.

## Baseline

For bug fixes and sensitive changes:

```text
baseline verification
  ->
implementation
  ->
post-change verification
```

This helps detect regressions and suspicious test manipulation.

## Test-gaming defenses

Where appropriate:

- inspect changes to existing tests;
- detect broad test deletions;
- compare coverage;
- require regression tests;
- preserve baseline outcomes;
- use independent acceptance checks.

## Diff-size guard

Compare expected task scope with actual changes.

Large unexpected changes should trigger review.

The guard is a signal, not proof of failure.

## Verification evidence

Store:

```text
command
exit_code
stdout
stderr
duration
environment
timestamp
```

Sensitive output must be redacted.

## Failure handling

If verification fails:

```text
VERIFYING
  -> FAILED
  -> diagnose
  -> recover
  -> retest
```

Retries must be bounded.

Repeated identical failures should escalate rather than loop forever.

## Completion

A task is completed only when required verification passes and required artifacts exist.

Final project completion requires final verification across all mandatory gates.
