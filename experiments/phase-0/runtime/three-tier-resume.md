# Three-Tier Resume & Recovery Architecture

## 1. Overview

In accordance with Section 4 of the revised Phase-0 plan, recovery and resume are split into three independent tiers. The orchestrator control plane must never rely solely on runtime-native memory.

```text
                     [Interruption / Restart Event]
                                   │
       ┌───────────────────────────┼───────────────────────────┐
       ▼                           ▼                           ▼
[Tier A: Runtime Session]  [Tier B: Orchestrator State]  [Tier C: Git Repository]
- Native Conversation UUID - Persistent SQLite DB      - Git Commit SHA
- Localharness session log - Task Graph & Status       - Staged/Unstaged diff
- Context Continuation     - Verification Evidence     - Clean Working Tree
```

---

### Tier A: Antigravity-Native Session Resume
- **Mechanism**: Passes `conversation_id` and `session_continuation_mode=SessionContinuationMode.RESUME` to `AgentConfig`.
- **Scope**: Re-attaches to the ongoing dialogue and agent memory within `localharness.exe`.
- **Limitation**: Fragile if local process cache is deleted, corrupted, or machine restarts.

### Tier B: Orchestrator Checkpoint & Task Reconstruction
- **Mechanism**: Authoritative SQLite database storing `Project`, `Run`, `Task`, `TaskDependency`, and `Checkpoint`.
- **Scope**: Reconstructs exact task context (objective, acceptance criteria, rules, previous failure evidence) and dispatches a fresh turn.
- **Guarantee**: Survives complete process crashes, machine reboots, and runtime version updates.

### Tier C: Git Repository Recovery
- **Mechanism**: Git worktrees / commit checkpoints.
- **Scope**: Verifies repository state matches checkpoint `git_commit`. If dirty or uncommitted changes exist from a partial failure, reconciles or rolls back before re-executing.
- **Guarantee**: Deterministic codebase consistency.
