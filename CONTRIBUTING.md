# Contributing

## Core rule

Contributions should make the autonomous engineering loop more reliable, observable, recoverable, or economical.

Avoid adding abstraction simply because it looks architecturally elegant.

## Before changing the system

Ask:

- What problem does this solve?
- Can deterministic logic solve it instead?
- Does it belong in the MVP?
- Does it introduce a new dependency?
- How will we verify it?
- How will state survive interruption?
- Does it change security boundaries?
- Does it change model/provider behavior?

## Development workflow

1. Create a focused branch.
2. Read the relevant `.agent/constitution/*` rules.
3. Create or update the relevant task.
4. Implement the smallest change.
5. Run the relevant verification.
6. Review the diff for unrelated changes.
7. Update documentation when behavior changes.
8. Create an ADR for meaningful architectural decisions.
9. Commit a coherent checkpoint.

## Pull requests

A PR should explain:

- Problem.
- Approach.
- Alternatives considered.
- Tests run.
- Known limitations.
- Documentation changes.
- Security implications.
- Cost/runtime implications where applicable.

## Local Setup & Verification

```bash
pip install -e ".[ui]"
pytest tests/test_security_hardening.py tests/test_cli.py
```

If modifying `frontend/`, rebuild static assets before committing:

```bash
npm install --prefix frontend
npm run build --prefix frontend
```

## Avoid

- undocumented provider assumptions;
- hard-coded secrets;
- consumer-product automation intended to bypass supported access;
- fake quota calculations;
- unbounded retries;
- unbounded task discovery;
- model output treated as authoritative evidence.
