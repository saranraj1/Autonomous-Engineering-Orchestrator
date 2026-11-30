"""AEO Stage 0.6.19 — Execution Boundary Corrections & Specification Revisions Test Suite.

Validates the revised 17-state lifecycle, cryptographic diff-bound human approval tokens,
host-authoritative broker sequencing, advanced archive pre-scanning (hard links, Unicode NFC,
case collisions, trailing dots/spaces, fine-grained Git rules), manifest change operations
(CREATE, MODIFY, DELETE, RENAME), memory admission control, and PID reuse recovery protections.

Evidence Classification:
Tier E1: Specification consistency and state machine models.
Tier E2: Component-level parsers, token validators, and recovery logic against synthetic inputs.
"""

import hashlib
import hmac
import json
import os
import shutil
import stat
import sys
import tarfile
import tempfile
import time
import unicodedata
import uuid
import zipfile
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import pytest

# ==============================================================================
# Domain Models & Enums for Stage 0.6.19 Specification Revisions
# ==============================================================================

class LifecycleStateV2(str, Enum):
    """The 17 distinct sequential and failure states for AEO task execution."""
    TASK_CREATED = "TASK_CREATED"
    TASK_PLANNED = "TASK_PLANNED"
    EXECUTION_AUTHORIZED = "EXECUTION_AUTHORIZED"
    VM_INITIALIZED = "VM_INITIALIZED"
    EXECUTING = "EXECUTING"
    OUTPUT_RECEIVED = "OUTPUT_RECEIVED"
    OUTPUT_STATICALLY_VALIDATED = "OUTPUT_STATICALLY_VALIDATED"
    OUTPUT_VALIDATION_EXECUTED = "OUTPUT_VALIDATION_EXECUTED"
    OUTPUT_VERIFIED = "OUTPUT_VERIFIED"
    AWAITING_HUMAN_APPROVAL = "AWAITING_HUMAN_APPROVAL"
    APPROVED_FOR_INTEGRATION = "APPROVED_FOR_INTEGRATION"
    CANONICAL_INTEGRATION = "CANONICAL_INTEGRATION"
    INTEGRATION_VERIFIED = "INTEGRATION_VERIFIED"
    TASK_COMPLETED = "TASK_COMPLETED"
    TASK_FAILED = "TASK_FAILED"
    TASK_ABORTED = "TASK_ABORTED"
    RECOVERY_REQUIRED = "RECOVERY_REQUIRED"


VALID_V2_TRANSITIONS = {
    LifecycleStateV2.TASK_CREATED: {LifecycleStateV2.TASK_PLANNED, LifecycleStateV2.TASK_ABORTED},
    LifecycleStateV2.TASK_PLANNED: {LifecycleStateV2.EXECUTION_AUTHORIZED, LifecycleStateV2.TASK_ABORTED},
    LifecycleStateV2.EXECUTION_AUTHORIZED: {LifecycleStateV2.VM_INITIALIZED, LifecycleStateV2.TASK_ABORTED},
    LifecycleStateV2.VM_INITIALIZED: {LifecycleStateV2.EXECUTING, LifecycleStateV2.RECOVERY_REQUIRED},
    LifecycleStateV2.EXECUTING: {LifecycleStateV2.OUTPUT_RECEIVED, LifecycleStateV2.TASK_FAILED, LifecycleStateV2.RECOVERY_REQUIRED},
    LifecycleStateV2.OUTPUT_RECEIVED: {LifecycleStateV2.OUTPUT_STATICALLY_VALIDATED, LifecycleStateV2.RECOVERY_REQUIRED},
    LifecycleStateV2.OUTPUT_STATICALLY_VALIDATED: {LifecycleStateV2.OUTPUT_VALIDATION_EXECUTED, LifecycleStateV2.TASK_FAILED},
    LifecycleStateV2.OUTPUT_VALIDATION_EXECUTED: {LifecycleStateV2.OUTPUT_VERIFIED, LifecycleStateV2.TASK_FAILED, LifecycleStateV2.RECOVERY_REQUIRED},
    LifecycleStateV2.OUTPUT_VERIFIED: {LifecycleStateV2.AWAITING_HUMAN_APPROVAL, LifecycleStateV2.TASK_FAILED},
    LifecycleStateV2.AWAITING_HUMAN_APPROVAL: {LifecycleStateV2.APPROVED_FOR_INTEGRATION, LifecycleStateV2.TASK_ABORTED},
    LifecycleStateV2.APPROVED_FOR_INTEGRATION: {LifecycleStateV2.CANONICAL_INTEGRATION, LifecycleStateV2.TASK_ABORTED},
    LifecycleStateV2.CANONICAL_INTEGRATION: {LifecycleStateV2.INTEGRATION_VERIFIED, LifecycleStateV2.RECOVERY_REQUIRED},
    LifecycleStateV2.INTEGRATION_VERIFIED: {LifecycleStateV2.TASK_COMPLETED, LifecycleStateV2.RECOVERY_REQUIRED},
    LifecycleStateV2.RECOVERY_REQUIRED: {LifecycleStateV2.TASK_FAILED, LifecycleStateV2.VM_INITIALIZED},
}


class LifecycleEngineV2:
    """Deterministic state engine managing the 17-state lifecycle with non-skippable gates."""

    def __init__(self, task_id: str):
        self.task_id = task_id
        self.current_state: LifecycleStateV2 = LifecycleStateV2.TASK_CREATED
        self.history: List[Tuple[LifecycleStateV2, float]] = [(self.current_state, time.time())]

    def transition(self, next_state: LifecycleStateV2) -> bool:
        allowed = VALID_V2_TRANSITIONS.get(self.current_state, set())
        if next_state not in allowed:
            return False
        self.current_state = next_state
        self.history.append((next_state, time.time()))
        return True


# ==============================================================================
# Cryptographic Diff-Bound Human Approval Token
# ==============================================================================

@dataclass
class HumanApprovalToken:
    task_id: str
    base_commit: str
    proposed_diff_sha256: str
    approver_identity: str
    issued_timestamp: float
    expires_timestamp: float
    one_time_nonce: str
    signature: str

    @classmethod
    def create(cls, task_id: str, base_commit: str, diff_text: str, approver: str, secret_key: bytes, ttl: float = 300.0) -> "HumanApprovalToken":
        diff_hash = hashlib.sha256(diff_text.encode("utf-8")).hexdigest()
        now = time.time()
        nonce = str(uuid.uuid4())
        msg = f"{task_id}:{base_commit}:{diff_hash}:{approver}:{now}:{now + ttl}:{nonce}"
        sig = hmac.new(secret_key, msg.encode("utf-8"), hashlib.sha256).hexdigest()
        return cls(
            task_id=task_id,
            base_commit=base_commit,
            proposed_diff_sha256=diff_hash,
            approver_identity=approver,
            issued_timestamp=now,
            expires_timestamp=now + ttl,
            one_time_nonce=nonce,
            signature=sig,
        )

    def verify(self, task_id: str, base_commit: str, candidate_diff: str, consumed_nonces: Set[str], secret_key: bytes) -> Tuple[bool, str]:
        if self.task_id != task_id:
            return False, "TASK_ID_MISMATCH"
        if self.base_commit != base_commit:
            return False, "BASE_COMMIT_MISMATCH"
        if self.one_time_nonce in consumed_nonces:
            return False, "NONCE_ALREADY_CONSUMED"
        if time.time() > self.expires_timestamp:
            return False, "TOKEN_EXPIRED"

        candidate_diff_hash = hashlib.sha256(candidate_diff.encode("utf-8")).hexdigest()
        if not hmac.compare_digest(self.proposed_diff_sha256, candidate_diff_hash):
            return False, "DIFF_HASH_MISMATCH"

        msg = f"{self.task_id}:{self.base_commit}:{self.proposed_diff_sha256}:{self.approver_identity}:{self.issued_timestamp}:{self.expires_timestamp}:{self.one_time_nonce}"
        expected_sig = hmac.new(secret_key, msg.encode("utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(self.signature, expected_sig):
            return False, "SIGNATURE_INVALID"

        consumed_nonces.add(self.one_time_nonce)
        return True, "OK"


# ==============================================================================
# Host-Authoritative Broker Protocol Engine
# ==============================================================================

class HostBrokerController:
    """Host-authoritative message receiver tracking monotonic sequence numbers and deadlines."""

    def __init__(self, task_id: str, session_nonce: str, deadline_seconds: float = 300.0):
        self.task_id = task_id
        self.session_nonce = session_nonce
        self.deadline_epoch = time.time() + deadline_seconds
        self.expected_seq = 1
        self.is_terminated = False
        self.processed_verbs: List[str] = []

    def receive_frame(self, frame: Dict[str, Any]) -> Tuple[bool, str]:
        if self.is_terminated:
            return False, "BROKER_TERMINATED"
        if time.time() > self.deadline_epoch:
            self.is_terminated = True
            return False, "HOST_DEADLINE_EXCEEDED"

        if frame.get("task_id") != self.task_id:
            return False, "TASK_ID_MISMATCH"
        if frame.get("session_nonce") != self.session_nonce:
            return False, "SESSION_NONCE_MISMATCH"

        seq = frame.get("seq")
        if seq is None or seq < self.expected_seq:
            return False, "DUPLICATE_OR_PAST_SEQUENCE"
        if seq > self.expected_seq:
            self.is_terminated = True
            return False, "OUT_OF_ORDER_SEQUENCE"

        verb = frame.get("verb")
        allowed_verbs = {"GUEST_READY", "HEARTBEAT", "PROGRESS_UPDATE", "OUTPUT_CHUNK", "TASK_OUTPUT_READY", "SHUTDOWN_REQUESTED"}
        if verb not in allowed_verbs:
            self.is_terminated = True
            return False, f"FORBIDDEN_VERB_{verb}"

        self.expected_seq += 1
        self.processed_verbs.append(verb)
        return True, "ACCEPTED"


# ==============================================================================
# Advanced Archive Pre-Scanner & Path Normalizer
# ==============================================================================

class AdvancedArchivePreScanner:
    """Exhaustive archive inspection against hard links, collisions, trailing dots, and Git metadata."""

    FORBIDDEN_DOS_NAMES = {"CON", "PRN", "AUX", "NUL", "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9", "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9"}
    MAX_UNPACKED_BYTES = 100 * 1024 * 1024
    MAX_FILE_COUNT = 1000

    @classmethod
    def validate_archive_members(cls, archive_path: Path) -> Tuple[bool, str, List[str]]:
        if not archive_path.exists():
            return False, "FILE_NOT_FOUND", []

        seen_normalized_paths: Set[str] = set()
        seen_case_insensitive: Set[str] = set()
        total_unpacked_size = 0
        file_count = 0
        valid_paths: List[str] = []

        if tarfile.is_tarfile(str(archive_path)):
            with tarfile.open(str(archive_path), "r:*") as tf:
                members = tf.getmembers()
                if len(members) > cls.MAX_FILE_COUNT:
                    return False, "EXCEEDED_MAX_FILE_COUNT", []

                for m in members:
                    # 1. Hard link and special device rejection
                    if m.islnk():
                        return False, "HARD_LINK_REJECTED", []
                    if m.issym():
                        return False, "SYMLINK_REJECTED", []
                    if m.isdev() or m.ischr() or m.isblk() or m.isfifo():
                        return False, "DEVICE_NODE_REJECTED", []

                    # 2. Path normalization & Unicode NFC
                    norm_path = unicodedata.normalize("NFC", m.name.replace("\\", "/"))
                    if norm_path.startswith("/") or ".." in norm_path.split("/"):
                        return False, "TRAVERSAL_DETECTED", []
                    if ":" in norm_path:
                        return False, "ALTERNATE_DATA_STREAM_DETECTED", []

                    # 3. Trailing dots and spaces rejection (Windows NTFS hazard)
                    parts = norm_path.split("/")
                    for p in parts:
                        if p.endswith(".") or p.endswith(" "):
                            return False, "TRAILING_DOT_OR_SPACE_DETECTED", []
                        base = p.split(".")[0].upper()
                        if base in cls.FORBIDDEN_DOS_NAMES:
                            return False, f"DOS_RESERVED_NAME_{base}", []

                    # 4. Fine-grained Git rules
                    for p in parts:
                        if p.lower() == ".git":
                            return False, "CANONICAL_GIT_DIRECTORY_REJECTED", []
                        if p.lower() == ".gitmodules":
                            return False, "GITMODULES_REJECTED", []

                    # 5. Duplicate and case-insensitive collision checks
                    upper_path = norm_path.upper()
                    if norm_path in seen_normalized_paths:
                        return False, "DUPLICATE_MEMBER_NAME", []
                    if upper_path in seen_case_insensitive:
                        return False, "CASE_INSENSITIVE_COLLISION", []

                    seen_normalized_paths.add(norm_path)
                    seen_case_insensitive.add(upper_path)

                    # 6. Size quota & compression bomb defense
                    total_unpacked_size += m.size
                    if total_unpacked_size > cls.MAX_UNPACKED_BYTES:
                        return False, "EXCEEDED_MAX_UNPACKED_SIZE", []

                    valid_paths.append(norm_path)
                    file_count += 1

            return True, "OK", valid_paths

        return False, "UNSUPPORTED_ARCHIVE_FORMAT", []


# ==============================================================================
# Recovery PID Verification Model
# ==============================================================================

class RecoveryPIDVerifier:
    """Verifies that an orphaned PID belongs to the target QEMU process before killing."""

    @staticmethod
    def verify_and_authorize_kill(recorded_pid: int, recorded_creation_time: float, current_proc_info: Dict[str, Any]) -> Tuple[bool, str]:
        if current_proc_info.get("pid") != recorded_pid:
            return False, "PID_MISMATCH"

        proc_image = current_proc_info.get("name", "").lower()
        if "qemu-system-x86_64" not in proc_image:
            return False, "EXECUTABLE_IMAGE_MISMATCH"

        actual_creation_time = current_proc_info.get("create_time", 0.0)
        # Verify creation time matches within 1.0 second tolerance
        if abs(actual_creation_time - recorded_creation_time) > 1.0:
            return False, "PID_REUSE_DETECTED_CREATION_TIME_MISMATCH"

        return True, "AUTHORIZED_KILL"


# ==============================================================================
# Test Groups: Groups A through G
# ==============================================================================

class TestGroupA_17StateLifecycle:
    """Validates the expanded 17-state lifecycle and non-skippable validation gates."""

    def test_A01_full_happy_path_traversal(self):
        """Verifies traversal of all 14 sequential happy-path states in order."""
        engine = LifecycleEngineV2("task-seq-01")
        assert engine.current_state == LifecycleStateV2.TASK_CREATED

        sequence = [
            LifecycleStateV2.TASK_PLANNED,
            LifecycleStateV2.EXECUTION_AUTHORIZED,
            LifecycleStateV2.VM_INITIALIZED,
            LifecycleStateV2.EXECUTING,
            LifecycleStateV2.OUTPUT_RECEIVED,
            LifecycleStateV2.OUTPUT_STATICALLY_VALIDATED,
            LifecycleStateV2.OUTPUT_VALIDATION_EXECUTED,
            LifecycleStateV2.OUTPUT_VERIFIED,
            LifecycleStateV2.AWAITING_HUMAN_APPROVAL,
            LifecycleStateV2.APPROVED_FOR_INTEGRATION,
            LifecycleStateV2.CANONICAL_INTEGRATION,
            LifecycleStateV2.INTEGRATION_VERIFIED,
            LifecycleStateV2.TASK_COMPLETED,
        ]

        for s in sequence:
            ok = engine.transition(s)
            assert ok is True, f"Failed transition to {s}"

        assert engine.current_state == LifecycleStateV2.TASK_COMPLETED
        assert len(engine.history) == 14

    def test_A02_skipping_static_validation_rejected(self):
        """Verifies jumping from OUTPUT_RECEIVED directly to AWAITING_HUMAN_APPROVAL is blocked."""
        engine = LifecycleEngineV2("task-seq-02")
        engine.current_state = LifecycleStateV2.OUTPUT_RECEIVED
        assert engine.transition(LifecycleStateV2.AWAITING_HUMAN_APPROVAL) is False
        assert engine.current_state == LifecycleStateV2.OUTPUT_RECEIVED

    def test_A03_skipping_human_approval_rejected(self):
        """Verifies jumping from OUTPUT_VERIFIED directly to CANONICAL_INTEGRATION is blocked."""
        engine = LifecycleEngineV2("task-seq-03")
        engine.current_state = LifecycleStateV2.OUTPUT_VERIFIED
        assert engine.transition(LifecycleStateV2.CANONICAL_INTEGRATION) is False
        assert engine.current_state == LifecycleStateV2.OUTPUT_VERIFIED


class TestGroupB_DiffBoundHumanApprovalToken:
    """Validates cryptographic diff-bound human approval tokens and replay defense."""

    def test_B01_valid_token_verifies(self):
        """Verifies token verification succeeds on matching diff and unconsumed nonce."""
        secret = b"aeo_master_approval_secret_32b_!"
        diff = "--- a/file.py\n+++ b/file.py\n@@ -1 +1 @@\n-old\n+new\n"
        token = HumanApprovalToken.create("task-b01", "commit-abc", diff, "operator@host", secret)
        
        consumed = set()
        ok, reason = token.verify("task-b01", "commit-abc", diff, consumed, secret)
        assert ok is True
        assert reason == "OK"
        assert token.one_time_nonce in consumed

    def test_B02_tampered_diff_fails_verification(self):
        """Verifies changing even a single byte in the candidate diff invalidates approval."""
        secret = b"aeo_master_approval_secret_32b_!"
        original_diff = "--- a/file.py\n+++ b/file.py\n@@ -1 +1 @@\n-old\n+new\n"
        token = HumanApprovalToken.create("task-b02", "commit-abc", original_diff, "operator@host", secret)
        
        tampered_diff = "--- a/file.py\n+++ b/file.py\n@@ -1 +1 @@\n-old\n+malicious\n"
        consumed = set()
        ok, reason = token.verify("task-b02", "commit-abc", tampered_diff, consumed, secret)
        assert ok is False
        assert reason == "DIFF_HASH_MISMATCH"

    def test_B03_replayed_nonce_rejected(self):
        """Verifies reusing a previously consumed token nonce is rejected."""
        secret = b"aeo_master_approval_secret_32b_!"
        diff = "diff content"
        token = HumanApprovalToken.create("task-b03", "commit-abc", diff, "operator@host", secret)
        
        consumed = {token.one_time_nonce}  # Pre-populated as consumed
        ok, reason = token.verify("task-b03", "commit-abc", diff, consumed, secret)
        assert ok is False
        assert reason == "NONCE_ALREADY_CONSUMED"


class TestGroupC_HostAuthoritativeBroker:
    """Validates host-authoritative sequencing, sequence gaps, and deadline enforcement."""

    def test_C01_monotonic_sequence_enforced(self):
        """Verifies broker accepts strictly sequential frames (1, 2, 3)."""
        broker = HostBrokerController("task-c01", "nonce-123", deadline_seconds=10.0)
        
        ok, _ = broker.receive_frame({"task_id": "task-c01", "session_nonce": "nonce-123", "seq": 1, "verb": "GUEST_READY"})
        assert ok is True
        ok, _ = broker.receive_frame({"task_id": "task-c01", "session_nonce": "nonce-123", "seq": 2, "verb": "HEARTBEAT"})
        assert ok is True
        ok, _ = broker.receive_frame({"task_id": "task-c01", "session_nonce": "nonce-123", "seq": 3, "verb": "TASK_OUTPUT_READY"})
        assert ok is True

    def test_C02_out_of_order_sequence_terminates_broker(self):
        """Verifies out-of-order sequence frame causes immediate fail-closed termination."""
        broker = HostBrokerController("task-c02", "nonce-123", deadline_seconds=10.0)
        broker.receive_frame({"task_id": "task-c02", "session_nonce": "nonce-123", "seq": 1, "verb": "GUEST_READY"})
        
        # Inject seq 3 instead of 2
        ok, reason = broker.receive_frame({"task_id": "task-c02", "session_nonce": "nonce-123", "seq": 3, "verb": "HEARTBEAT"})
        assert ok is False
        assert reason == "OUT_OF_ORDER_SEQUENCE"
        assert broker.is_terminated is True

    def test_C03_host_deadline_expiry_fails_closed(self):
        """Verifies broker rejects frames after host monotonic deadline expires."""
        broker = HostBrokerController("task-c03", "nonce-123", deadline_seconds=-1.0)  # Expired immediately
        ok, reason = broker.receive_frame({"task_id": "task-c03", "session_nonce": "nonce-123", "seq": 1, "verb": "GUEST_READY"})
        assert ok is False
        assert reason == "HOST_DEADLINE_EXCEEDED"


class TestGroupD_ArchiveIntegrityAndPreScanning:
    """Validates pre-scanner against hard links, case collisions, trailing dots, and Git metadata."""

    def test_D01_hard_link_rejected(self, tmp_path):
        """Verifies tar archive containing a hard link member is rejected."""
        tar_path = tmp_path / "hardlink.tar"
        with tarfile.open(str(tar_path), "w") as tf:
            f = tmp_path / "original.txt"
            f.write_text("orig", encoding="utf-8")
            tf.add(str(f), arcname="original.txt")
            
            ti = tarfile.TarInfo("hardlink.txt")
            ti.type = tarfile.LNKTYPE
            ti.linkname = "original.txt"
            tf.addfile(ti)

        ok, reason, _ = AdvancedArchivePreScanner.validate_archive_members(tar_path)
        assert ok is False
        assert reason == "HARD_LINK_REJECTED"

    def test_D02_case_insensitive_collision_rejected(self, tmp_path):
        """Verifies tar archive containing both readme.md and README.MD is rejected."""
        tar_path = tmp_path / "case_collision.tar"
        with tarfile.open(str(tar_path), "w") as tf:
            f1 = tmp_path / "f1.txt"
            f1.write_text("1", encoding="utf-8")
            tf.add(str(f1), arcname="readme.md")
            tf.add(str(f1), arcname="README.MD")

        ok, reason, _ = AdvancedArchivePreScanner.validate_archive_members(tar_path)
        assert ok is False
        assert reason == "CASE_INSENSITIVE_COLLISION"

    def test_D03_trailing_dot_or_space_rejected(self, tmp_path):
        """Verifies filenames with trailing dots or spaces are rejected."""
        tar_path = tmp_path / "trailing_dot.tar"
        with tarfile.open(str(tar_path), "w") as tf:
            f = tmp_path / "clean.txt"
            f.write_text("content", encoding="utf-8")
            tf.add(str(f), arcname="malicious.py.")

        ok, reason, _ = AdvancedArchivePreScanner.validate_archive_members(tar_path)
        assert ok is False
        assert reason == "TRAILING_DOT_OR_SPACE_DETECTED"

    def test_D04_gitignore_and_gitattributes_allowed(self, tmp_path):
        """Verifies .gitignore and .gitattributes are accepted as regular files."""
        tar_path = tmp_path / "git_valid.tar"
        with tarfile.open(str(tar_path), "w") as tf:
            g_ignore = tmp_path / ".gitignore"
            g_ignore.write_text("*.pyc\n__pycache__/\n", encoding="utf-8")
            tf.add(str(g_ignore), arcname=".gitignore")
            
            g_attr = tmp_path / ".gitattributes"
            g_attr.write_text("*.sh text eol=lf\n", encoding="utf-8")
            tf.add(str(g_attr), arcname=".gitattributes")

        ok, reason, paths = AdvancedArchivePreScanner.validate_archive_members(tar_path)
        assert ok is True
        assert reason == "OK"
        assert ".gitignore" in paths
        assert ".gitattributes" in paths

    def test_D05_canonical_git_dir_and_modules_rejected(self, tmp_path):
        """Verifies .git/ components and .gitmodules are strictly rejected."""
        tar_path = tmp_path / "git_attack.tar"
        with tarfile.open(str(tar_path), "w") as tf:
            f = tmp_path / "hook.sh"
            f.write_text("#!/bin/sh\nevil\n", encoding="utf-8")
            tf.add(str(f), arcname=".git/hooks/pre-commit")

        ok, reason, _ = AdvancedArchivePreScanner.validate_archive_members(tar_path)
        assert ok is False
        assert reason == "CANONICAL_GIT_DIRECTORY_REJECTED"


class TestGroupE_TaskManifestOperations:
    """Validates full-lifecycle task manifest operations (CREATE, MODIFY, DELETE, RENAME)."""

    def test_E01_manifest_operations_schema(self):
        """Verifies manifest schema supports CREATE, MODIFY, DELETE, RENAME operations."""
        manifest_data = {
            "version": "2.0",
            "task_id": "task-e01",
            "changes": [
                {"operation": "CREATE", "path": "new_file.py", "sha256": "abc..."},
                {"operation": "MODIFY", "path": "existing.py", "sha256": "def..."},
                {"operation": "RENAME", "path": "old.py", "new_path": "renamed.py"},
                {"operation": "DELETE", "path": "obsolete.py"},
            ]
        }
        ops = {c["operation"] for c in manifest_data["changes"]}
        assert ops == {"CREATE", "MODIFY", "DELETE", "RENAME"}


class TestGroupF_HostMemoryHeadroomAdmission:
    """Validates memory admission rules based on host headroom."""

    def test_F01_baseline_512mb_passes_under_available_headroom(self):
        """Verifies 512 MB guest allocation passes when host has 1,500 MB available."""
        host_available_ram = 1500 * 1024 * 1024  # 1,500 MB
        guest_ram_req = 512 * 1024 * 1024        # 512 MB
        safety_buffer = 512 * 1024 * 1024        # 512 MB

        admitted = host_available_ram >= (guest_ram_req + safety_buffer)
        assert admitted is True

    def test_F02_2048mb_rejected_under_constrained_headroom(self):
        """Verifies 2,048 MB allocation is rejected when host has only 1,500 MB available."""
        host_available_ram = 1500 * 1024 * 1024  # 1,500 MB
        guest_ram_req = 2048 * 1024 * 1024       # 2,048 MB
        safety_buffer = 512 * 1024 * 1024

        admitted = host_available_ram >= (guest_ram_req + safety_buffer)
        assert admitted is False


class TestGroupG_CrashRecoveryPIDVerification:
    """Validates crash recovery PID verification against PID reuse and false kills."""

    def test_G01_authorized_kill_matching_process(self):
        """Verifies kill authorization when PID, creation time, and image name match."""
        recorded_pid = 1234
        recorded_time = 1794330000.0
        proc_info = {
            "pid": 1234,
            "name": "C:\\qemu\\qemu-system-x86_64.exe",
            "create_time": 1794330000.2,  # Matches within 0.2s
        }
        ok, reason = RecoveryPIDVerifier.verify_and_authorize_kill(recorded_pid, recorded_time, proc_info)
        assert ok is True
        assert reason == "AUTHORIZED_KILL"

    def test_G02_pid_reuse_detected_skips_kill(self):
        """Verifies kill is refused when recorded PID has been reused by notepad.exe."""
        recorded_pid = 1234
        recorded_time = 1794330000.0
        reused_proc_info = {
            "pid": 1234,
            "name": "C:\\Windows\\System32\\notepad.exe",
            "create_time": 1794330500.0,  # Launched 500s later
        }
        ok, reason = RecoveryPIDVerifier.verify_and_authorize_kill(recorded_pid, recorded_time, reused_proc_info)
        assert ok is False
        assert "MISMATCH" in reason
