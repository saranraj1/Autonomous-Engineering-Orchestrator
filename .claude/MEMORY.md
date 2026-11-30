# Project Memory

## Durable decisions

- MVP is a modular monolith.
- Antigravity SDK/CLI is the primary runtime hypothesis.
- Prefer official Antigravity SDK if it provides sufficient programmatic lifecycle control.
- Use official Antigravity CLI if SDK capability is insufficient but CLI is suitable.
- Consumer Antigravity GUI automation is permanently excluded.
- Do not reverse-engineer undocumented endpoints.
- Do not bypass provider access controls.
- Prefer account-based Antigravity authentication when officially supported and when it avoids unnecessary API keys.
- Authentication, billing and quota relationships must be verified rather than assumed.
- The execution control plane is ours; the coding-agent harness belongs to Antigravity.
- Verification is evidence; model claims are not proof.
- Raw evidence must survive summaries.
- Execution Budget controls our own resource usage.
- External provider quota is not guessed.
- Ollama 4B is experimental and not an MVP dependency.
- Dynamic routing must earn its place through real benchmark data.
- Task graphs are generated automatically from large project specifications.
- Persistent task state is authoritative; Markdown task views are projections.
- Dynamic discovery is bounded by scope/depth/fan-out controls.
- Multi-agent architecture is deferred.
- Dashboard/distributed infrastructure is deferred.
- Checkpoints record runtime, orchestrator, project-config, model/provider, and routing-policy versions.

## Lessons

### Runtime

Do not confuse "official CLI exists" with "our orchestrator can safely control every lifecycle operation we want." Test each required capability.

### Authentication

Do not assume a consumer subscription grants arbitrary API access. Also do not assume a programmatic CLI/SDK necessarily requires a separate Gemini API key. Verify the official authentication path.

### Persistence

Antigravity session/conversation resume is not automatically equivalent to our application checkpoint/resume. The control plane must own its own state.

### Routing

Do not build a router merely because a local model is available.

### Scope

A discovered issue is not automatically required project scope.

### Recovery

Repeated identical failures are evidence that the current strategy is wrong.

## Memory maintenance

Only store durable decisions, constraints, and validated lessons.

Do not turn this into a transcript.
