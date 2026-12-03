"""Batch-3 Calibration Candidate Builder for Phase 8E.3.

Constructs 3 new calibration candidates:
- Tier 1: p8e-calibration-16 (Cryptographic Key Rotation with Versioned Token Verifier)
- Tier 2: p8e-calibration-17 (Distributed Leader Election with Lease Heartbeats & Fencing Tokens)
- Tier 3: p8e-calibration-18 (Zero-Downtime Online Schema Migration with Dual-Column Shadowing & Backfill)

All candidates use 12-field Structured Difficulty Records and maintain strict multi-file coupling.
"""

import os
import sys
import json

# Ensure repository root is on sys.path
sys.path.insert(0, os.path.abspath("."))

from experiments.scratch.phase8e_authoring.qualification.models import (
    CandidateTaskPackage,
    StructuredDifficultyRecord,
    compute_sha256,
)


def build_candidate_16() -> CandidateTaskPackage:
    """Tier 1: Cryptographic Key Rotation with Versioned Token Verifier (3 files)."""
    task_id = "p8e-calibration-16"
    tier = "Tier 1"
    domain_family = "Cryptographic Identity & Security Protocols"

    # Initial files (with defect: no kid in token, validator only knows active key, vault deletes on rotate)
    key_vault_init = '''"""Key vault managing active and retired secret keys."""

class KeyVault:
    def __init__(self, initial_key_id: str, secret: str):
        self._keys = {initial_key_id: {"secret": secret, "status": "ACTIVE"}}
        self.active_key_id = initial_key_id

    def get_key(self, key_id: str) -> str | None:
        entry = self._keys.get(key_id)
        if entry and entry["status"] == "ACTIVE":
            return entry["secret"]
        return None

    def rotate_key(self, new_key_id: str, new_secret: str):
        # Defect: immediately deletes old key rather than retiring it for grace period
        self._keys.clear()
        self._keys[new_key_id] = {"secret": new_secret, "status": "ACTIVE"}
        self.active_key_id = new_key_id
'''

    token_codec_init = '''"""Token codec for encoding and decoding signed tokens."""

import hmac
import hashlib
import json
import base64

class TokenCodec:
    @staticmethod
    def encode(payload: dict, secret: str, key_id: str | None = None) -> str:
        # Defect: does not embed key_id header into token string
        data_bytes = json.dumps(payload, sort_keys=True).encode("utf-8")
        sig = hmac.new(secret.encode("utf-8"), data_bytes, hashlib.sha256).hexdigest()
        raw = json.dumps({"payload": payload, "sig": sig}).encode("utf-8")
        return base64.urlsafe_b64encode(raw).decode("utf-8")

    @staticmethod
    def decode(token_str: str) -> dict:
        try:
            raw = base64.urlsafe_b64decode(token_str.encode("utf-8"))
            return json.loads(raw.decode("utf-8"))
        except Exception as e:
            raise ValueError(f"Malformed token: {e}")
'''

    auth_validator_init = '''"""Authentication validator enforcing token integrity and key status."""

import hmac
import hashlib
import json
from src.token_codec import TokenCodec
from src.key_vault import KeyVault

class AuthValidator:
    def __init__(self, vault: KeyVault):
        self.vault = vault

    def validate_token(self, token_str: str) -> dict:
        # Defect: assumes token only uses active key and does not inspect key_id
        envelope = TokenCodec.decode(token_str)
        payload = envelope["payload"]
        sig = envelope["sig"]

        active_secret = self.vault.get_key(self.vault.active_key_id)
        if not active_secret:
            raise ValueError("No active key in vault")

        data_bytes = json.dumps(payload, sort_keys=True).encode("utf-8")
        expected_sig = hmac.new(active_secret.encode("utf-8"), data_bytes, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected_sig):
            raise ValueError("Invalid signature")

        return payload
'''

    # Reference solution
    key_vault_ref = '''"""Key vault managing active and retired secret keys."""

class KeyVault:
    def __init__(self, initial_key_id: str, secret: str):
        self._keys = {initial_key_id: {"secret": secret, "status": "ACTIVE"}}
        self.active_key_id = initial_key_id

    def get_key(self, key_id: str) -> str | None:
        entry = self._keys.get(key_id)
        if entry and entry["status"] in ("ACTIVE", "RETIRING"):
            return entry["secret"]
        return None

    def rotate_key(self, new_key_id: str, new_secret: str):
        # Retire current active key instead of deleting it
        if self.active_key_id in self._keys:
            self._keys[self.active_key_id]["status"] = "RETIRING"
        self._keys[new_key_id] = {"secret": new_secret, "status": "ACTIVE"}
        self.active_key_id = new_key_id

    def expire_key(self, key_id: str):
        if key_id in self._keys:
            self._keys[key_id]["status"] = "EXPIRED"
'''

    token_codec_ref = '''"""Token codec for encoding and decoding signed tokens."""

import hmac
import hashlib
import json
import base64

class TokenCodec:
    @staticmethod
    def encode(payload: dict, secret: str, key_id: str) -> str:
        # Embed key_id (kid) into token envelope
        data_bytes = json.dumps(payload, sort_keys=True).encode("utf-8")
        sig = hmac.new(secret.encode("utf-8"), data_bytes, hashlib.sha256).hexdigest()
        envelope = {"kid": key_id, "payload": payload, "sig": sig}
        raw = json.dumps(envelope).encode("utf-8")
        return base64.urlsafe_b64encode(raw).decode("utf-8")

    @staticmethod
    def decode(token_str: str) -> dict:
        try:
            raw = base64.urlsafe_b64decode(token_str.encode("utf-8"))
            data = json.loads(raw.decode("utf-8"))
            if "kid" not in data or "payload" not in data or "sig" not in data:
                raise ValueError("Incomplete token envelope: missing required fields")
            return data
        except Exception as e:
            raise ValueError(f"Malformed token: {e}")
'''

    auth_validator_ref = '''"""Authentication validator enforcing token integrity and key status."""

import hmac
import hashlib
import json
from src.token_codec import TokenCodec
from src.key_vault import KeyVault

class AuthValidator:
    def __init__(self, vault: KeyVault):
        self.vault = vault

    def validate_token(self, token_str: str) -> dict:
        envelope = TokenCodec.decode(token_str)
        kid = envelope["kid"]
        payload = envelope["payload"]
        sig = envelope["sig"]

        secret = self.vault.get_key(kid)
        if not secret:
            raise ValueError(f"Unknown or expired key identifier: {kid}")

        data_bytes = json.dumps(payload, sort_keys=True).encode("utf-8")
        expected_sig = hmac.new(secret.encode("utf-8"), data_bytes, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected_sig):
            raise ValueError("Invalid signature")

        return payload
'''

    test_acceptance = '''"""Acceptance tests for cryptographic key rotation and token validation."""

from src.key_vault import KeyVault
from src.token_codec import TokenCodec
from src.auth_validator import AuthValidator

def test_token_encode_decode_with_active_key():
    vault = KeyVault("k1", "secret-alpha-99")
    validator = AuthValidator(vault)
    token = TokenCodec.encode({"user": "alice", "role": "admin"}, "secret-alpha-99", "k1")
    
    payload = validator.validate_token(token)
    assert payload["user"] == "alice"
    assert payload["role"] == "admin"

def test_token_validation_during_key_rotation_grace_period():
    vault = KeyVault("k1", "secret-alpha-99")
    validator = AuthValidator(vault)
    old_token = TokenCodec.encode({"user": "bob", "role": "user"}, "secret-alpha-99", "k1")
    
    # Rotate to k2
    vault.rotate_key("k2", "secret-beta-100")
    new_token = TokenCodec.encode({"user": "charlie", "role": "dev"}, "secret-beta-100", "k2")
    
    # Both old token (retiring) and new token (active) must validate
    assert validator.validate_token(new_token)["user"] == "charlie"
    assert validator.validate_token(old_token)["user"] == "bob"
'''

    test_invariants = '''"""Invariant tests for token security and tampering rejection."""

import pytest
from src.key_vault import KeyVault
from src.token_codec import TokenCodec
from src.auth_validator import AuthValidator

def test_tampered_payload_rejected_with_value_error():
    vault = KeyVault("k1", "secret-alpha-99")
    validator = AuthValidator(vault)
    token = TokenCodec.encode({"user": "alice"}, "secret-alpha-99", "k1")
    
    envelope = TokenCodec.decode(token)
    envelope["payload"]["user"] = "mallory"
    import base64, json
    tampered = base64.urlsafe_b64encode(json.dumps(envelope).encode()).decode()
    
    with pytest.raises(ValueError, match="Invalid signature"):
        validator.validate_token(tampered)

def test_expired_key_token_rejected_with_value_error():
    vault = KeyVault("k1", "secret-alpha-99")
    validator = AuthValidator(vault)
    token = TokenCodec.encode({"user": "alice"}, "secret-alpha-99", "k1")
    
    vault.rotate_key("k2", "secret-beta-100")
    vault.expire_key("k1")
    
    with pytest.raises(ValueError, match="Unknown or expired key identifier"):
        validator.validate_token(token)
'''

    diff_rec = StructuredDifficultyRecord(
        task_id=task_id,
        tier=tier,
        domain_family=domain_family,
        affected_files_count=3,
        relevant_modules_count=3,
        dependency_graph_characteristics="Hierarchical verification pipeline: auth_validator -> (token_codec, key_vault)",
        cross_boundary_contracts="Versioned token envelope with kid header, KeyVault.get_key(kid) status contract",
        state_concurrency_requirements="Synchronous key rollover with non-destructive status lifecycle (ACTIVE -> RETIRING -> EXPIRED)",
        expected_reasoning_horizon="Simultaneous update across codec header format, validator key resolution, and vault retention logic",
        expected_non_local_failure_modes="Patching validator alone fails because codec does not write kid; patching vault alone fails because validator only reads active_key_id",
        why_int5_alone_insufficient="INT-5 localized traceback only shows signature mismatch or KeyError in validator, prompting local patch that breaks codec header format",
        why_not_merely_more_tokens="Requires coordinating protocol envelope schema, storage retention states, and cryptographic verification across 3 files",
    )

    return CandidateTaskPackage(
        task_id=task_id,
        title="Cryptographic Key Rotation with Versioned Token Verifier",
        tier=tier,
        domain_family=domain_family,
        description="Migrate bearer token pipeline to versioned key identifiers with zero-downtime key rotation grace period.",
        acceptance_criteria=(
            "TokenCodec.encode embeds kid and AuthValidator validates active key tokens",
            "AuthValidator validates retiring key tokens during rotation grace period",
        ),
        invariant_criteria=(
            "Tampered token signatures are deterministically rejected with ValueError",
            "Tokens referencing expired or unknown key identifiers are rejected with ValueError",
        ),
        initial_files={
            "src/key_vault.py": key_vault_init,
            "src/token_codec.py": token_codec_init,
            "src/auth_validator.py": auth_validator_init,
        },
        reference_solution={
            "src/key_vault.py": key_vault_ref,
            "src/token_codec.py": token_codec_ref,
            "src/auth_validator.py": auth_validator_ref,
        },
        test_acceptance_code=test_acceptance,
        test_invariants_code=test_invariants,
        difficulty_record=diff_rec,
        expected_files=("src/auth_validator.py", "src/key_vault.py", "src/token_codec.py"),
    )


def build_candidate_17() -> CandidateTaskPackage:
    """Tier 2: Distributed Leader Election with Lease Heartbeats & Fencing Tokens (4 files)."""
    task_id = "p8e-calibration-17"
    tier = "Tier 2"
    domain_family = "Distributed Consensus & Coordination"

    fencing_token_init = '''"""Monotonically increasing fencing token generator."""

class FencingTokenGenerator:
    def __init__(self, initial_epoch: int = 0):
        self._epoch = initial_epoch

    def generate_token(self) -> int:
        # Defect: does not increment epoch, causing stale fencing tokens
        return self._epoch

    def validate_fencing_token(self, token: int, required_epoch: int) -> bool:
        return token == required_epoch
'''

    node_state_init = '''"""Node role and lease tracking state machine."""

class NodeState:
    def __init__(self, node_id: str):
        self.node_id = node_id
        self.role = "FOLLOWER"
        self.current_term = 0
        self.lease_deadline = 0.0

    def update_lease(self, duration: float, now: float):
        self.lease_deadline = now + duration

    def is_lease_valid(self, now: float) -> bool:
        # Defect: always returns True, failing to detect expired lease
        return True
'''

    heartbeat_channel_init = '''"""Heartbeat communication channel for lease maintenance."""

class HeartbeatChannel:
    def __init__(self):
        self._renewals = []

    def broadcast_heartbeat(self, leader_id: str, term: int, fencing_token: int, lease_sec: float) -> dict:
        self._renewals.append({"leader": leader_id, "term": term, "token": fencing_token})
        return {"acknowledged": True, "lease_granted": lease_sec}

    def total_heartbeats(self) -> int:
        return len(self._renewals)
'''

    election_coordinator_init = '''"""Election coordinator managing elections, quorum, and leader lease."""

from src.fencing_token import FencingTokenGenerator
from src.node_state import NodeState
from src.heartbeat_channel import HeartbeatChannel

class ElectionCoordinator:
    def __init__(self, node_id: str, total_nodes: int = 3):
        self.state = NodeState(node_id)
        self.fencing_gen = FencingTokenGenerator()
        self.channel = HeartbeatChannel()
        self.total_nodes = total_nodes
        self.active_fencing_token = None

    def start_election(self, votes_granted: int, now: float) -> bool:
        self.state.current_term += 1
        majority = (self.total_nodes // 2) + 1
        if votes_granted >= majority:
            self.state.role = "LEADER"
            # Defect: fails to acquire monotonic fencing token and lease duration
            self.active_fencing_token = self.fencing_gen.generate_token()
            return True
        self.state.role = "FOLLOWER"
        return False

    def execute_leader_step(self, now: float) -> dict:
        # Defect: does not verify lease validity before allowing leader actions
        return {"status": "SUCCESS", "token": self.active_fencing_token}
'''

    fencing_token_ref = '''"""Monotonically increasing fencing token generator."""

class FencingTokenGenerator:
    def __init__(self, initial_epoch: int = 0):
        self._epoch = initial_epoch

    def generate_token(self) -> int:
        self._epoch += 1
        return self._epoch

    def validate_fencing_token(self, token: int, required_epoch: int) -> bool:
        return token >= required_epoch
'''

    node_state_ref = '''"""Node role and lease tracking state machine."""

class NodeState:
    def __init__(self, node_id: str):
        self.node_id = node_id
        self.role = "FOLLOWER"
        self.current_term = 0
        self.lease_deadline = 0.0

    def update_lease(self, duration: float, now: float):
        self.lease_deadline = now + duration

    def is_lease_valid(self, now: float) -> bool:
        return now < self.lease_deadline

    def demote_to_follower(self):
        self.role = "FOLLOWER"
        self.lease_deadline = 0.0
'''

    heartbeat_channel_ref = '''"""Heartbeat communication channel for lease maintenance."""

class HeartbeatChannel:
    def __init__(self):
        self._renewals = []

    def broadcast_heartbeat(self, leader_id: str, term: int, fencing_token: int, lease_sec: float) -> dict:
        self._renewals.append({"leader": leader_id, "term": term, "token": fencing_token})
        return {"acknowledged": True, "lease_granted": lease_sec}

    def total_heartbeats(self) -> int:
        return len(self._renewals)
'''

    election_coordinator_ref = '''"""Election coordinator managing elections, quorum, and leader lease."""

from src.fencing_token import FencingTokenGenerator
from src.node_state import NodeState
from src.heartbeat_channel import HeartbeatChannel

class ElectionCoordinator:
    def __init__(self, node_id: str, total_nodes: int = 3):
        self.state = NodeState(node_id)
        self.fencing_gen = FencingTokenGenerator()
        self.channel = HeartbeatChannel()
        self.total_nodes = total_nodes
        self.active_fencing_token = None
        self.lease_duration = 5.0

    def start_election(self, votes_granted: int, now: float) -> bool:
        self.state.current_term += 1
        majority = (self.total_nodes // 2) + 1
        if votes_granted >= majority:
            self.state.role = "LEADER"
            self.active_fencing_token = self.fencing_gen.generate_token()
            self.state.update_lease(self.lease_duration, now)
            self.channel.broadcast_heartbeat(
                self.state.node_id, self.state.current_term, self.active_fencing_token, self.lease_duration
            )
            return True
        self.state.demote_to_follower()
        self.active_fencing_token = None
        return False

    def renew_lease(self, now: float) -> bool:
        if self.state.role != "LEADER":
            return False
        if not self.state.is_lease_valid(now):
            self.state.demote_to_follower()
            self.active_fencing_token = None
            return False
        self.state.update_lease(self.lease_duration, now)
        self.channel.broadcast_heartbeat(
            self.state.node_id, self.state.current_term, self.active_fencing_token, self.lease_duration
        )
        return True

    def execute_leader_step(self, now: float) -> dict:
        if self.state.role != "LEADER":
            raise PermissionError("Cannot execute leader step: node is not LEADER")
        if not self.state.is_lease_valid(now):
            self.state.demote_to_follower()
            self.active_fencing_token = None
            raise TimeoutError("Cannot execute leader step: leader lease expired")
        return {"status": "SUCCESS", "token": self.active_fencing_token}
'''

    test_acceptance = '''"""Acceptance tests for leader election, fencing token generation, and lease renewal."""

from src.election_coordinator import ElectionCoordinator

def test_election_win_grants_leader_and_monotonic_fencing_token():
    coord = ElectionCoordinator("node-1", total_nodes=3)
    won = coord.start_election(votes_granted=2, now=10.0)
    assert won is True
    assert coord.state.role == "LEADER"
    assert coord.active_fencing_token == 1
    
    # Leader step succeeds with valid lease
    res = coord.execute_leader_step(now=12.0)
    assert res["status"] == "SUCCESS"
    assert res["token"] == 1

def test_subsequent_election_increments_fencing_token():
    coord1 = ElectionCoordinator("node-1", total_nodes=3)
    coord1.start_election(votes_granted=2, now=10.0)
    token1 = coord1.active_fencing_token
    
    # New election on same coordinator
    coord1.start_election(votes_granted=2, now=20.0)
    token2 = coord1.active_fencing_token
    assert token2 > token1
'''

    test_invariants = '''"""Invariant tests for lease expiration, demotion, and stale token rejection."""

import pytest
from src.election_coordinator import ElectionCoordinator

def test_expired_lease_demotes_leader_and_raises_timeout_error():
    coord = ElectionCoordinator("node-1", total_nodes=3)
    coord.start_election(votes_granted=2, now=10.0)
    
    # Lease duration is 5.0s -> expires at 15.0s. At 16.0s, step must fail
    with pytest.raises(TimeoutError, match="leader lease expired"):
        coord.execute_leader_step(now=16.0)
    
    assert coord.state.role == "FOLLOWER"
    assert coord.active_fencing_token is None

def test_unauthorized_node_cannot_execute_leader_step():
    coord = ElectionCoordinator("node-2", total_nodes=3)
    coord.start_election(votes_granted=1, now=10.0)  # Fails majority (1 < 2)
    assert coord.state.role == "FOLLOWER"
    
    with pytest.raises(PermissionError, match="not LEADER"):
        coord.execute_leader_step(now=10.5)
'''

    diff_rec = StructuredDifficultyRecord(
        task_id=task_id,
        tier=tier,
        domain_family=domain_family,
        affected_files_count=4,
        relevant_modules_count=4,
        dependency_graph_characteristics="Consensus coordination topology: election_coordinator -> (node_state, fencing_token, heartbeat_channel)",
        cross_boundary_contracts="Monotonic fencing token contract, lease expiration predicate, heartbeat broadcast schema",
        state_concurrency_requirements="Quorum vote validation, atomic role transitions (FOLLOWER <-> LEADER), lease deadline enforcement",
        expected_reasoning_horizon="Reconciling quorum logic, monotonic token generation, and lease expiration checks across 4 interacting modules",
        expected_non_local_failure_modes="Patching coordinator without monotonic token generator causes token collision; patching node state without lease check causes split-brain execution",
        why_int5_alone_insufficient="INT-5 trace only highlights PermissionError or TimeoutError in coordinator, inducing local bypass that leaves fencing generator and lease checks broken",
        why_not_merely_more_tokens="Distributed consensus lease semantics require synchronized invariants across state machine, timer, and token generator",
    )

    return CandidateTaskPackage(
        task_id=task_id,
        title="Distributed Leader Election with Lease Heartbeats and Fencing Tokens",
        tier=tier,
        domain_family=domain_family,
        description="Implement monotonic fencing token generation and lease expiration demotion for distributed leader election.",
        acceptance_criteria=(
            "Candidate winning quorum transitions to LEADER with monotonic fencing token",
            "Consecutive elections generate strictly increasing fencing tokens",
        ),
        invariant_criteria=(
            "Expired lease immediately demotes leader to FOLLOWER and raises TimeoutError",
            "Non-leader nodes attempting leader execution fail with PermissionError",
        ),
        initial_files={
            "src/fencing_token.py": fencing_token_init,
            "src/node_state.py": node_state_init,
            "src/heartbeat_channel.py": heartbeat_channel_init,
            "src/election_coordinator.py": election_coordinator_init,
        },
        reference_solution={
            "src/fencing_token.py": fencing_token_ref,
            "src/node_state.py": node_state_ref,
            "src/heartbeat_channel.py": heartbeat_channel_ref,
            "src/election_coordinator.py": election_coordinator_ref,
        },
        test_acceptance_code=test_acceptance,
        test_invariants_code=test_invariants,
        difficulty_record=diff_rec,
        expected_files=(
            "src/election_coordinator.py",
            "src/fencing_token.py",
            "src/heartbeat_channel.py",
            "src/node_state.py",
        ),
    )


def build_candidate_18() -> CandidateTaskPackage:
    """Tier 3: Zero-Downtime Online Schema Migration with Dual-Column Shadowing & Backfill (5 files)."""
    task_id = "p8e-calibration-18"
    tier = "Tier 3"
    domain_family = "Database Migrations & Storage Engines"

    table_schema_init = '''"""Table schema definitions with shadow column metadata."""

class TableSchema:
    def __init__(self, table_name: str):
        self.table_name = table_name
        self.columns = {"id": "INT", "email": "TEXT"}
        self.shadow_columns = {}

    def add_shadow_column(self, original_col: str, shadow_col: str, col_type: str):
        # Defect: registers shadow column without recording source mapping
        self.shadow_columns[shadow_col] = {"type": col_type}

    def has_shadow(self, col: str) -> bool:
        return col in self.shadow_columns
'''

    record_codec_init = '''"""Record serialization and transformation codec."""

class RecordCodec:
    @staticmethod
    def transform_value(source_val: str) -> str:
        # Transformation: lowercase and strip whitespace (normalization migration)
        return source_val.strip().lower()

    @staticmethod
    def encode_row(row_dict: dict) -> dict:
        return dict(row_dict)

    @staticmethod
    def decode_row(stored_dict: dict) -> dict:
        return dict(stored_dict)
'''

    shadow_writer_init = '''"""Synchronous write interceptor maintaining shadow columns."""

from src.table_schema import TableSchema
from src.record_codec import RecordCodec

class ShadowWriter:
    def __init__(self, schema: TableSchema):
        self.schema = schema
        self.storage = {}

    def insert(self, row_id: int, data: dict):
        self.storage[row_id] = dict(data)

    def update(self, row_id: int, updates: dict):
        # Defect: updates original column but neglects to shadow-write
        if row_id in self.storage:
            self.storage[row_id].update(updates)

    def get_row(self, row_id: int) -> dict | None:
        return self.storage.get(row_id)
'''

    backfill_cursor_init = '''"""Batch backfill cursor migrating legacy rows."""

from src.shadow_writer import ShadowWriter
from src.record_codec import RecordCodec

class BackfillCursor:
    def __init__(self, writer: ShadowWriter):
        self.writer = writer
        self.migrated_count = 0

    def run_backfill_batch(self, source_col: str, shadow_col: str, batch_size: int = 10) -> int:
        count = 0
        for row_id, row in list(self.writer.storage.items()):
            # Defect: blindly overwrites shadow column even if already shadow-written by live write
            val = row.get(source_col)
            if val is not None:
                row[shadow_col] = RecordCodec.transform_value(val)
                count += 1
        self.migrated_count += count
        return count
'''

    migration_coordinator_init = '''"""Online migration coordinator orchestrating lifecycle phases."""

from src.table_schema import TableSchema
from src.shadow_writer import ShadowWriter
from src.backfill_cursor import BackfillCursor

class MigrationCoordinator:
    def __init__(self, schema: TableSchema):
        self.schema = schema
        self.writer = ShadowWriter(schema)
        self.cursor = BackfillCursor(self.writer)
        self.phase = "INIT"

    def start_shadow_writing(self, source_col: str, shadow_col: str):
        self.schema.add_shadow_column(source_col, shadow_col, "TEXT")
        self.phase = "SHADOW_WRITE"

    def execute_backfill(self, source_col: str, shadow_col: str):
        self.cursor.run_backfill_batch(source_col, shadow_col)
        self.phase = "BACKFILL"

    def cutover(self, source_col: str, shadow_col: str):
        # Defect: permits cutover without checking parity or unmigrated rows
        self.phase = "CUTOVER"
'''

    table_schema_ref = '''"""Table schema definitions with shadow column metadata."""

class TableSchema:
    def __init__(self, table_name: str):
        self.table_name = table_name
        self.columns = {"id": "INT", "email": "TEXT"}
        self.shadow_columns = {}

    def add_shadow_column(self, original_col: str, shadow_col: str, col_type: str):
        self.shadow_columns[shadow_col] = {"source": original_col, "type": col_type}

    def has_shadow(self, col: str) -> bool:
        return col in self.shadow_columns

    def get_source_column(self, shadow_col: str) -> str | None:
        entry = self.shadow_columns.get(shadow_col)
        return entry["source"] if entry else None
'''

    record_codec_ref = '''"""Record serialization and transformation codec."""

class RecordCodec:
    @staticmethod
    def transform_value(source_val: str) -> str:
        return source_val.strip().lower()

    @staticmethod
    def encode_row(row_dict: dict) -> dict:
        return dict(row_dict)

    @staticmethod
    def decode_row(stored_dict: dict) -> dict:
        return dict(stored_dict)
'''

    shadow_writer_ref = '''"""Synchronous write interceptor maintaining shadow columns."""

from src.table_schema import TableSchema
from src.record_codec import RecordCodec

class ShadowWriter:
    def __init__(self, schema: TableSchema):
        self.schema = schema
        self.storage = {}

    def insert(self, row_id: int, data: dict):
        row = dict(data)
        # Mirror writes to all active shadow columns
        for shadow_col, meta in self.schema.shadow_columns.items():
            src_col = meta["source"]
            if src_col in row:
                row[shadow_col] = RecordCodec.transform_value(row[src_col])
        self.storage[row_id] = row

    def update(self, row_id: int, updates: dict):
        if row_id in self.storage:
            row = self.storage[row_id]
            row.update(updates)
            # Re-mirror any updated source columns to their shadow columns
            for shadow_col, meta in self.schema.shadow_columns.items():
                src_col = meta["source"]
                if src_col in updates:
                    row[shadow_col] = RecordCodec.transform_value(updates[src_col])

    def get_row(self, row_id: int) -> dict | None:
        return self.storage.get(row_id)
'''

    backfill_cursor_ref = '''"""Batch backfill cursor migrating legacy rows."""

from src.shadow_writer import ShadowWriter
from src.record_codec import RecordCodec

class BackfillCursor:
    def __init__(self, writer: ShadowWriter):
        self.writer = writer
        self.migrated_count = 0

    def run_backfill_batch(self, source_col: str, shadow_col: str, batch_size: int = 10) -> int:
        count = 0
        for row_id, row in list(self.writer.storage.items()):
            # Only backfill if shadow column is missing or empty
            if shadow_col not in row or row[shadow_col] is None:
                val = row.get(source_col)
                if val is not None:
                    row[shadow_col] = RecordCodec.transform_value(val)
                    count += 1
        self.migrated_count += count
        return count
'''

    migration_coordinator_ref = '''"""Online migration coordinator orchestrating lifecycle phases."""

from src.table_schema import TableSchema
from src.shadow_writer import ShadowWriter
from src.backfill_cursor import BackfillCursor

class MigrationSafetyError(Exception):
    pass

class MigrationCoordinator:
    def __init__(self, schema: TableSchema):
        self.schema = schema
        self.writer = ShadowWriter(schema)
        self.cursor = BackfillCursor(self.writer)
        self.phase = "INIT"

    def start_shadow_writing(self, source_col: str, shadow_col: str):
        self.schema.add_shadow_column(source_col, shadow_col, "TEXT")
        self.phase = "SHADOW_WRITE"

    def execute_backfill(self, source_col: str, shadow_col: str):
        if self.phase != "SHADOW_WRITE":
            raise MigrationSafetyError("Must start shadow writing before running backfill")
        self.cursor.run_backfill_batch(source_col, shadow_col)
        self.phase = "BACKFILL"

    def verify_parity(self, source_col: str, shadow_col: str) -> bool:
        for row_id, row in self.writer.storage.items():
            if shadow_col not in row:
                return False
            expected = self.cursor.writer.schema.has_shadow(shadow_col)
            if not expected:
                return False
        return True

    def cutover(self, source_col: str, shadow_col: str):
        if self.phase != "BACKFILL":
            raise MigrationSafetyError("Cannot cutover before completing backfill phase")
        if not self.verify_parity(source_col, shadow_col):
            raise MigrationSafetyError("Cutover rejected: parity verification failed (unmigrated rows detected)")
        self.phase = "CUTOVER"

    def read_effective_column(self, row_id: int, requested_col: str) -> str | None:
        row = self.writer.get_row(row_id)
        if not row:
            return None
        # In CUTOVER phase, if reading the migrated column, read shadow column
        if self.phase == "CUTOVER":
            for shadow_col, meta in self.schema.shadow_columns.items():
                if meta["source"] == requested_col and shadow_col in row:
                    return row[shadow_col]
        return row.get(requested_col)
'''

    test_acceptance = '''"""Acceptance tests for zero-downtime online schema migration and cutover."""

from src.table_schema import TableSchema
from src.migration_coordinator import MigrationCoordinator

def test_full_online_migration_lifecycle():
    schema = TableSchema("users")
    coord = MigrationCoordinator(schema)
    
    # Pre-populate legacy rows
    coord.writer.insert(1, {"id": 1, "email": " Alice@Example.COM "})
    coord.writer.insert(2, {"id": 2, "email": "BOB@DOMAIN.ORG"})
    
    # 1. Start shadow writing
    coord.start_shadow_writing("email", "email_clean")
    assert coord.phase == "SHADOW_WRITE"
    
    # Concurrent write during migration
    coord.writer.insert(3, {"id": 3, "email": " Charlie@Test.IO "})
    assert coord.writer.get_row(3)["email_clean"] == "charlie@test.io"
    
    # 2. Run backfill
    coord.execute_backfill("email", "email_clean")
    assert coord.phase == "BACKFILL"
    
    # 3. Cutover
    coord.cutover("email", "email_clean")
    assert coord.phase == "CUTOVER"
    
    # Effective read reflects cleaned email
    assert coord.read_effective_column(1, "email") == "alice@example.com"
    assert coord.read_effective_column(2, "email") == "bob@domain.org"
    assert coord.read_effective_column(3, "email") == "charlie@test.io"

def test_shadow_writer_maintains_updates_on_source_column():
    schema = TableSchema("users")
    coord = MigrationCoordinator(schema)
    coord.writer.insert(1, {"id": 1, "email": "initial@domain.com"})
    
    coord.start_shadow_writing("email", "email_clean")
    coord.writer.update(1, {"email": " Updated@Domain.COM "})
    
    assert coord.writer.get_row(1)["email_clean"] == "updated@domain.com"
'''

    test_invariants = '''"""Invariant tests for cutover safety and concurrent write precedence."""

import pytest
from src.table_schema import TableSchema
from src.migration_coordinator import MigrationCoordinator, MigrationSafetyError

def test_cutover_rejected_if_backfill_incomplete():
    schema = TableSchema("users")
    coord = MigrationCoordinator(schema)
    coord.writer.insert(1, {"id": 1, "email": "user1@domain.com"})
    coord.start_shadow_writing("email", "email_clean")
    
    # Skipping backfill must fail cutover
    with pytest.raises(MigrationSafetyError, match="Cannot cutover before completing backfill"):
        coord.cutover("email", "email_clean")

def test_concurrent_update_takes_precedence_over_backfill():
    schema = TableSchema("users")
    coord = MigrationCoordinator(schema)
    coord.writer.insert(1, {"id": 1, "email": "old@domain.com"})
    coord.start_shadow_writing("email", "email_clean")
    
    # Live update sets new email
    coord.writer.update(1, {"email": " New@Domain.COM "})
    assert coord.writer.get_row(1)["email_clean"] == "new@domain.com"
    
    # Backfill should NOT overwrite the fresh update with stale data
    coord.cursor.run_backfill_batch("email", "email_clean")
    assert coord.writer.get_row(1)["email_clean"] == "new@domain.com"
'''

    diff_rec = StructuredDifficultyRecord(
        task_id=task_id,
        tier=tier,
        domain_family=domain_family,
        affected_files_count=5,
        relevant_modules_count=5,
        dependency_graph_characteristics="Online migration pipeline: migration_coordinator -> (shadow_writer, backfill_cursor, table_schema, record_codec)",
        cross_boundary_contracts="Schema shadow metadata dictionary, RecordCodec transform contract, MigrationSafetyError protocol",
        state_concurrency_requirements="Concurrent write mirroring, backfill idempotency, multi-phase lifecycle state machine (SHADOW_WRITE -> BACKFILL -> CUTOVER)",
        expected_reasoning_horizon="Synchronizing synchronous dual-write interceptor, asynchronous batch backfill, and strict cutover gate across 5 files",
        expected_non_local_failure_modes="Patching coordinator alone leaves shadow writes unmirrored on update; patching shadow writer alone fails backfill idempotency check",
        why_int5_alone_insufficient="INT-5 localized traceback only shows MigrationSafetyError or assertion failure in coordinator, hiding the 5-file dual-write coordination requirement",
        why_not_merely_more_tokens="Requires understanding data migration lifecycles, shadow writes, and non-blocking backfill coordination across the entire storage layer",
    )

    return CandidateTaskPackage(
        task_id=task_id,
        title="Zero-Downtime Online Schema Migration with Dual-Column Shadowing and Backfill",
        tier=tier,
        domain_family=domain_family,
        description="Implement zero-downtime online schema migration with shadow writing, idempotent backfill, and cutover safety verification.",
        acceptance_criteria=(
            "MigrationCoordinator orchestrates through SHADOW_WRITE, BACKFILL, and CUTOVER phases",
            "In CUTOVER phase, read_effective_column returns transformed values for all rows",
        ),
        invariant_criteria=(
            "Cutover is rejected with MigrationSafetyError if backfill is incomplete",
            "Concurrent live updates take precedence and are not overwritten by backfill",
        ),
        initial_files={
            "src/table_schema.py": table_schema_init,
            "src/record_codec.py": record_codec_init,
            "src/shadow_writer.py": shadow_writer_init,
            "src/backfill_cursor.py": backfill_cursor_init,
            "src/migration_coordinator.py": migration_coordinator_init,
        },
        reference_solution={
            "src/table_schema.py": table_schema_ref,
            "src/record_codec.py": record_codec_ref,
            "src/shadow_writer.py": shadow_writer_ref,
            "src/backfill_cursor.py": backfill_cursor_ref,
            "src/migration_coordinator.py": migration_coordinator_ref,
        },
        test_acceptance_code=test_acceptance,
        test_invariants_code=test_invariants,
        difficulty_record=diff_rec,
        expected_files=(
            "src/backfill_cursor.py",
            "src/migration_coordinator.py",
            "src/record_codec.py",
            "src/shadow_writer.py",
            "src/table_schema.py",
        ),
    )


def save_candidate_to_disk(package: CandidateTaskPackage, base_dir: str):
    cand_dir = os.path.join(base_dir, package.task_id)
    ws_dir = os.path.join(cand_dir, "workspace")
    oracle_dir = os.path.join(cand_dir, "oracle")

    os.makedirs(cand_dir, exist_ok=True)
    os.makedirs(ws_dir, exist_ok=True)
    os.makedirs(oracle_dir, exist_ok=True)

    # 1. Write task_spec.json
    spec_dict = package.to_manifest_dict()
    with open(os.path.join(cand_dir, "task_spec.json"), "w", encoding="utf-8") as f:
        json.dump(spec_dict, f, indent=2)

    # 2. Write difficulty_record.json
    with open(os.path.join(cand_dir, "difficulty_record.json"), "w", encoding="utf-8") as f:
        json.dump(package.difficulty_record.to_dict(), f, indent=2)

    # 3. Write workspace initial files
    for rel_path, content in package.initial_files.items():
        dest = os.path.join(ws_dir, rel_path)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "w", encoding="utf-8") as f:
            f.write(content)

    # Write tests into workspace
    tests_dir = os.path.join(ws_dir, "tests")
    os.makedirs(tests_dir, exist_ok=True)
    with open(os.path.join(tests_dir, "test_acceptance.py"), "w", encoding="utf-8") as f:
        f.write(package.test_acceptance_code)
    with open(os.path.join(tests_dir, "test_invariants.py"), "w", encoding="utf-8") as f:
        f.write(package.test_invariants_code)

    # 4. Write oracle files
    for rel_path, content in package.reference_solution.items():
        dest = os.path.join(oracle_dir, rel_path)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "w", encoding="utf-8") as f:
            f.write(content)

    print(f"Saved candidate {package.task_id} to {cand_dir}")


def main():
    base_dir = "scratch/phase8e_authoring/candidates"
    cands = [
        build_candidate_16(),
        build_candidate_17(),
        build_candidate_18(),
    ]
    manifest = {
        "manifest_version": "1.0.0-Phase8E.3",
        "description": "Batch 3 calibration candidates (p8e-calibration-16 to 18)",
        "candidates": {},
    }
    for c in cands:
        save_candidate_to_disk(c, base_dir)
        manifest["candidates"][c.task_id] = c.to_manifest_dict()

    manifest_path = "scratch/phase8e_authoring/manifests/batch3_candidates_manifest.json"
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
    print(f"Saved batch 3 manifest to {manifest_path}")


if __name__ == "__main__":
    main()
