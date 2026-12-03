# Phase 8E.10-GOV.3 — Trust Boundary & Key Management Audit

**Audit Protocol**: `Phase-8.2-Hardened`  
**Preregistered Protocol Version**: `1.2.0-PREREGISTERED-LOCKED`  
**Historical Governance Status**: `AUTHORIZATION_INVALIDATED`  
**Current Gate Status**: `GATE_SECURITY_REVIEW_IMPLEMENTED_PENDING_INDEPENDENT_REVIEW`  
**Batch 8 Candidate Authoring**: `STRICTLY BLOCKED`  
**Auditor Role**: Independent Principal Application-Security Engineer, Python Runtime-Security Specialist, Filesystem-Security Researcher, and Experimental-Governance Auditor  
**Date**: 2026-10-11  

---

## 1. Executive Summary

This report delivers an independent forensic audit of the cryptographic trust boundary, key management mechanisms, canonical serialization routines, and verifier integrity within `scratch/phase8e_authoring/authorization_gate.py` (v3.0.0-ASYMMETRIC-HARDENED).

---

## 2. Origin & Integrity of `TRUSTED_PUBLIC_KEYS_REGISTRY`

### 2.1 Storage & Structure
In `authorization_gate.py` lines 59–76:
```python
TRUSTED_PUBLIC_KEYS_REGISTRY: Dict[str, Dict[str, Any]] = {
    "KEY-GOV-LEAD-ED25519-01": {
        "approver_id": "gov_lead_primary",
        "name": "Experimental-Governance Lead",
        "role": "GOVERNANCE_LEAD",
        "public_key_hex": "be5293ceea0eb9d8c1a8274527db480feaa1e29baed05c76853437002f1e9c9d",
        "scope": "AUTHORIZE_CANDIDATE_CREATION",
        "is_active": True,
    },
    "KEY-AUDITOR-SEC-ED25519-01": {
        "approver_id": "auditor_sec_review",
        "name": "Independent Security Reviewer",
        "role": "AUDITOR",
        "public_key_hex": "b59a852dbb05df825a0753d0d3b664797d27e992b1574880ca0236a28d578c77",
        "scope": "AUDIT_VERIFICATION_ONLY",
        "is_active": True,
    }
}
```

### 2.2 Boundary Vulnerability: In-Process & In-Workspace Modifiability
1. **Runtime Injection**:
   `AuthorizationGate.__init__()` accepts `trusted_keyring: Optional[Dict[str, Dict[str, Any]]] = None`. An untrusted in-process caller can pass an arbitrary dictionary of attacker public keys directly to `AuthorizationGate(trusted_keyring=...)`.
2. **Monkey-Patching**:
   Any script running in the same Python process can execute:
   ```python
   import authorization_gate
   authorization_gate.TRUSTED_PUBLIC_KEYS_REGISTRY = ATTACKER_KEYS
   ```
3. **Workspace File Modification**:
   Because `authorization_gate.py` resides on the writable workspace filesystem (`scratch/phase8e_authoring/`), an untrusted agent with write permissions can directly edit the source code of `authorization_gate.py` to add rogue public keys or remove verification checks entirely.
4. **Architectural Realism**:
   Adopting Ed25519 is an essential cryptographic improvement over HMAC, but **Ed25519 alone does not solve trust anchor integrity** if the verifier code and its public keys can be modified by the very authoring agent being restricted.

---

## 3. Cryptographic Verification & Canonical Encoding Analysis

### 3.1 Mathematical Implementation
- Library: `cryptography.hazmat.primitives.asymmetric.ed25519`
- Key Type: Curve25519 Edwards-curve Digital Signature Algorithm (EdDSA)
- Signature Size: 64 bytes (128 hex characters)
- Public Key Size: 32 bytes (64 hex characters)
- Verified: Verification is strictly non-malleable, fail-closed, and robust against forged signatures (`ADV-01`).

### 3.2 Canonical Encoding Invariants
In `authorization_gate.py`:
```python
def compute_canonical_bytes(data: Dict[str, Any]) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")
```
- **Sorted Keys**: `sort_keys=True` ensures deterministic key ordering.
- **Whitespace Removal**: `separators=(",", ":")` eliminates variable whitespace indentation.
- **Serialization Nuances Identified**:
  - *Duplicate Keys*: Standard `json.load()` overwrites duplicate keys with the last parsed value. If an approval record contains duplicate keys with conflicting values, subtle divergence between different JSON parsers could exist.
  - *Unicode Normalization*: `json.dumps()` does not enforce Unicode normalization forms (NFC vs NFD). Strings containing accented or combined characters could produce differing hashes if not normalized prior to signing.
  - *Recommendation*: Introduce `unicodedata.normalize('NFC', ...)` and an `object_pairs_hook` rejecting duplicate keys in future production revisions.

### 3.3 Verifier Checking Rigor
The verifier in `AuthorizationGate.evaluate()` explicitly checks:
1. `key_id in self.trusted_keyring` (rejects unknown keys).
2. `key_entry.get('is_active', False)` (rejects revoked/inactive keys).
3. `signed_payload.get('scope') == 'AUTHORIZE_CANDIDATE_CREATION'` (enforces authorization scope).
4. `signed_payload.get('protocol') == expected_protocol` and version match.
5. `signed_payload.get('approved_candidate_ids') == planned_specs` (enforces candidate whitelist).
6. `signed_payload.get('plan_canonical_sha256') == canonical_plan_hash` (enforces plan binding).
7. `approval_timestamp < actual_execution_timestamp` (enforces strict temporal precedence).
8. `actual_execution_timestamp <= expires_at` (enforces expiration).
9. Realtime ledger check: `self.revocation_ledger.is_revoked(appr_id)` and `plan_id`.

---

## 4. Presence of Signing Code in Workspace

### 4.1 Audit of Private Keys in Workspace
A comprehensive grep of the entire workspace confirmed:
- **Zero real private keys** exist in this repository or workspace.
- **Zero hardcoded private keys** exist in `authorization_gate.py`.

### 4.2 Audit of Signing Functions in `authorization_gate.py`
`authorization_gate.py` exports:
- `sign_approval_payload_ed25519(payload, private_key)`
- `sign_approval_payload(payload, private_key_or_secret)`

While these functions require the caller to provide an in-memory `Ed25519PrivateKey` object and do not store keys themselves, **providing signing helpers inside the verifier module blurs the boundary between verifier and signer**.

**Recommendation**:
In production, all signing code should be moved into an isolated administrative repository (`governance_admin_tools/`) completely separate from the candidate-authoring and gate-verification codebase.

---

## 5. Threat Model & Boundary Closure Requirements

To close the trust boundary:
1. **Read-Only Gate Installation**:
   `authorization_gate.py` and `TRUSTED_PUBLIC_KEYS_REGISTRY` must be installed into a system site-packages directory or container image that is mounted **read-only** (`ro`) to the authoring container.
2. **Immutable Public-Key Pinning**:
   Public keys should be pinned in an immutable configuration file or read from an external, authenticated PKI service rather than a writable workspace module.
3. **Execution Separation**:
   Candidate evaluation and launching must execute in a separate operating system process with a restricted user account that has no write permissions on the authoring code or candidate store.
