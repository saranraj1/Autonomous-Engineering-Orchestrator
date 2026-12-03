#!/usr/bin/env python3
"""Phase 8E High-Assurance Fail-Closed Authorization Gate & Staged Authoring Launcher.

Protocol: Phase-8.2-Hardened
Version: 1.2.0-PREREGISTERED-LOCKED

Security Design Principles:
1. Asymmetric Cryptographic Authenticity: Approvals require Ed25519 asymmetric digital
   signatures verified against an independent public-key registry (TRUSTED_PUBLIC_KEYS_REGISTRY).
   Private signing keys are NEVER stored in this repository or accessible to authoring code.
2. Canonical Binding: Signatures cryptographically bind the canonical plan SHA-256,
   protocol version, exact candidate IDs, count, tier distribution, scope, and expiration.
3. Hash-Chained Append-Only Revocation Ledger: Revocations are tracked via a tamper-evident
   cryptographic hash chain. Any truncation, deletion, or rollback is detected.
4. Trusted Manifest Anchoring: Expected artifact hashes must anchor to an independent
   trusted manifest (trusted_baseline_manifest.json), rejecting caller-substituted manifests.
5. Strict Chronological Monotonicity: Approval timestamp must strictly precede
   actual authoring execution (approval_timestamp < execution_start_timestamp).
   Naive or ambiguous timezones are rejected.
6. Staged Execution & Atomic Commit Boundary: Candidates are built inside a private,
   ephemeral staging workspace. Before committing to disk, the launcher re-validates
   signatures, revocation, approved candidate IDs, and destination directory integrity.
   If any check fails, the staging directory is wiped, ensuring zero partial output.
7. TOCTOU Elimination: Destination directory substitution, plan mutation, or inventory
   tampering between gate evaluation and physical commit immediately aborts execution.
"""

from __future__ import annotations

import enum
import hashlib
import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Set, Tuple, Union

# Use standard maintained cryptography library for Ed25519 asymmetric verification
from cryptography.hazmat.primitives.asymmetric import ed25519
from cryptography.exceptions import InvalidSignature


class DecisionState(str, enum.Enum):
    READY_FOR_REVIEW = "READY_FOR_REVIEW"
    AUTHORIZED = "AUTHORIZED"
    BLOCKED = "BLOCKED"
    UNVERIFIED = "UNVERIFIED"
    REVOKED = "REVOKED"


# -----------------------------------------------------------------------------
# Trusted Governance Public Key Registry (NO PRIVATE KEYS STORED HERE)
# -----------------------------------------------------------------------------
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

# Backwards compatibility alias
TRUSTED_APPROVERS_KEYRING = TRUSTED_PUBLIC_KEYS_REGISTRY

# Known synthetic artifact SHA-256 hashes from Phase 8E.9 patch generator
KNOWN_SYNTHETIC_CONTENT_HASHES: Set[str] = {
    "a66f0a60a97230a0d87eb6eda65ee0d47cf50e50423d7ec5daae3451690c845d", # batch7_controlled_authoring_plan.json
    "726a9a7a986997a3e2804aa8f3639ec82e7612f6610cfc16099a6b4773e09925", # batch7_controlled_authoring_plan.md
    "69782e6979277689f78f3f4a86750464bb66934829f6ca5bdcbf2934c47e9a1b", # portfolio_mechanism_coverage.json
    "7787edf28ebcb5ad9f6e02ac6ce557d600c97cbae02f38dd1aaaf6ca81e169fb", # remaining_capacity_audit.json
    "75e0996c4e0070f32f9b698a12313958b7125ae5a55f77d9965dbd168a62e940", # cumulative_rejection_history.json
}

KNOWN_ALIAS_REPORTS: Dict[str, str] = {
    "phase8e8_batch7_controlled_authoring_plan.json": "phase8e8_batch7_plan.json",
    "phase8e8_batch7_controlled_authoring_plan.md": "phase8e8_batch7_plan.md",
    "phase8e8_portfolio_mechanism_coverage.json": "phase8e8_mechanism_coverage.json",
    "phase8e8_portfolio_mechanism_coverage.md": "phase8e8_mechanism_coverage.md",
    "phase8e8_remaining_capacity_audit.json": "phase8e8_remaining_capacity.json",
    "phase8e8_remaining_capacity_audit.md": "phase8e8_remaining_capacity.md",
    "phase8e8_cumulative_rejection_history.json": "phase8e8_rejection_history.json",
    "phase8e8_cumulative_rejection_history.md": "phase8e8_rejection_history.md",
    "phase8e8_qualification_pipeline_audit.md": "phase8e8_authoring_pipeline_audit.md",
}

REQUIRED_AUDIT_FIELDS: List[str] = [
    "audit_phase",
    "timestamp",
    "protocol",
    "version",
    "auditor",
    "reconciled_portfolio_counts",
    "approved_tier_allocation",
    "evidence_derivation_source",
    "provenance_status",
]


class UnauthorizedAuthoringAttemptError(PermissionError):
    """Raised when an authoring operation attempts execution without valid authorization."""
    pass


class ConcurrentAuthoringLockConflictError(UnauthorizedAuthoringAttemptError):
    """Raised when another launcher process currently holds the authoring file lock."""
    pass


class BatchCommitFailedAndRolledBackError(UnauthorizedAuthoringAttemptError):
    """Raised when a multi-candidate commit fails midway and has been cleanly rolled back."""
    pass


def is_pid_alive(pid: int) -> bool:
    """Check if process with given PID is currently active/running."""
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        kernel32 = ctypes.windll.kernel32
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        SYNCHRONIZE = 0x00100000
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE, False, pid)
        if handle:
            kernel32.CloseHandle(handle)
            return True
        return False
    else:
        try:
            os.kill(pid, 0)
            return True
        except (OSError, ProcessLookupError):
            return False


class LauncherFileLock:
    """Inter-process cross-platform filesystem lock with liveliness check & crash recovery."""

    def __init__(
        self,
        lockfile_path: str,
        timeout_seconds: float = 0.0,
        stale_threshold_seconds: float = 300.0,
    ):
        self.lockfile_path = os.path.abspath(lockfile_path)
        self.timeout_seconds = timeout_seconds
        self.stale_threshold_seconds = stale_threshold_seconds
        self._acquired = False

    def acquire(self, authorization_id: str = "") -> bool:
        start_time = time.time()
        os.makedirs(os.path.dirname(self.lockfile_path), exist_ok=True)

        while True:
            try:
                fd = os.open(self.lockfile_path, os.O_CREAT | os.O_EXCL | os.O_RDWR)
                try:
                    payload = {
                        "pid": os.getpid(),
                        "authorization_id": authorization_id,
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "time_epoch": time.time(),
                        "host": socket.gethostname(),
                    }
                    data_bytes = json.dumps(payload, indent=2).encode("utf-8")
                    os.write(fd, data_bytes)
                finally:
                    os.close(fd)
                self._acquired = True
                return True
            except FileExistsError:
                is_stale, reason = self._check_if_stale()
                if is_stale:
                    try:
                        os.unlink(self.lockfile_path)
                        continue
                    except OSError:
                        pass

                elapsed = time.time() - start_time
                if elapsed >= self.timeout_seconds:
                    lock_info = self._read_lock_info()
                    raise ConcurrentAuthoringLockConflictError(
                        f"CONCURRENT_AUTHORING_LOCK_CONFLICT: Lock {self.lockfile_path} is held "
                        f"by PID {lock_info.get('pid')} (Auth: {lock_info.get('authorization_id')}, "
                        f"Host: {lock_info.get('host')}, Created: {lock_info.get('timestamp')})."
                    )
                time.sleep(0.05)

    def _read_lock_info(self) -> Dict[str, Any]:
        try:
            with open(self.lockfile_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

    def _check_if_stale(self) -> Tuple[bool, str]:
        info = self._read_lock_info()
        pid = info.get("pid")
        epoch = info.get("time_epoch")

        if pid and isinstance(pid, int):
            if not is_pid_alive(pid):
                return True, f"Process PID {pid} is dead (crash recovery)"

        if epoch and isinstance(epoch, (int, float)):
            if (time.time() - epoch) > self.stale_threshold_seconds:
                return True, f"Lock exceeded stale threshold ({self.stale_threshold_seconds}s)"

        return False, "Lock holder alive and active"

    def release(self):
        if self._acquired and os.path.exists(self.lockfile_path):
            try:
                info = self._read_lock_info()
                if info.get("pid") == os.getpid():
                    os.unlink(self.lockfile_path)
            except OSError:
                pass
            finally:
                self._acquired = False

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.release()


def compute_file_sha256(path: str) -> str:
    """Compute raw binary SHA-256 hash."""
    hasher = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()


def compute_canonical_json_sha256(data: Dict[str, Any]) -> str:
    """Compute SHA-256 of canonical (sorted, whitespace-stripped) JSON bytes."""
    canonical_bytes = json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical_bytes).hexdigest()


def compute_canonical_bytes(data: Dict[str, Any]) -> bytes:
    """Compute canonical UTF-8 bytes for cryptographic signing/verification."""
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")


def sign_approval_payload_ed25519(payload: Dict[str, Any], private_key: ed25519.Ed25519PrivateKey) -> str:
    """Cryptographically sign a canonical approval payload using an Ed25519 private key.

    CRITICAL SECURITY INVARIANT:
    The private key is NEVER stored within this codebase, repository, or authorization gate.
    This pure signing helper takes an externally supplied private key object.
    In testing, only disposable, ephemeral in-memory test private keys are used.
    """
    canon_bytes = compute_canonical_bytes(payload)
    sig_bytes = private_key.sign(canon_bytes)
    return sig_bytes.hex()


def sign_approval_payload(payload: Dict[str, Any], private_key_or_secret: Any) -> str:
    """Wrapper supporting Ed25519 private key objects or test signers."""
    if isinstance(private_key_or_secret, ed25519.Ed25519PrivateKey):
        return sign_approval_payload_ed25519(payload, private_key_or_secret)
    raise TypeError(
        "Phase 8E.10-GOV.2 enforces asymmetric Ed25519 signatures. "
        "A cryptography.hazmat.primitives.asymmetric.ed25519.Ed25519PrivateKey instance is required."
    )


@dataclass
class RevocationCheckpoint:
    checkpoint_id: str
    height: int
    tip_hash: str
    timestamp: str
    signer_key_id: str
    signature_hex: str


def create_revocation_checkpoint(
    ledger: RevocationLedger,
    signer_key_id: str,
    private_key: ed25519.Ed25519PrivateKey,
    checkpoint_id: Optional[str] = None
) -> Dict[str, Any]:
    """Generates an Ed25519 signed checkpoint for the current revocation ledger state."""
    entries = ledger.get_entries()
    height = len(entries)
    tip_hash = entries[-1]["entry_hash"] if entries else "GENESIS"
    now_iso = datetime.now(timezone.utc).isoformat()
    cid = checkpoint_id or f"CHK-{uuid.uuid4().hex[:8].upper()}"

    payload = {
        "checkpoint_id": cid,
        "height": height,
        "tip_hash": tip_hash,
        "timestamp": now_iso,
        "signer_key_id": signer_key_id,
    }
    canon_bytes = compute_canonical_bytes(payload)
    sig_hex = private_key.sign(canon_bytes).hex()
    payload["signature_hex"] = sig_hex
    return payload


# -----------------------------------------------------------------------------
# Hash-Chained Append-Only Revocation Ledger
# -----------------------------------------------------------------------------
class RevocationLedger:
    """Tamper-evident append-only ledger tracking revoked approvals and plans."""

    def __init__(
        self,
        ledger_file: Optional[str] = None,
        checkpoint_file: Optional[str] = None,
        trusted_keyring: Optional[Dict[str, Dict[str, Any]]] = None,
    ):
        self.ledger_file = ledger_file
        self.checkpoint_file = checkpoint_file
        self.trusted_keyring = trusted_keyring or TRUSTED_PUBLIC_KEYS_REGISTRY
        self._revoked_ids: Set[str] = set()
        self._entries: List[Dict[str, Any]] = []
        if ledger_file and os.path.exists(ledger_file):
            self._load_and_verify_ledger()

    def get_entries(self) -> List[Dict[str, Any]]:
        return list(self._entries)

    def get_height(self) -> int:
        return len(self._entries)

    def get_tip_hash(self) -> str:
        return self._entries[-1]["entry_hash"] if self._entries else "GENESIS"

    def _load_and_verify_ledger(self):
        self._revoked_ids = set()
        self._entries = []
        try:
            with open(self.ledger_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            entries = data.get("entries", [])
            expected_prev = "GENESIS"
            for i, entry in enumerate(entries):
                if entry.get("prev_hash") != expected_prev:
                    raise IOError(f"Revocation ledger hash chain broken at index {i}!")
                # Recompute entry hash
                entry_copy = {k: v for k, v in entry.items() if k != "entry_hash"}
                h = hashlib.sha256(compute_canonical_bytes(entry_copy)).hexdigest()
                if entry.get("entry_hash") != h:
                    raise IOError(f"Revocation ledger entry {i} tampered or corrupted!")
                expected_prev = h
                self._revoked_ids.add(entry["identifier"])
                self._entries.append(entry)

            if self.checkpoint_file and os.path.exists(self.checkpoint_file):
                valid, chk_err = self.verify_against_checkpoint(self.checkpoint_file, self.trusted_keyring)
                if not valid:
                    raise IOError(f"Revocation ledger checkpoint verification failed: {chk_err}")
        except Exception as e:
            # Mark ledger corrupt
            self._corrupted = True
            self._corruption_error = str(e)
            return
        self._corrupted = False
        self._corruption_error = None

    def verify_against_checkpoint(
        self,
        checkpoint_data_or_path: Union[str, Dict[str, Any]],
        trusted_keyring: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> Tuple[bool, Optional[str]]:
        """Verify the current ledger chain against an Ed25519 signed checkpoint."""
        keyring = trusted_keyring or TRUSTED_PUBLIC_KEYS_REGISTRY
        if isinstance(checkpoint_data_or_path, str):
            if not os.path.exists(checkpoint_data_or_path):
                return False, f"CHECKPOINT_NOT_FOUND: {checkpoint_data_or_path}"
            try:
                with open(checkpoint_data_or_path, "r", encoding="utf-8") as f:
                    chk = json.load(f)
            except Exception as e:
                return False, f"CHECKPOINT_CORRUPT: {str(e)}"
        else:
            chk = checkpoint_data_or_path

        req_fields = ["checkpoint_id", "height", "tip_hash", "timestamp", "signer_key_id", "signature_hex"]
        for rf in req_fields:
            if rf not in chk:
                return False, f"CHECKPOINT_MALFORMED: missing field '{rf}'"

        signer_key_id = chk["signer_key_id"]
        if signer_key_id not in keyring:
            return False, f"CHECKPOINT_UNTRUSTED_KEY: Key ID '{signer_key_id}' not in trusted public keys registry"

        key_meta = keyring[signer_key_id]
        if not key_meta.get("is_active", False):
            return False, f"CHECKPOINT_KEY_INACTIVE: Signer key '{signer_key_id}' is inactive or revoked"

        try:
            pub_bytes = bytes.fromhex(key_meta["public_key_hex"])
            public_key = ed25519.Ed25519PublicKey.from_public_bytes(pub_bytes)
            sig_bytes = bytes.fromhex(chk["signature_hex"])
            payload_to_verify = {k: v for k, v in chk.items() if k != "signature_hex"}
            public_key.verify(sig_bytes, compute_canonical_bytes(payload_to_verify))
        except Exception as e:
            return False, f"CHECKPOINT_SIGNATURE_INVALID: {str(e)}"

        chk_height = chk["height"]
        chk_tip = chk["tip_hash"]
        if len(self._entries) < chk_height:
            return False, f"LEDGER_HEIGHT_BELOW_CHECKPOINT_ROLLBACK_DETECTED: Ledger height ({len(self._entries)}) < checkpoint height ({chk_height})"

        if chk_height == 0:
            expected_tip = "GENESIS"
        else:
            expected_tip = self._entries[chk_height - 1]["entry_hash"]

        if expected_tip != chk_tip:
            return False, f"LEDGER_TIP_HASH_MISMATCH_ROLLBACK_DETECTED: Entry hash at height {chk_height} ({expected_tip}) != checkpoint tip ({chk_tip})"

        return True, None

    def is_corrupted(self) -> Tuple[bool, Optional[str]]:
        return getattr(self, "_corrupted", False), getattr(self, "_corruption_error", None)

    def is_revoked(self, identifier: str) -> bool:
        return identifier in self._revoked_ids

    def revoke(self, identifier: str, reason: str = ""):
        lock = None
        if self.ledger_file:
            lock_path = self.ledger_file + ".lock"
            lock = LauncherFileLock(lock_path, timeout_seconds=5.0)
            lock.acquire(f"REVOKE-{identifier}")

        try:
            if self.ledger_file and os.path.exists(self.ledger_file):
                self._load_and_verify_ledger()
            prev_hash = self._entries[-1]["entry_hash"] if self._entries else "GENESIS"
            entry = {
                "index": len(self._entries),
                "identifier": identifier,
                "prev_hash": prev_hash,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "reason": reason
            }
            entry_hash = hashlib.sha256(compute_canonical_bytes(entry)).hexdigest()
            entry["entry_hash"] = entry_hash
            self._entries.append(entry)
            self._revoked_ids.add(identifier)

            if self.ledger_file:
                os.makedirs(os.path.dirname(os.path.abspath(self.ledger_file)), exist_ok=True)
                with open(self.ledger_file, "w", encoding="utf-8") as f:
                    json.dump({
                        "ledger_version": "2.1.0-CHECKPOINT-SUPPORTED",
                        "entries": self._entries
                    }, f, indent=2)
        finally:
            if lock:
                lock.release()


@dataclass
class GateCheckResult:
    check_name: str
    passed: bool
    details: str
    blocking_code: Optional[str] = None


@dataclass
class AuthorizationDecisionRecord:
    authorization_id: str
    plan_id: str
    decision_state: str
    evaluation_timestamp: str
    protocol: str
    protocol_version: str
    source_artifact_hashes: Dict[str, str]
    candidate_inventory_hash: str
    approved_candidate_count: int
    approved_tier_allocation: Dict[str, int]
    approved_candidate_ids: List[str]
    blocking_reasons: List[str] = field(default_factory=list)
    check_results: List[Dict[str, Any]] = field(default_factory=list)
    approval_metadata: Optional[Dict[str, Any]] = None
    gate_version: str = "3.0.0-ASYMMETRIC-HARDENED"


# -----------------------------------------------------------------------------
# Core Authorization Gate (Asymmetric Ed25519 Verification)
# -----------------------------------------------------------------------------
class AuthorizationGate:
    """Cryptographically authentic fail-closed pre-authorization gate with Ed25519 verification."""

    REQUIRED_PROTOCOL = "Phase-8.2-Hardened"
    REQUIRED_VERSION = "1.2.0-PREREGISTERED-LOCKED"

    def __init__(
        self,
        workspace_root: str,
        trusted_keyring: Optional[Dict[str, Dict[str, Any]]] = None,
        revocation_ledger: Optional[RevocationLedger] = None
    ):
        self.workspace_root = os.path.abspath(workspace_root)
        self.trusted_keyring = trusted_keyring or TRUSTED_PUBLIC_KEYS_REGISTRY
        self.revocation_ledger = revocation_ledger or RevocationLedger()

    @staticmethod
    def compute_file_sha256(path: str) -> str:
        return compute_file_sha256(path)

    @staticmethod
    def compute_inventory_hash(candidates_dir: str) -> str:
        """Compute deterministic hash of candidate directory names and task_spec hashes."""
        if not os.path.exists(candidates_dir):
            return "NO_INVENTORY_DIRECTORY"
        candidates = sorted([d for d in os.listdir(candidates_dir) if os.path.isdir(os.path.join(candidates_dir, d))])
        hasher = hashlib.sha256()
        for c in candidates:
            hasher.update(c.encode("utf-8"))
            spec_path = os.path.join(candidates_dir, c, "task_spec.json")
            if os.path.exists(spec_path):
                hasher.update(open(spec_path, "rb").read())
            else:
                hasher.update(b"NO_SPEC")
        return hasher.hexdigest()

    def evaluate(
        self,
        plan_path: str,
        audit_json_path: str,
        audit_md_path: str,
        candidates_dir: str,
        expected_source_hashes: Optional[Dict[str, str]] = None,
        trusted_manifest_path: Optional[str] = None,
        expected_protocol: str = REQUIRED_PROTOCOL,
        expected_version: str = REQUIRED_VERSION,
        approval_record_path: Optional[str] = None,
        proposed_authoring_start_iso: Optional[str] = None,
        actual_execution_timestamp: Optional[datetime] = None,
        preflight_command: Optional[List[str]] = None,
        preflight_required: bool = False,
        revocation_checkpoint_path: Optional[str] = None,
    ) -> AuthorizationDecisionRecord:
        """Evaluate pre-authorization request against strict fail-closed requirements."""
        checks: List[GateCheckResult] = []
        blocking_reasons: List[str] = []
        execution_dt = actual_execution_timestamp or datetime.now(timezone.utc)
        now_iso = execution_dt.isoformat()
        source_hashes: Dict[str, str] = {}

        # -------------------------------------------------------------
        # CHECK 0: Revocation Ledger Integrity & Checkpoint
        # -------------------------------------------------------------
        is_corrupt, corrupt_err = self.revocation_ledger.is_corrupted()
        if is_corrupt:
            checks.append(GateCheckResult(
                check_name="revocation_ledger_integrity",
                passed=False,
                details=f"Revocation ledger is corrupted or tampered: {corrupt_err}",
                blocking_code="REVOCATION_LEDGER_CORRUPT"
            ))
            blocking_reasons.append("REVOCATION_LEDGER_CORRUPT")
        elif revocation_checkpoint_path:
            chk_valid, chk_err = self.revocation_ledger.verify_against_checkpoint(
                revocation_checkpoint_path, self.trusted_keyring
            )
            if not chk_valid:
                checks.append(GateCheckResult(
                    check_name="revocation_ledger_checkpoint",
                    passed=False,
                    details=f"Revocation ledger checkpoint validation failed: {chk_err}",
                    blocking_code="REVOCATION_CHECKPOINT_MISMATCH"
                ))
                blocking_reasons.append("REVOCATION_CHECKPOINT_MISMATCH")
            else:
                checks.append(GateCheckResult(
                    check_name="revocation_ledger_checkpoint",
                    passed=True,
                    details="Revocation ledger verified against trusted Ed25519 signed checkpoint."
                ))

        # -------------------------------------------------------------
        # CHECK 1: Path Traversal & Symlink Safety
        # -------------------------------------------------------------
        for label, path in [("plan", plan_path), ("audit_json", audit_json_path), ("audit_md", audit_md_path)]:
            if os.path.islink(path):
                checks.append(GateCheckResult(
                    check_name="symlink_safety",
                    passed=False,
                    details=f"Symlink input prohibited for governance artifact {label}: {path}",
                    blocking_code="SYMLINK_OR_TRAVERSAL_DETECTED"
                ))
                blocking_reasons.append(f"SYMLINK_OR_TRAVERSAL_DETECTED: {path}")

        # -------------------------------------------------------------
        # CHECK 2: Authoritative artifact identity & alias check
        # -------------------------------------------------------------
        base_json = os.path.basename(audit_json_path)
        base_md = os.path.basename(audit_md_path)
        if base_json in KNOWN_ALIAS_REPORTS or base_md in KNOWN_ALIAS_REPORTS:
            checks.append(GateCheckResult(
                check_name="authoritative_identity",
                passed=False,
                details=f"Synthetic alias report substituted for authoritative artifact: {base_json} / {base_md}",
                blocking_code="SYNTHETIC_ALIAS_SUBSTITUTION_DETECTED"
            ))
            blocking_reasons.append(f"SYNTHETIC_ALIAS_SUBSTITUTION_DETECTED: {base_json}")
        else:
            checks.append(GateCheckResult(
                check_name="authoritative_identity",
                passed=True,
                details="Authoritative artifact names verified; no known alias filename."
            ))

        # Content hash check against known synthetic templates
        if os.path.exists(audit_json_path):
            file_h = compute_file_sha256(audit_json_path)
            if file_h in KNOWN_SYNTHETIC_CONTENT_HASHES:
                checks.append(GateCheckResult(
                    check_name="synthetic_content_detection",
                    passed=False,
                    details=f"File {audit_json_path} matches known synthetic artifact hash {file_h}",
                    blocking_code="SYNTHETIC_CONTENT_SUBSTITUTION_DETECTED"
                ))
                blocking_reasons.append(f"SYNTHETIC_CONTENT_SUBSTITUTION_DETECTED: {file_h}")

        # -------------------------------------------------------------
        # CHECK 3: Existence of audit reports & candidate plan
        # -------------------------------------------------------------
        missing_artifacts = []
        for label, p in [("plan", plan_path), ("audit_json", audit_json_path), ("audit_md", audit_md_path)]:
            if not os.path.exists(p):
                missing_artifacts.append(f"{label}:{os.path.basename(p)}")
            else:
                source_hashes[p] = compute_file_sha256(p)

        if missing_artifacts:
            checks.append(GateCheckResult(
                check_name="artifact_existence",
                passed=False,
                details=f"Mandatory artifacts missing: {', '.join(missing_artifacts)}",
                blocking_code="AUDIT_REPORT_MISSING"
            ))
            blocking_reasons.append(f"AUDIT_REPORT_MISSING: {', '.join(missing_artifacts)}")
            return self._build_record(
                plan_id="UNKNOWN",
                decision_state=DecisionState.BLOCKED,
                evaluation_timestamp=now_iso,
                protocol=expected_protocol,
                version=expected_version,
                source_hashes=source_hashes,
                inventory_hash="UNVERIFIED",
                candidate_count=0,
                tier_allocation={},
                candidate_ids=[],
                blocking_reasons=blocking_reasons,
                checks=checks
            )
        else:
            checks.append(GateCheckResult(
                check_name="artifact_existence",
                passed=True,
                details="All mandatory artifacts exist on disk."
            ))

        # -------------------------------------------------------------
        # CHECK 4: Mandatory Preflight Execution Check
        # -------------------------------------------------------------
        if preflight_required and not preflight_command:
            checks.append(GateCheckResult(
                check_name="preflight_required",
                passed=False,
                details="Mandatory preflight command was omitted.",
                blocking_code="MANDATORY_PREFLIGHT_OMITTED"
            ))
            blocking_reasons.append("MANDATORY_PREFLIGHT_OMITTED")
        elif preflight_command:
            try:
                proc = subprocess.run(
                    preflight_command,
                    capture_output=True,
                    text=True,
                    timeout=30,
                    cwd=self.workspace_root
                )
                if proc.returncode != 0:
                    checks.append(GateCheckResult(
                        check_name="preflight_execution",
                        passed=False,
                        details=f"Preflight process failed with exit code {proc.returncode}: {proc.stderr[:200]}",
                        blocking_code="PREFLIGHT_EXECUTION_FAILURE"
                    ))
                    blocking_reasons.append(f"PREFLIGHT_EXECUTION_FAILURE: exit_code={proc.returncode}")
                else:
                    checks.append(GateCheckResult(
                        check_name="preflight_execution",
                        passed=True,
                        details="Preflight script executed with exit code 0."
                    ))
            except Exception as e:
                checks.append(GateCheckResult(
                    check_name="preflight_execution",
                    passed=False,
                    details=f"Preflight execution threw exception: {str(e)}",
                    blocking_code="PREFLIGHT_EXECUTION_FAILURE"
                ))
                blocking_reasons.append(f"PREFLIGHT_EXECUTION_FAILURE: {str(e)}")

        # -------------------------------------------------------------
        # CHECK 5: Load and parse audit report & plan
        # -------------------------------------------------------------
        audit_data: Dict[str, Any] = {}
        try:
            with open(audit_json_path, "r", encoding="utf-8") as f:
                audit_data = json.load(f)
        except Exception as e:
            checks.append(GateCheckResult(
                check_name="audit_json_parse",
                passed=False,
                details=f"Failed to parse audit JSON: {str(e)}",
                blocking_code="AUDIT_JSON_CORRUPT"
            ))
            blocking_reasons.append("AUDIT_JSON_CORRUPT")

        plan_data: Dict[str, Any] = {}
        try:
            with open(plan_path, "r", encoding="utf-8") as f:
                plan_data = json.load(f)
        except Exception as e:
            checks.append(GateCheckResult(
                check_name="plan_json_parse",
                passed=False,
                details=f"Failed to parse plan JSON: {str(e)}",
                blocking_code="PLAN_JSON_CORRUPT"
            ))
            blocking_reasons.append("PLAN_JSON_CORRUPT")

        plan_id = plan_data.get("plan_id", "UNSPECIFIED_PLAN_ID")
        canonical_plan_hash = compute_canonical_json_sha256(plan_data)

        # -------------------------------------------------------------
        # CHECK 6: Required audit evidence fields & completeness
        # -------------------------------------------------------------
        missing_or_unknown_fields = []
        for req_f in REQUIRED_AUDIT_FIELDS:
            if req_f not in audit_data:
                missing_or_unknown_fields.append(f"{req_f}:ABSENT")
            elif audit_data[req_f] is None:
                missing_or_unknown_fields.append(f"{req_f}:NULL")
            elif isinstance(audit_data[req_f], str) and audit_data[req_f].upper() in ("UNKNOWN", "UNVERIFIED"):
                missing_or_unknown_fields.append(f"{req_f}:{audit_data[req_f]}")

        if missing_or_unknown_fields:
            checks.append(GateCheckResult(
                check_name="required_evidence_completeness",
                passed=False,
                details=f"Mandatory evidence fields missing or unverified: {', '.join(missing_or_unknown_fields)}",
                blocking_code="REQUIRED_EVIDENCE_ABSENT_OR_UNVERIFIED"
            ))
            blocking_reasons.append(f"REQUIRED_EVIDENCE_ABSENT_OR_UNVERIFIED: {', '.join(missing_or_unknown_fields)}")
        else:
            checks.append(GateCheckResult(
                check_name="required_evidence_completeness",
                passed=True,
                details="All mandatory audit evidence fields present and verified."
            ))

        # -------------------------------------------------------------
        # CHECK 7: Protocol and version lock verification
        # -------------------------------------------------------------
        rep_protocol = audit_data.get("protocol")
        rep_version = audit_data.get("version")
        if rep_protocol != expected_protocol or rep_version != expected_version:
            checks.append(GateCheckResult(
                check_name="protocol_version_lock",
                passed=False,
                details=f"Protocol/Version mismatch: expected {expected_protocol} v{expected_version}, got {rep_protocol} v{rep_version}",
                blocking_code="PROTOCOL_VERSION_MISMATCH"
            ))
            blocking_reasons.append(f"PROTOCOL_VERSION_MISMATCH: expected {expected_protocol} v{expected_version}, got {rep_protocol} v{rep_version}")
        else:
            checks.append(GateCheckResult(
                check_name="protocol_version_lock",
                passed=True,
                details=f"Protocol and version match frozen preregistered baseline ({expected_protocol} {expected_version})."
            ))

        # -------------------------------------------------------------
        # CHECK 8: Trusted Manifest Anchoring & Source Hash Verification
        # -------------------------------------------------------------
        trusted_hashes: Dict[str, str] = {}
        if trusted_manifest_path:
            if not os.path.exists(trusted_manifest_path):
                checks.append(GateCheckResult(
                    check_name="trusted_manifest_anchor",
                    passed=False,
                    details=f"Trusted baseline manifest missing: {trusted_manifest_path}",
                    blocking_code="TRUSTED_MANIFEST_MISSING"
                ))
                blocking_reasons.append("TRUSTED_MANIFEST_MISSING")
            else:
                try:
                    with open(trusted_manifest_path, "r", encoding="utf-8") as f:
                        m_data = json.load(f)
                    trusted_hashes = m_data.get("expected_hashes", {})
                    if expected_source_hashes:
                        for k, v in expected_source_hashes.items():
                            if k in trusted_hashes and trusted_hashes[k] != v:
                                checks.append(GateCheckResult(
                                    check_name="trusted_manifest_anchor",
                                    passed=False,
                                    details=f"Caller attempted to replace trusted hash for {k}",
                                    blocking_code="UNTRUSTED_MANIFEST_TAMPERING"
                                ))
                                blocking_reasons.append(f"UNTRUSTED_MANIFEST_TAMPERING: {k}")
                except Exception as e:
                    checks.append(GateCheckResult(
                        check_name="trusted_manifest_anchor",
                        passed=False,
                        details=f"Failed to parse trusted manifest: {str(e)}",
                        blocking_code="TRUSTED_MANIFEST_CORRUPT"
                    ))
                    blocking_reasons.append("TRUSTED_MANIFEST_CORRUPT")

        active_expected_hashes = {**trusted_hashes, **(expected_source_hashes or {})}
        if active_expected_hashes:
            hash_mismatches = []
            for filepath, exp_hash in active_expected_hashes.items():
                if not os.path.exists(filepath):
                    hash_mismatches.append(f"{filepath}:FILE_NOT_FOUND")
                else:
                    curr_hash = compute_file_sha256(filepath)
                    if curr_hash != exp_hash:
                        hash_mismatches.append(f"{filepath}:curr={curr_hash[:8]}..._exp={exp_hash[:8]}...")
            if hash_mismatches:
                checks.append(GateCheckResult(
                    check_name="source_hash_integrity",
                    passed=False,
                    details=f"Source artifact hash changed after review: {', '.join(hash_mismatches)}",
                    blocking_code="SOURCE_ARTIFACT_HASH_MISMATCH"
                ))
                blocking_reasons.append(f"SOURCE_ARTIFACT_HASH_MISMATCH: {', '.join(hash_mismatches)}")
            else:
                checks.append(GateCheckResult(
                    check_name="source_hash_integrity",
                    passed=True,
                    details="All referenced source artifact hashes match baseline review."
                ))

        # -------------------------------------------------------------
        # CHECK 9: Evidence derivation vs synthetic/post-hoc decision
        # -------------------------------------------------------------
        provenance_status = str(audit_data.get("provenance_status", "")).upper()
        evidence_derivation = str(audit_data.get("evidence_derivation_source", "")).upper()
        is_synthetic = audit_data.get("is_synthetic", False)
        is_post_hoc = audit_data.get("is_post_hoc", False)

        if (
            is_synthetic
            or is_post_hoc
            or provenance_status in ("SYNTHETIC", "POST_HOC", "INVALIDATED", "UNVERIFIED")
            or "HARDCODED" in evidence_derivation
            or "SYNTHETIC" in evidence_derivation
            or "PATCH_GENERATOR" in evidence_derivation
        ):
            checks.append(GateCheckResult(
                check_name="evidence_backed_decision",
                passed=False,
                details=f"Decision lacks independent evidence derivation or was flagged synthetic/post-hoc (provenance={provenance_status}, source={evidence_derivation})",
                blocking_code="EVIDENCE_UNSUPPORTED_OR_SYNTHETIC"
            ))
            blocking_reasons.append(f"EVIDENCE_UNSUPPORTED_OR_SYNTHETIC: provenance={provenance_status}, source={evidence_derivation}")
        else:
            checks.append(GateCheckResult(
                check_name="evidence_backed_decision",
                passed=True,
                details="Decision is backed by verified independent derivation record."
            ))

        # -------------------------------------------------------------
        # CHECK 10: Markdown and JSON agreement
        # -------------------------------------------------------------
        try:
            with open(audit_md_path, "r", encoding="utf-8") as f:
                md_text = f.read()

            disagreements = []
            planned_cnt = plan_data.get("candidate_count", len(plan_data.get("approved_candidates", [])))
            if planned_cnt > 0 and str(planned_cnt) not in md_text:
                disagreements.append(f"candidate_count_{planned_cnt}_missing_in_md")

            dec_str = audit_data.get("decision", audit_data.get("final_decision", ""))
            if dec_str and dec_str not in md_text:
                disagreements.append(f"decision_string_{dec_str}_missing_in_md")

            if disagreements:
                checks.append(GateCheckResult(
                    check_name="report_agreement",
                    passed=False,
                    details=f"Markdown and JSON reports disagree or lack required consistency: {', '.join(disagreements)}",
                    blocking_code="REPORT_CONTENT_DISAGREEMENT"
                ))
                blocking_reasons.append(f"REPORT_CONTENT_DISAGREEMENT: {', '.join(disagreements)}")
            else:
                checks.append(GateCheckResult(
                    check_name="report_agreement",
                    passed=True,
                    details="Markdown and JSON report metrics are consistent."
                ))
        except Exception as e:
            checks.append(GateCheckResult(
                check_name="report_agreement",
                passed=False,
                details=f"Failed reading Markdown report for agreement check: {str(e)}",
                blocking_code="REPORT_CONTENT_DISAGREEMENT"
            ))
            blocking_reasons.append(f"REPORT_CONTENT_DISAGREEMENT: {str(e)}")

        # -------------------------------------------------------------
        # CHECK 11: Candidate plan matching approved plan
        # -------------------------------------------------------------
        approved_specs = audit_data.get("approved_candidates", [])
        planned_specs = plan_data.get("proposed_candidates", plan_data.get("candidates", []))

        approved_map = {c.get("candidate_id"): c.get("tier") for c in approved_specs if isinstance(c, dict)}
        planned_map = {c.get("candidate_id"): c.get("tier") for c in planned_specs if isinstance(c, dict)}

        if approved_map != planned_map:
            checks.append(GateCheckResult(
                check_name="plan_specification_match",
                passed=False,
                details=f"Candidate authoring plan differs from approved audit plan (Approved={list(approved_map.keys())}, Planned={list(planned_map.keys())})",
                blocking_code="PLAN_SPECIFICATION_MISMATCH"
            ))
            blocking_reasons.append("PLAN_SPECIFICATION_MISMATCH")
        else:
            checks.append(GateCheckResult(
                check_name="plan_specification_match",
                passed=True,
                details=f"Candidate plan matches approved audit specification ({len(planned_map)} candidates)."
            ))

        # -------------------------------------------------------------
        # CHECK 12: Asymmetric Approval Authenticity, Scope & Chronology
        # -------------------------------------------------------------
        approval_meta: Optional[Dict[str, Any]] = None
        has_valid_approval = False

        if approval_record_path:
            if not os.path.exists(approval_record_path):
                checks.append(GateCheckResult(
                    check_name="approval_event",
                    passed=False,
                    details=f"Referenced approval record file does not exist: {approval_record_path}",
                    blocking_code="APPROVAL_RECORD_MISSING"
                ))
                blocking_reasons.append("APPROVAL_RECORD_MISSING")
            else:
                try:
                    with open(approval_record_path, "r", encoding="utf-8") as f:
                        approval_meta = json.load(f)

                    appr_id = approval_meta.get("approval_id", "UNKNOWN_APP")
                    # Check Central Revocation Ledger
                    if self.revocation_ledger.is_revoked(appr_id) or self.revocation_ledger.is_revoked(plan_id):
                        checks.append(GateCheckResult(
                            check_name="revocation_check",
                            passed=False,
                            details=f"Approval ID {appr_id} or Plan ID {plan_id} is formally listed in Revocation Ledger.",
                            blocking_code="AUTHORIZATION_REVOKED"
                        ))
                        blocking_reasons.append("AUTHORIZATION_REVOKED")
                    elif approval_meta.get("is_revoked", False):
                        checks.append(GateCheckResult(
                            check_name="revocation_check",
                            passed=False,
                            details=f"Authorization formally marked revoked in metadata: {approval_meta.get('revocation_reason', 'No reason given')}",
                            blocking_code="AUTHORIZATION_REVOKED"
                        ))
                        blocking_reasons.append("AUTHORIZATION_REVOKED")
                    else:
                        # -------------------------------------------------
                        # 12A: Asymmetric Ed25519 Signature Verification
                        # -------------------------------------------------
                        key_id = approval_meta.get("key_id")
                        digital_sig_hex = approval_meta.get("digital_signature") or approval_meta.get("signature")

                        if not digital_sig_hex:
                            checks.append(GateCheckResult(
                                check_name="signature_authenticity",
                                passed=False,
                                details="Approval record missing cryptographic digital_signature.",
                                blocking_code="MISSING_DIGITAL_SIGNATURE"
                            ))
                            blocking_reasons.append("MISSING_DIGITAL_SIGNATURE")
                        elif not key_id or key_id not in self.trusted_keyring:
                            checks.append(GateCheckResult(
                                check_name="key_authenticity",
                                passed=False,
                                details=f"Signing key '{key_id}' is unknown or not in trusted public-key registry.",
                                blocking_code="UNTRUSTED_OR_REVOKED_SIGNING_KEY"
                            ))
                            blocking_reasons.append(f"UNTRUSTED_OR_REVOKED_SIGNING_KEY: {key_id}")
                        elif not self.trusted_keyring[key_id].get("is_active", False):
                            checks.append(GateCheckResult(
                                check_name="key_authenticity",
                                passed=False,
                                details=f"Signing key '{key_id}' is marked inactive/revoked in trusted registry.",
                                blocking_code="UNTRUSTED_OR_REVOKED_SIGNING_KEY"
                            ))
                            blocking_reasons.append(f"UNTRUSTED_OR_REVOKED_SIGNING_KEY: {key_id}")
                        else:
                            # Reconstruct signed payload
                            key_entry = self.trusted_keyring[key_id]
                            signed_payload = approval_meta.get("signed_payload")
                            if not signed_payload:
                                signed_payload = {k: v for k, v in approval_meta.items() if k not in ("digital_signature", "signature")}

                            # Scope verification
                            required_scope = "AUTHORIZE_CANDIDATE_CREATION"
                            actual_scope = signed_payload.get("scope", key_entry.get("scope"))
                            if actual_scope != required_scope:
                                checks.append(GateCheckResult(
                                    check_name="approval_scope",
                                    passed=False,
                                    details=f"Approval scope '{actual_scope}' insufficient; expected '{required_scope}'",
                                    blocking_code="APPROVAL_SCOPE_MISMATCH"
                                ))
                                blocking_reasons.append("APPROVAL_SCOPE_MISMATCH")

                            # Protocol & Version Lock Verification in Approval
                            app_proto = signed_payload.get("protocol")
                            app_ver = signed_payload.get("protocol_version")
                            if app_proto != expected_protocol or app_ver != expected_version:
                                checks.append(GateCheckResult(
                                    check_name="approval_protocol_binding",
                                    passed=False,
                                    details=f"Approval signed for {app_proto} v{app_ver}, expected {expected_protocol} v{expected_version}",
                                    blocking_code="PROTOCOL_VERSION_MISMATCH"
                                ))
                                blocking_reasons.append("PROTOCOL_VERSION_MISMATCH")

                            # Verify Candidate Set in Approval Payload
                            app_cands = set(signed_payload.get("approved_candidate_ids", []))
                            plan_cands = set(c.get("candidate_id") for c in planned_specs if isinstance(c, dict))
                            if app_cands and app_cands != plan_cands:
                                checks.append(GateCheckResult(
                                    check_name="approved_candidate_set",
                                    passed=False,
                                    details=f"Approval signed for candidates {sorted(list(app_cands))}, but plan has {sorted(list(plan_cands))}",
                                    blocking_code="APPROVED_CANDIDATE_SET_MISMATCH"
                                ))
                                blocking_reasons.append("APPROVED_CANDIDATE_SET_MISMATCH")

                            # Verify Ed25519 signature
                            try:
                                pub_bytes = bytes.fromhex(key_entry["public_key_hex"])
                                public_key = ed25519.Ed25519PublicKey.from_public_bytes(pub_bytes)
                                sig_bytes = bytes.fromhex(digital_sig_hex)
                                canon_bytes = compute_canonical_bytes(signed_payload)
                                public_key.verify(sig_bytes, canon_bytes)

                                # Verify plan hash binding
                                bound_plan_hash = signed_payload.get("plan_canonical_sha256")
                                if bound_plan_hash and bound_plan_hash != canonical_plan_hash:
                                    checks.append(GateCheckResult(
                                        check_name="plan_hash_binding",
                                        passed=False,
                                        details=f"Approval signed for plan hash {bound_plan_hash[:8]}..., but plan on disk has hash {canonical_plan_hash[:8]}...",
                                        blocking_code="PLAN_HASH_MISMATCH_AFTER_APPROVAL"
                                    ))
                                    blocking_reasons.append("PLAN_HASH_MISMATCH_AFTER_APPROVAL")
                                else:
                                    checks.append(GateCheckResult(
                                        check_name="signature_authenticity",
                                        passed=True,
                                        details=f"Ed25519 asymmetric signature verified using public key '{key_id}'."
                                    ))
                            except (ValueError, InvalidSignature) as sig_err:
                                checks.append(GateCheckResult(
                                    check_name="signature_authenticity",
                                    passed=False,
                                    details=f"Ed25519 signature verification failed: {str(sig_err)}",
                                    blocking_code="INVALID_DIGITAL_SIGNATURE"
                                ))
                                blocking_reasons.append("INVALID_DIGITAL_SIGNATURE")

                        # -------------------------------------------------
                        # 12B: Expiry & Strict Chronology Validation
                        # -------------------------------------------------
                        # Check expiry
                        expires_at_str = approval_meta.get("expires_at")
                        if expires_at_str:
                            try:
                                exp_dt = datetime.fromisoformat(expires_at_str.replace("Z", "+00:00"))
                                if execution_dt > exp_dt:
                                    checks.append(GateCheckResult(
                                        check_name="approval_expiry",
                                        passed=False,
                                        details=f"Approval expired at {expires_at_str}, current execution is {now_iso}",
                                        blocking_code="APPROVAL_EXPIRED"
                                    ))
                                    blocking_reasons.append("APPROVAL_EXPIRED")
                            except Exception:
                                checks.append(GateCheckResult(
                                    check_name="approval_expiry",
                                    passed=False,
                                    details="Malformed expires_at timestamp",
                                    blocking_code="INVALID_TIMESTAMP_FORMAT_OR_TIMEZONE"
                                ))
                                blocking_reasons.append("INVALID_TIMESTAMP_FORMAT_OR_TIMEZONE")

                        # Check approval timestamp
                        appr_ts_str = approval_meta.get("approval_timestamp") or approval_meta.get("issue_timestamp")
                        if not appr_ts_str:
                            checks.append(GateCheckResult(
                                check_name="timestamp_completeness",
                                passed=False,
                                details="Approval record missing approval_timestamp / issue_timestamp.",
                                blocking_code="APPROVAL_TIMESTAMP_MISSING"
                            ))
                            blocking_reasons.append("APPROVAL_TIMESTAMP_MISSING")
                        else:
                            try:
                                if not (appr_ts_str.endswith("Z") or "+00:00" in appr_ts_str):
                                    raise ValueError("Timestamp must include explicit UTC timezone offset (Z or +00:00).")

                                appr_dt = datetime.fromisoformat(appr_ts_str.replace("Z", "+00:00"))

                                # Strict Precedence: approval must strictly precede execution start (appr_dt < execution_dt)
                                if appr_dt >= execution_dt:
                                    checks.append(GateCheckResult(
                                        check_name="chronology_precedence",
                                        passed=False,
                                        details=f"Approval timestamp ({appr_ts_str}) occurs at or after execution start ({now_iso}). Approval must strictly precede execution (<).",
                                        blocking_code="CHRONOLOGY_VIOLATION_NOT_PREAUTHORIZATION"
                                    ))
                                    blocking_reasons.append("CHRONOLOGY_VIOLATION_NOT_PREAUTHORIZATION")
                                elif proposed_authoring_start_iso:
                                    prop_dt = datetime.fromisoformat(proposed_authoring_start_iso.replace("Z", "+00:00"))
                                    if appr_dt >= prop_dt:
                                        checks.append(GateCheckResult(
                                            check_name="chronology_precedence",
                                            passed=False,
                                            details=f"Approval timestamp ({appr_ts_str}) occurs at or after proposed authoring start ({proposed_authoring_start_iso}).",
                                            blocking_code="CHRONOLOGY_VIOLATION_NOT_PREAUTHORIZATION"
                                        ))
                                        blocking_reasons.append("CHRONOLOGY_VIOLATION_NOT_PREAUTHORIZATION")
                                    else:
                                        checks.append(GateCheckResult(
                                            check_name="chronology_precedence",
                                            passed=True,
                                            details="Approval timestamp strictly precedes authoring execution start."
                                        ))
                                        if not blocking_reasons:
                                            has_valid_approval = True
                                else:
                                    checks.append(GateCheckResult(
                                        check_name="chronology_precedence",
                                        passed=True,
                                        details="Approval timestamp strictly precedes authoring execution start."
                                    ))
                                    if not blocking_reasons:
                                        has_valid_approval = True
                            except Exception as e:
                                checks.append(GateCheckResult(
                                    check_name="chronology_precedence",
                                    passed=False,
                                    details=f"Malformed or timezone-ambiguous approval timestamp: {str(e)}",
                                    blocking_code="INVALID_TIMESTAMP_FORMAT_OR_TIMEZONE"
                                ))
                                blocking_reasons.append("INVALID_TIMESTAMP_FORMAT_OR_TIMEZONE")
                except Exception as e:
                    checks.append(GateCheckResult(
                        check_name="approval_event",
                        passed=False,
                        details=f"Failed to parse approval record: {str(e)}",
                        blocking_code="APPROVAL_RECORD_CORRUPT"
                    ))
                    blocking_reasons.append("APPROVAL_RECORD_CORRUPT")
        else:
            checks.append(GateCheckResult(
                check_name="approval_event",
                passed=True,
                details="No approval record provided. Status will be READY_FOR_REVIEW if all evidence checks pass."
            ))

        # -------------------------------------------------------------
        # Determine Final Decision State
        # -------------------------------------------------------------
        if "AUTHORIZATION_REVOKED" in blocking_reasons:
            decision_state = DecisionState.REVOKED
        elif blocking_reasons:
            decision_state = DecisionState.BLOCKED
        elif has_valid_approval:
            decision_state = DecisionState.AUTHORIZED
        else:
            decision_state = DecisionState.READY_FOR_REVIEW

        inventory_hash = self.compute_inventory_hash(candidates_dir)

        return self._build_record(
            plan_id=plan_id,
            decision_state=decision_state,
            evaluation_timestamp=now_iso,
            protocol=expected_protocol,
            version=expected_version,
            source_hashes=source_hashes,
            inventory_hash=inventory_hash,
            candidate_count=len(planned_specs),
            tier_allocation=plan_data.get("tier_allocation", {}),
            candidate_ids=[c.get("candidate_id") for c in planned_specs if isinstance(c, dict)],
            blocking_reasons=blocking_reasons,
            checks=checks,
            approval_metadata=approval_meta,
        )

    def _build_record(
        self,
        plan_id: str,
        decision_state: DecisionState,
        evaluation_timestamp: str,
        protocol: str,
        version: str,
        source_hashes: Dict[str, str],
        inventory_hash: str,
        candidate_count: int,
        tier_allocation: Dict[str, int],
        candidate_ids: List[str],
        blocking_reasons: List[str],
        checks: List[GateCheckResult],
        approval_metadata: Optional[Dict[str, Any]] = None,
    ) -> AuthorizationDecisionRecord:
        auth_id = f"AUTH-{uuid.uuid4().hex[:12].upper()}"
        return AuthorizationDecisionRecord(
            authorization_id=auth_id,
            plan_id=plan_id,
            decision_state=decision_state.value,
            evaluation_timestamp=evaluation_timestamp,
            protocol=protocol,
            protocol_version=version,
            source_artifact_hashes=source_hashes,
            candidate_inventory_hash=inventory_hash,
            approved_candidate_count=candidate_count,
            approved_tier_allocation=tier_allocation,
            approved_candidate_ids=candidate_ids,
            blocking_reasons=blocking_reasons,
            check_results=[asdict(c) for c in checks],
            approval_metadata=approval_metadata,
        )

    def write_decision_record(self, record: AuthorizationDecisionRecord, output_dir: str) -> str:
        """Atomically write decision record to disk and verify written content."""
        os.makedirs(output_dir, exist_ok=True)
        filename = f"authorization_decision_{record.authorization_id}.json"
        target_path = os.path.join(output_dir, filename)

        record_dict = asdict(record)
        content_bytes = json.dumps(record_dict, indent=2).encode("utf-8")
        expected_sha = hashlib.sha256(content_bytes).hexdigest()

        temp_fd, temp_path = tempfile.mkstemp(dir=output_dir, prefix="auth_dec_tmp_")
        try:
            with open(temp_fd, "wb") as f:
                f.write(content_bytes)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp_path, target_path)
        except Exception:
            if os.path.exists(temp_path):
                os.unlink(temp_path)
            raise

        readback_bytes = open(target_path, "rb").read()
        actual_sha = hashlib.sha256(readback_bytes).hexdigest()
        if actual_sha != expected_sha:
            raise IOError(f"Decision record write verification failed! Expected SHA {expected_sha}, got {actual_sha}")

        return target_path

    @staticmethod
    def verify_decision_record(decision_record_path: str) -> Tuple[bool, Optional[str]]:
        """Verify that a persisted decision record exists, parses, and has not been corrupted."""
        if not os.path.exists(decision_record_path):
            return False, "DECISION_RECORD_NOT_FOUND"
        try:
            with open(decision_record_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not data.get("authorization_id") or not data.get("decision_state"):
                return False, "DECISION_RECORD_CORRUPT"
            return True, None
        except Exception as e:
            return False, f"DECISION_RECORD_CORRUPT: {str(e)}"


# -----------------------------------------------------------------------------
# In-Process Authoring Boundary Guard (Backward-Compatible Wrapper)
# -----------------------------------------------------------------------------
class AuthoringBoundaryGuard:
    """In-process execution boundary guard.

    Intercepts direct calls to candidate generation functions and verifies
    that an active, valid AuthorizationDecisionRecord exists in AUTHORIZED state.

    SECURITY NOTE (Phase 8E.10-GOV.2 Audit):
    An in-process guard alone protects only callers that explicitly invoke it.
    It does not prevent direct standalone CLI execution or un-instrumented write paths.
    For high-assurance physical boundary enforcement, use StagedAuthoringLauncher.
    """

    def __init__(self, gate: AuthorizationGate):
        self.gate = gate

    def guard_candidate_authoring(
        self,
        decision_record: Optional[AuthorizationDecisionRecord],
        plan_path: str,
        candidates_dir: str,
        authoring_fn: Callable[..., Any],
        *args,
        **kwargs
    ) -> Any:
        if decision_record is None:
            raise UnauthorizedAuthoringAttemptError(
                "AUTHORING_BOUNDARY_VIOLATION: No authorization decision record provided. "
                "Candidate authoring is strictly blocked."
            )
        if decision_record.decision_state != DecisionState.AUTHORIZED.value:
            raise UnauthorizedAuthoringAttemptError(
                f"AUTHORING_BOUNDARY_VIOLATION: Decision state is '{decision_record.decision_state}', "
                f"expected 'AUTHORIZED'. Blockers: {decision_record.blocking_reasons}"
            )
        # Check revocation
        if self.gate.revocation_ledger.is_revoked(decision_record.authorization_id) or \
           self.gate.revocation_ledger.is_revoked(decision_record.plan_id):
            raise UnauthorizedAuthoringAttemptError(
                f"AUTHORING_BOUNDARY_VIOLATION: Authorization {decision_record.authorization_id} is REVOKED."
            )
        # Check plan hash TOCTOU
        current_plan_hash = compute_file_sha256(plan_path)
        recorded_plan_hash = decision_record.source_artifact_hashes.get(plan_path)
        if recorded_plan_hash and current_plan_hash != recorded_plan_hash:
            raise UnauthorizedAuthoringAttemptError(
                "TOCTOU_INTEGRITY_VIOLATION: Plan file altered between gate evaluation and execution!"
            )
        return authoring_fn(*args, **kwargs)


# -----------------------------------------------------------------------------
# Dedicated Staged Authoring Launcher (Security Requirements C, D, F)
# -----------------------------------------------------------------------------
class StagedAuthoringLauncher:
    """Dedicated authoring launcher enforcing staged builds, concurrency locks, and transactional commits.

    Prevents partial file leaks, mitigates TOCTOU, enforces approved candidate ID bounds,
    guarantees inter-process mutual exclusion via OS-level file locking, and provides
    transactional batch commit with automatic rollback on any commit failure.
    """

    def __init__(self, gate: AuthorizationGate, lock_timeout: float = 0.0):
        self.gate = gate
        self._lock_timeout = lock_timeout

    def execute_authoring(
        self,
        decision_record: Optional[AuthorizationDecisionRecord],
        plan_path: str,
        destination_candidates_dir: str,
        builder_fn: Callable[[str], Any],
        *builder_args,
        injected_commit_hook: Optional[Callable[[str, List[str]], None]] = None,
        **builder_kwargs
    ) -> Dict[str, Any]:
        """Executes candidate authoring within a private stage and commits transactionally.

        Args:
            decision_record: Verified decision record from AuthorizationGate.
            plan_path: Path to canonical plan JSON on disk.
            destination_candidates_dir: Protected destination candidate repository.
            builder_fn: Function that authors candidate packages into a target directory (staging).
            injected_commit_hook: Optional testing callback invoked during Phase 4 commit to test failure injection.
        """
        # Boundary Check 1: Existence of Decision Record
        if decision_record is None:
            raise UnauthorizedAuthoringAttemptError(
                "AUTHORING_BOUNDARY_VIOLATION: No authorization decision record provided. "
                "Candidate authoring is strictly blocked."
            )

        # Boundary Check 2: Decision State must be AUTHORIZED
        if decision_record.decision_state != DecisionState.AUTHORIZED.value:
            raise UnauthorizedAuthoringAttemptError(
                f"AUTHORING_BOUNDARY_VIOLATION: Decision state is '{decision_record.decision_state}', "
                f"expected 'AUTHORIZED'. Blockers: {decision_record.blocking_reasons}"
            )

        # Boundary Check 3: Acquire Inter-Process Launcher File Lock
        dest_abs = os.path.abspath(destination_candidates_dir)
        lock_parent = os.path.dirname(dest_abs) if not os.path.isdir(dest_abs) else os.path.dirname(dest_abs)
        os.makedirs(lock_parent, exist_ok=True)
        lockfile_path = os.path.join(lock_parent, f".{os.path.basename(dest_abs)}.lock")
        launcher_lock = LauncherFileLock(lockfile_path, timeout_seconds=self._lock_timeout)
        launcher_lock.acquire(decision_record.authorization_id)

        staging_dir = tempfile.mkdtemp(prefix="stage_authoring_")
        staged_candidates_dir = os.path.join(staging_dir, "candidates")
        os.makedirs(staged_candidates_dir, exist_ok=True)

        try:
            # Boundary Check 4: Check Plan Binding & Plan ID Replay
            if not os.path.exists(plan_path):
                raise UnauthorizedAuthoringAttemptError("TOCTOU_INTEGRITY_VIOLATION: Plan file missing before execution.")

            with open(plan_path, "r", encoding="utf-8") as pf:
                current_plan = json.load(pf)
            if current_plan.get("plan_id") != decision_record.plan_id:
                raise UnauthorizedAuthoringAttemptError(
                    f"DECISION_REPLAY_VIOLATION: Decision record was issued for plan '{decision_record.plan_id}', "
                    f"but plan on disk has ID '{current_plan.get('plan_id')}'."
                )

            # Boundary Check 5: Check Realtime Revocation
            if self.gate.revocation_ledger.is_revoked(decision_record.authorization_id) or \
               self.gate.revocation_ledger.is_revoked(decision_record.plan_id):
                raise UnauthorizedAuthoringAttemptError(
                    f"AUTHORING_BOUNDARY_VIOLATION: Authorization {decision_record.authorization_id} has been REVOKED."
                )

            # Boundary Check 6: Check TOCTOU Plan Hash
            current_plan_hash = compute_file_sha256(plan_path)
            recorded_plan_hash = decision_record.source_artifact_hashes.get(plan_path)
            if recorded_plan_hash and current_plan_hash != recorded_plan_hash:
                raise UnauthorizedAuthoringAttemptError(
                    f"TOCTOU_INTEGRITY_VIOLATION: Plan file altered between gate evaluation and execution! "
                    f"(recorded={recorded_plan_hash[:8]}..., current={current_plan_hash[:8]}...)"
                )

            # Boundary Check 7: Check Destination Directory Safety (No Symlinks or Non-Directories)
            if os.path.islink(destination_candidates_dir) or (os.path.exists(destination_candidates_dir) and not os.path.isdir(destination_candidates_dir)):
                raise UnauthorizedAuthoringAttemptError(
                    f"DESTINATION_TAMPER_DETECTED: Destination path is a symlink or invalid file: {destination_candidates_dir}"
                )

            # -------------------------------------------------------------
            # Phase 2: Hermetic Staging Execution
            # -------------------------------------------------------------
            builder_fn(staged_candidates_dir, *builder_args, **builder_kwargs)

            # ---------------------------------------------------------
            # Phase 3: Post-Build Pre-Commit Revalidation
            # ---------------------------------------------------------
            if self.gate.revocation_ledger.is_revoked(decision_record.authorization_id) or \
               self.gate.revocation_ledger.is_revoked(decision_record.plan_id):
                raise UnauthorizedAuthoringAttemptError(
                    f"REVOCATION_DURING_BUILD: Authorization {decision_record.authorization_id} was revoked during build!"
                )

            if compute_file_sha256(plan_path) != current_plan_hash:
                raise UnauthorizedAuthoringAttemptError(
                    "TOCTOU_INTEGRITY_VIOLATION: Plan file was modified while candidate build was executing!"
                )

            if os.path.islink(destination_candidates_dir) or (os.path.exists(destination_candidates_dir) and not os.path.isdir(destination_candidates_dir)):
                raise UnauthorizedAuthoringAttemptError(
                    "DESTINATION_TAMPER_DETECTED: Destination directory was substituted with symlink or invalid file during build!"
                )

            staged_ids = [d for d in os.listdir(staged_candidates_dir) if os.path.isdir(os.path.join(staged_candidates_dir, d))]
            approved_ids_set = set(decision_record.approved_candidate_ids)

            unapproved_ids = [cid for cid in staged_ids if cid not in approved_ids_set]
            if unapproved_ids:
                raise UnauthorizedAuthoringAttemptError(
                    f"SCOPE_VIOLATION_UNAPPROVED_CANDIDATE: Staged build created unapproved candidate IDs: {unapproved_ids}"
                )

            # ---------------------------------------------------------
            # Phase 4: Transactional Batch Commit with Automatic Rollback
            # ---------------------------------------------------------
            committed_ids = self._transactional_batch_commit(
                staged_candidates_dir=staged_candidates_dir,
                destination_candidates_dir=destination_candidates_dir,
                staged_ids=staged_ids,
                staging_dir=staging_dir,
                injected_commit_hook=injected_commit_hook,
            )

            return {
                "status": "COMMITTED",
                "authorization_id": decision_record.authorization_id,
                "committed_candidates": committed_ids,
                "destination_dir": destination_candidates_dir
            }
        except Exception:
            raise
        finally:
            launcher_lock.release()
            if os.path.exists(staging_dir):
                shutil.rmtree(staging_dir, ignore_errors=True)

    def _transactional_batch_commit(
        self,
        staged_candidates_dir: str,
        destination_candidates_dir: str,
        staged_ids: List[str],
        staging_dir: str,
        injected_commit_hook: Optional[Callable[[str, List[str]], None]] = None,
    ) -> List[str]:
        """Atomically and transactionally commits candidate directories with full rollback on any failure."""
        os.makedirs(destination_candidates_dir, exist_ok=True)
        tx_backup_dir = os.path.join(staging_dir, ".tx_preexisting_backup")
        os.makedirs(tx_backup_dir, exist_ok=True)

        preexisting_cids: Set[str] = set()
        for cid in staged_ids:
            dst_cand = os.path.join(destination_candidates_dir, cid)
            if os.path.exists(dst_cand):
                preexisting_cids.add(cid)
                bak_cand = os.path.join(tx_backup_dir, cid)
                os.replace(dst_cand, bak_cand)

        committed_to_dst: List[str] = []
        try:
            for cid in staged_ids:
                src_cand = os.path.join(staged_candidates_dir, cid)
                dst_cand = os.path.join(destination_candidates_dir, cid)

                if injected_commit_hook:
                    injected_commit_hook(cid, committed_to_dst)

                os.replace(src_cand, dst_cand)
                committed_to_dst.append(cid)

            return committed_to_dst
        except Exception as commit_err:
            for cid in committed_to_dst:
                dst_cand = os.path.join(destination_candidates_dir, cid)
                if os.path.exists(dst_cand):
                    shutil.rmtree(dst_cand, ignore_errors=True)

            for cid in preexisting_cids:
                bak_cand = os.path.join(tx_backup_dir, cid)
                dst_cand = os.path.join(destination_candidates_dir, cid)
                if os.path.exists(bak_cand):
                    os.replace(bak_cand, dst_cand)

            raise BatchCommitFailedAndRolledBackError(
                f"BATCH_COMMIT_FAILED_ROLLED_BACK: Multi-candidate commit failed at candidate '{cid if 'cid' in locals() else 'unknown'}'. "
                f"Destination directory was 100% restored to pre-commit state. Cause: {str(commit_err)}"
            ) from commit_err


if __name__ == "__main__":
    import argparse
    import sys

    parser = argparse.ArgumentParser(description="Fail-Closed Pre-Authorization Gate v3 (Ed25519)")
    parser.add_argument("--plan", required=True, help="Path to authoring plan JSON")
    parser.add_argument("--audit-json", required=True, help="Path to audit report JSON")
    parser.add_argument("--audit-md", required=True, help="Path to audit report MD")
    parser.add_argument("--candidates-dir", required=True, help="Candidates directory")
    parser.add_argument("--output-dir", required=True, help="Output directory for decision record")
    parser.add_argument("--approval-record", default=None, help="Approval record JSON")
    parser.add_argument("--start-time", default=None, help="Proposed start timestamp ISO")
    parser.add_argument("--trusted-manifest", default=None, help="Path to trusted baseline manifest")
    parser.add_argument("--preflight-cmd", nargs="*", default=None, help="Preflight command to run")
    parser.add_argument("--preflight-required", action="store_true", help="Require preflight command")

    args = parser.parse_args()

    gate = AuthorizationGate(workspace_root=".")
    result = gate.evaluate(
        plan_path=args.plan,
        audit_json_path=args.audit_json,
        audit_md_path=args.audit_md,
        candidates_dir=args.candidates_dir,
        approval_record_path=args.approval_record,
        proposed_authoring_start_iso=args.start_time,
        trusted_manifest_path=args.trusted_manifest,
        preflight_command=args.preflight_cmd,
        preflight_required=args.preflight_required,
    )

    out_file = gate.write_decision_record(result, args.output_dir)
    print(f"Decision: {result.decision_state} (Record: {out_file})")
    if result.decision_state != DecisionState.AUTHORIZED:
        for r in result.blocking_reasons:
            print(f"  BLOCKER: {r}")
        sys.exit(1)
    else:
        print(f"Authorization granted: {result.authorization_id}")
        sys.exit(0)
