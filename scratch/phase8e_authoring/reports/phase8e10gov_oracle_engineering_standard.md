# Phase 8E.10-GOV — Oracle Engineering Standard for Concurrent & Distributed Tasks

**Document Status**: AUTHORITATIVE BENCHMARK AUTHORING STANDARD  
**Phase**: Phase 8E.10-GOV  
**Protocol**: `Phase-8.2-Hardened` | **Version**: `1.2.0-PREREGISTERED-LOCKED`  
**Scope**: Prospective Standard for Calibration & Evaluation Candidate Tasks (Applies to all batches after Batch 7)  
**Historical Precedent**: Addresses forensic failure patterns identified in Candidates 40 and 41

---

## 1. Motivation & Forensic Precedent

During Phase 8E.9 (Batch 7), two candidate tasks were rejected under Gate 1 (Reference Solvability) and Gate 10 (Eligibility Finalization):
1. **Candidate 40 (`p8e-calibration-40`, Tier 2)**: Concurrent work-stealing task scheduler.
2. **Candidate 41 (`p8e-calibration-41`, Tier 3)**: Raft consensus state machine.

Forensic analysis in Phase 8E.10 proved that neither failure was caused by a broken reference implementation or a qualification harness defect. Instead, both resulted from **test oracle specification defects**:
- In Candidate 40, the oracle asserted that both worker threads would complete non-zero tasks (`assert w1_count > 0`), but provided zero synchronization or task pacing, allowing Worker 0 to greedily steal all tasks while Worker 1 was in backoff.
- In Candidate 41, the oracle inspected follower state machines immediately after a log replication RPC, assuming followers apply state updates before receiving the subsequent commit heartbeat.

To prevent recurrent oracle flakiness and maintain benchmark discriminative validity, this engineering standard establishes strict, prospective requirements for task authors and reviewers.

---

## 2. Standard 1 — Concurrent Schedulers & Multi-Threaded Systems

### 2.1 Separation of Concurrency Invariants
Task specifications and acceptance tests for multi-threaded or concurrent algorithms must formally distinguish three separate behavioral guarantees:
1. **Eventual Completion**: All submitted tasks complete exactly once without data loss, double execution, or unhandled exceptions.
2. **Work-Stealing / Rebalancing Mechanism**: When one worker queue is starved and another is loaded, work-stealing logic is invoked and successfully transfers work.
3. **Load Balancing / Minimum Worker Participation**: If and only if the business specification explicitly mandates fair sharing or minimum worker throughput, tests may assert per-worker counts.

> [!CAUTION]
> **Prohibited Pattern (Interleaving Assumptions)**:  
> Tests must NEVER infer a scheduling guarantee from an arbitrary thread interleaving or assume OS thread preemption schedules. In a multi-core environment, a fast worker can pop and steal all tasks before an idle worker completes its backoff sleep.

### 2.2 Synchronization Mechanisms Required
When a test contract specifically verifies coordinated worker execution or theft under contention:
- **Barriers & Latches**: Authors must use explicit synchronization primitives (`threading.Barrier`, `threading.Event`, or countdown latches) inside task payloads to force simultaneous execution across workers.
- **Deterministic Scheduling Hooks**: Task schedulers may expose mock clock ticks or controllable worker stepping hooks for deterministic interleaving testing.
- **Task Duration & Pacing**: If task execution duration is part of the test, task duration must be explicitly bounded and controlled (e.g., using latches rather than arbitrary microsecond lambdas).
- **Prohibition of Artificial Sleeps as Synchronization**: Arbitrary `time.sleep()` calls must **never** be treated as synchronization guarantees. `time.sleep()` does not prevent race conditions on busy or throttled CI/CD cores.

---

## 3. Standard 2 — Distributed Protocols & State Machine Replication

### 3.1 Formal Definition of Protocol Milestones
For distributed consensus, replication, and transactional protocols (Raft, Paxos, 2PC, Saga), task specifications must define the exact lifecycle event that constitutes operation completion:

```mermaid
sequenceDiagram
    autonumber
    Client->>Leader: Submit Command
    Leader->>Leader: Append to Local Log
    Leader->>Follower: AppendEntries RPC (Entries, prevLogIndex, leaderCommit=0)
    Follower->>Follower: Append to Log (Commit Index Unchanged)
    Follower-->>Leader: AppendEntries Response (Success=True)
    Note over Leader: Quorum Confirmed (Advance leaderCommit)
    Leader->>Leader: Apply to State Machine
    Leader-->>Client: Return Success=True
    Note over Follower: Follower state machine NOT yet updated!
    Leader->>Follower: Heartbeat AppendEntries (leaderCommit=1)
    Follower->>Follower: Advance commitIndex & Apply to State Machine
```

### 3.2 Protocol Lifecycle Hierarchy
1. **Local Log Append**: Entry written to leader's uncommitted log.
2. **Quorum Replication**: Entry successfully stored on a majority of nodes.
3. **Leader Commit Advancement**: Leader updates its local `commit_index`.
4. **Leader State Machine Application**: Leader executes the entry against its state machine.
5. **Client Acknowledgement**: Leader returns success to client.
6. **Follower Commit Propagation**: Followers receive updated `leader_commit` via subsequent heartbeat or AppendEntries RPC.
7. **Follower State Machine Application**: Follower state machine executes the committed entry.

### 3.3 Acceptance Testing Requirements
- **Match Assertion to Phase Contract**: If an API method promises client return upon *quorum replication* or *leader commit*, tests must not inspect follower state machines until the follower has received the commit notification.
- **Bounded Polling for Distributed State**: When testing eventual consistency or multi-phase state machine synchronization, tests must use bounded wait loops with explicit conditions (e.g., `wait_for_condition(lambda: n2.state_machine.get(...) == val, timeout=2.0)`) rather than instantaneous assertions.
- **No Silent Contract Weakening**: If a specification promises linearizable immediate read consistency across followers, the reference implementation must implement read-index/lease-read protocols. Never weaken the test suite without updating the task contract and difficulty record.

---

## 4. Standard 3 — Gate 1 Failure Review & Root-Cause Classification

When a candidate fails Gate 1 (Reference Solvability), automated qualification pipelines must halt the candidate, but **must not automatically classify the semantic root cause**.

### Formal 5-Way Gate 1 Classification Taxonomy:

```mermaid
graph TD
    Gate1Failure[Gate 1 Failure: Reference Solution Fails Test Suite]
    Gate1Failure --> ManualInvestigation[Independent Review Procedure]
    
    ManualInvestigation --> RefDefect[1. Genuine Reference Implementation Defect]
    ManualInvestigation --> OracleDefect[2. Over-Specified / Incorrect Oracle]
    ManualInvestigation --> AmbiguousSpec[3. Ambiguous Task Specification]
    ManualInvestigation --> HarnessDefect[4. Qualification Harness / Environment Defect]
    ManualInvestigation --> Unresolved[5. Unresolved Cause]
```

1. **Genuine Reference Implementation Defect**:
   - The reference solution violates an explicit, unambiguous requirement in `task_spec.json`.
   - Action: Candidate rejected. If redesigned, candidate receives new ID.
2. **Over-Specified or Incorrect Oracle**:
   - The reference solution is a correct implementation of the specification, but the test oracle imposes an unjustified interleaving, timing, or private implementation assumption.
   - Action: Candidate rejected historically. The flaw is documented in the rejection ledger. Standard updated.
3. **Ambiguous Task Specification**:
   - The specification admits multiple conflicting interpretations, and the test oracle and reference implementation made incompatible valid choices.
   - Action: Candidate rejected. Specification rewritten.
4. **Qualification Harness / Environment Defect**:
   - The failure was caused by runner bugs, missing environment dependencies, OS file path syntax, or platform limits (e.g., Windows CRLF or thread count).
   - Action: Harness patched and regression tested; candidate retained.
5. **Unresolved Cause**:
   - The failure cannot be deterministically reproduced or attributed.
   - Action: Candidate marked `REJECTED_UNRESOLVED`.

> [!IMPORTANT]
> **Historical Preservation Rule**:  
> Historical classifications for Candidates 40 and 41 remain **permanently REJECTED**. They will not be retroactively repaired, rerun, or reclassified into eligible status. These standards apply strictly to future batches.

---

## 5. Candidate Authoring & Review Checklist

Before any future candidate task is submitted to the authorization gate, authors and reviewers must verify:

- [ ] **1. Concurrency Invariants**: Does the test avoid assuming thread scheduling orders?
- [ ] **2. Synchronization Primitives**: Are multi-worker races coordinated with barriers, latches, or virtual clocks rather than `time.sleep()`?
- [ ] **3. Protocol State Milestones**: Is the tested state machine milestone explicitly guaranteed by the method call?
- [ ] **4. Bounded Asynchrony**: Do asynchronous or multi-step operations use bounded condition waiters?
- [ ] **5. Interface Decoupling**: Does the test rely only on public methods defined in `task_spec.json`?
- [ ] **6. Multi-File Coupling**: Does solving the defect require reasoning across at least 3 files (Tier 1), 4 files (Tier 2), or 5 files (Tier 3)?
- [ ] **7. Deterministic Reproducibility**: Does the test pass 10 consecutive runs across varied CPU core loads?

---
*End of Phase 8E.10-GOV Oracle Engineering Standard*
