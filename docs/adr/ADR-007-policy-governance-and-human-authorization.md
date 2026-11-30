# ADR-007: Evidence-Grounded Policy Governance, Proposal Identity & Human Authorization

## Status

Accepted

## Context

Phase 7 introduced dynamic model routing and auxiliary reasoning benchmarks. Allowing autonomous agents to unilaterally alter production routing rules introduces catastrophic risks:
1. Low-tier local models could be promoted into high-risk coding or planning categories.
2. Compromised or hallucinated benchmarks could silently degrade orchestration quality.
3. Policy tampering could cause runtime instability or silent rollbacks to outdated versions.

A strict governance boundary is required to separate analytical evidence evaluation from human authorization and atomic runtime activation.

## Decision

1. **Separation of Authorities**:
   - `PolicyGovernanceEngine`: The sole analytical authority evaluating offline benchmark scorecards and telemetry against strict empirical thresholds to generate immutable, cryptographically hashed `PolicyProposal`s.
   - `ReviewerIdentityProvider`: The sole authority resolving human operator identity.
   - `PolicyGovernanceService`: The sole coordinator managing proposal lifecycle, human approvals, atomic disk persistence, and rollback operations.
   - `RoutingPolicyRegistry`: The sole in-memory policy registry providing lookups to `ModelRouter`.

2. **Immutable Proposal Identity**:
   Every policy proposal receives a SHA-256 canonical hash over normalized rule tuples and evidence references (`compute_canonical_proposal_hash`). Approvals and activations must assert this exact expected hash to prevent time-of-check to time-of-use (TOCTOU) tampering.

3. **Mandatory Human Authorization**:
   No policy proposal can be activated without an explicit human operator approval event containing a non-empty rationale and operator identity.

4. **Fail-Closed Policy Loading & Single-Pointer Rollback**:
   Active policy pointers are maintained in `.agent/policies/active_policy.json` with SHA-256 integrity verification. Missing or corrupted active policy files fail closed rather than silently falling back to defaults. Rollback operations are single-step atomic pointer updates with append-only audit history.

## Consequences

### Positive
- Strict prevention of unauthorized or automated routing downgrades.
- Full cryptographic audit trail from empirical benchmark evidence to human approval and runtime activation.
- High-risk categories remain inviolable and cannot be downgraded by policy updates.
- Atomic file operations ensure zero risk of partial or corrupted policy states.

### Negative
- Human review is required before new model optimizations take effect in production.
