# Security Policy

## Security philosophy

The orchestrator can eventually cause code changes, execute commands, access repositories, and interact with external systems. Therefore security is a core architectural boundary, not an afterthought.

## Permission classes

### ALLOW

Examples:

- repository reads/writes;
- project-local tests;
- local builds;
- safe Git inspection;
- approved formatting and linting.

### ASK

Examples:

- production deployment;
- destructive database operations;
- cloud resource modification;
- external side effects;
- credential-sensitive operations.

### DENY

Examples:

- credential extraction;
- unrelated filesystem access;
- secret exfiltration;
- destructive production operations without explicit authorization;
- attempts to bypass provider access controls.

## Secrets

Never:

- commit secrets;
- place secrets in task descriptions;
- persist raw credentials in checkpoints;
- send secrets to a model unless explicitly required and permitted;
- log authentication headers or API keys.

## Runtime isolation

The eventual worker should run in an isolated workspace with least-privilege access.

Potential boundaries:

```text
Orchestrator
  -> isolated worker
      -> agent runtime
          -> repository workspace
```

## Model-generated content

Treat model output as untrusted input until validated.

This applies to:

- shell commands;
- file paths;
- JSON;
- configuration;
- SQL;
- deployment instructions;
- tool arguments.

## Incident handling

Security incidents should stop autonomous execution, preserve relevant evidence without exposing secrets, and require human review before resumption.

## Reporting a Vulnerability

If you discover a security vulnerability in Autonomous Engineering Orchestrator, please **do not** open a public GitHub issue with exploit details. Instead, report it privately via GitHub Security Advisories on the repository (`Security` -> `Report a vulnerability`) or contact the maintainers directly. Please include:

- A clear description of the vulnerability and affected component(s);
- Steps to reproduce or a minimal proof of concept;
- Potential impact and any suggested remediation.
