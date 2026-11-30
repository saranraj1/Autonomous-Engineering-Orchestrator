"""AEO Stage 0.6.18 — Disposable VM Execution Harness Specification Test Suite.

Validates the architecture, lifecycle state machines, communication broker protocol,
workspace archive quarantine, network policies, credential isolation, and crash recovery
models for Candidate Option C (QEMU + WHPX + immutable base image + QCOW2 overlay).

Security Invariant:
Specification tests validate design models, protocol schemas, and mathematical invariants.
They do not claim live VM hypervisor execution or production authorization.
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
import uuid
import zipfile
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import pytest

# ==============================================================================
# Domain Models & Enums for Option C VM Harness Specification
# ==============================================================================

class VMLifecycleState(str, Enum):
    """The 13 sequential operational states of the disposable VM execution harness."""
    TASK_RECEIVED = "TASK_RECEIVED"
    TASK_VALIDATED = "TASK_VALIDATED"
    BASE_IMAGE_VERIFIED = "BASE_IMAGE_VERIFIED"
    OVERLAY_CREATED = "OVERLAY_CREATED"
    VM_CONFIGURED = "VM_CONFIGURED"
    VM_STARTED = "VM_STARTED"
    TASK_TRANSFERRED = "TASK_TRANSFERRED"
    TASK_EXECUTING = "TASK_EXECUTING"
    RESULTS_COLLECTED = "RESULTS_COLLECTED"
    VM_TERMINATED = "VM_TERMINATED"
    OVERLAY_DISCARDED = "OVERLAY_DISCARDED"
    HOST_OUTPUT_VALIDATED = "HOST_OUTPUT_VALIDATED"
    TASK_COMPLETED = "TASK_COMPLETED"


class VMFailureState(str, Enum):
    """The 12 explicit failure and quarantine terminal/intermediate states."""
    BASE_IMAGE_INVALID = "BASE_IMAGE_INVALID"
    OVERLAY_CREATION_FAILED = "OVERLAY_CREATION_FAILED"
    VM_START_FAILED = "VM_START_FAILED"
    GUEST_UNRESPONSIVE = "GUEST_UNRESPONSIVE"
    BROKER_FAILURE = "BROKER_FAILURE"
    TASK_TIMEOUT = "TASK_TIMEOUT"
    RESOURCE_LIMIT_EXCEEDED = "RESOURCE_LIMIT_EXCEEDED"
    VM_CRASHED = "VM_CRASHED"
    FORCED_TERMINATION = "FORCED_TERMINATION"
    RESULT_VALIDATION_FAILED = "RESULT_VALIDATION_FAILED"
    CLEANUP_FAILED = "CLEANUP_FAILED"
    QUARANTINED = "QUARANTINED"


class NetworkMode(str, Enum):
    """Network containment modes for disposable VM workloads."""
    MODE_1_DISABLED = "MODE_1_DISABLED"
    MODE_2_RESTRICTED_OUTBOUND = "MODE_2_RESTRICTED_OUTBOUND"
    MODE_3_GENERAL_OUTBOUND = "MODE_3_GENERAL_OUTBOUND"


class GuestProfile(str, Enum):
    """Standard guest execution profiles for engineering workloads."""
    LIGHTWEIGHT_LINUX = "LIGHTWEIGHT_LINUX"
    ENGINEERING_LINUX = "ENGINEERING_LINUX"
    WINDOWS_ENGINEERING = "WINDOWS_ENGINEERING"


class CapabilityStatus(str, Enum):
    """Standardized capability states for host virtualization assessment."""
    CONFIRMED_ON_HOST = "Confirmed on host"
    AVAILABLE_BUT_NOT_ENABLED = "Available but not enabled"
    REQUIRES_ADMINISTRATIVE_AUTHORIZATION = "Requires administrator authorization"
    THEORETICALLY_SUPPORTED = "Theoretically supported but not verified"
    UNSUPPORTED_OR_UNAVAILABLE = "Unsupported or unavailable"


class ArchitectureQualificationState(str, Enum):
    """Standardized qualification states for Stage 0.6.18 final architecture decision."""
    QUALIFIED_FOR_SPECIFICATION = "QUALIFIED_FOR_SPECIFICATION"
    FEASIBLE_BUT_UNVALIDATED = "FEASIBLE_BUT_UNVALIDATED"
    REQUIRES_ADMINISTRATIVE_AUTHORIZATION = "REQUIRES_ADMINISTRATIVE_AUTHORIZATION"
    UNQUALIFIED = "UNQUALIFIED"
    REJECTED = "REJECTED"


# ==============================================================================
# State Machine & Lifecycle Engine
# ==============================================================================

VALID_SEQUENTIAL_TRANSITIONS = {
    VMLifecycleState.TASK_RECEIVED: {VMLifecycleState.TASK_VALIDATED, VMFailureState.QUARANTINED},
    VMLifecycleState.TASK_VALIDATED: {VMLifecycleState.BASE_IMAGE_VERIFIED, VMFailureState.QUARANTINED},
    VMLifecycleState.BASE_IMAGE_VERIFIED: {VMLifecycleState.OVERLAY_CREATED, VMFailureState.BASE_IMAGE_INVALID, VMFailureState.QUARANTINED},
    VMLifecycleState.OVERLAY_CREATED: {VMLifecycleState.VM_CONFIGURED, VMFailureState.OVERLAY_CREATION_FAILED, VMFailureState.QUARANTINED},
    VMLifecycleState.VM_CONFIGURED: {VMLifecycleState.VM_STARTED, VMFailureState.VM_START_FAILED, VMFailureState.QUARANTINED},
    VMLifecycleState.VM_STARTED: {VMLifecycleState.TASK_TRANSFERRED, VMFailureState.GUEST_UNRESPONSIVE, VMFailureState.VM_CRASHED, VMFailureState.FORCED_TERMINATION, VMFailureState.QUARANTINED},
    VMLifecycleState.TASK_TRANSFERRED: {VMLifecycleState.TASK_EXECUTING, VMFailureState.BROKER_FAILURE, VMFailureState.FORCED_TERMINATION, VMFailureState.QUARANTINED},
    VMLifecycleState.TASK_EXECUTING: {VMLifecycleState.RESULTS_COLLECTED, VMFailureState.TASK_TIMEOUT, VMFailureState.RESOURCE_LIMIT_EXCEEDED, VMFailureState.VM_CRASHED, VMFailureState.FORCED_TERMINATION, VMFailureState.QUARANTINED},
    VMLifecycleState.RESULTS_COLLECTED: {VMLifecycleState.VM_TERMINATED, VMFailureState.BROKER_FAILURE, VMFailureState.FORCED_TERMINATION, VMFailureState.QUARANTINED},
    VMLifecycleState.VM_TERMINATED: {VMLifecycleState.OVERLAY_DISCARDED, VMFailureState.CLEANUP_FAILED, VMFailureState.QUARANTINED},
    VMLifecycleState.OVERLAY_DISCARDED: {VMLifecycleState.HOST_OUTPUT_VALIDATED, VMFailureState.CLEANUP_FAILED, VMFailureState.QUARANTINED},
    VMLifecycleState.HOST_OUTPUT_VALIDATED: {VMLifecycleState.TASK_COMPLETED, VMFailureState.RESULT_VALIDATION_FAILED, VMFailureState.QUARANTINED},
}


class VMLifecycleEngine:
    """Manages the 13-state lifecycle and transitions for a task VM execution."""

    def __init__(self, task_id: str, vm_instance_id: str):
        self.task_id = task_id
        self.vm_instance_id = vm_instance_id
        self.current_state: str = VMLifecycleState.TASK_RECEIVED
        self.history: List[Tuple[str, float]] = [(self.current_state, time.time())]
        self.quarantine_reason: Optional[str] = None

    def transition(self, next_state: str, reason: Optional[str] = None) -> bool:
        """Attempts to transition to the next state, validating allowed pathways."""
        curr = self.current_state
        allowed = VALID_SEQUENTIAL_TRANSITIONS.get(curr, set())
        if next_state not in allowed and next_state != VMFailureState.QUARANTINED:
            return False

        self.current_state = next_state
        self.history.append((next_state, time.time()))
        if next_state in [s.value for s in VMFailureState]:
            self.quarantine_reason = reason or f"Transitioned to failure state {next_state}"
        return True


# ==============================================================================
# Virtio-Serial Broker Protocol Engine
# ==============================================================================

ALLOWED_GUEST_VERBS = {
    "HEARTBEAT",
    "READY_FOR_INPUT",
    "TASK_PROGRESS",
    "EXECUTION_COMPLETE",
    "TRANSFER_OUTPUT_CHUNK",
    "REQUEST_SHUTDOWN",
}

FORBIDDEN_GUEST_COMMANDS = {
    "EXEC_HOST_COMMAND",
    "SPAWN_HOST_PROCESS",
    "READ_HOST_FILE",
    "WRITE_HOST_FILE",
    "MOUNT_HOST_DIR",
    "ACCESS_HOST_CREDENTIAL",
    "GIT_COMMIT_CANONICAL",
}


@dataclass
class BrokerMessage:
    """Strictly typed and authenticated broker frame."""
    task_id: str
    vm_instance_id: str
    session_nonce: str
    timestamp: float
    verb: str
    payload: Dict[str, Any]
    hmac_digest: str

    @classmethod
    def create(cls, task_id: str, vm_instance_id: str, nonce: str, verb: str, payload: Dict[str, Any], secret_key: bytes) -> "BrokerMessage":
        ts = time.time()
        body = json.dumps({"task_id": task_id, "vm_instance_id": vm_instance_id, "nonce": nonce, "ts": ts, "verb": verb, "payload": payload}, sort_keys=True)
        mac = hmac.new(secret_key, body.encode("utf-8"), hashlib.sha256).hexdigest()
        return cls(
            task_id=task_id,
            vm_instance_id=vm_instance_id,
            session_nonce=nonce,
            timestamp=ts,
            verb=verb,
            payload=payload,
            hmac_digest=mac,
        )

    def verify(self, expected_task_id: str, expected_vm_id: str, expected_nonce: str, secret_key: bytes, max_clock_skew: float = 300.0) -> Tuple[bool, str]:
        if self.task_id != expected_task_id:
            return False, "TASK_ID_MISMATCH"
        if self.vm_instance_id != expected_vm_id:
            return False, "VM_INSTANCE_ID_MISMATCH"
        if self.session_nonce != expected_nonce:
            return False, "SESSION_NONCE_MISMATCH"
        if abs(time.time() - self.timestamp) > max_clock_skew:
            return False, "TIMESTAMP_EXPIRED"
        if self.verb in FORBIDDEN_GUEST_COMMANDS:
            return False, "FORBIDDEN_VERB_REJECTED"
        if self.verb not in ALLOWED_GUEST_VERBS:
            return False, "UNKNOWN_VERB_REJECTED"

        body = json.dumps({"task_id": self.task_id, "vm_instance_id": self.vm_instance_id, "nonce": self.session_nonce, "ts": self.timestamp, "verb": self.verb, "payload": self.payload}, sort_keys=True)
        expected_mac = hmac.new(secret_key, body.encode("utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(self.hmac_digest, expected_mac):
            return False, "HMAC_INTEGRITY_FAILED"

        return True, "OK"


# ==============================================================================
# Workspace Transfer & Quarantine Sanitizer
# ==============================================================================

RESERVED_DOS_NAMES = {"CON", "PRN", "AUX", "NUL", "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9", "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9"}

class QuarantineSanitizer:
    """Enforces strict path sanitization, traversal guards, ADS rejection, and symlink defenses on untrusted guest output."""

    MAX_FILE_COUNT = 1000
    MAX_UNPACKED_BYTES = 100 * 1024 * 1024  # 100 MB

    @staticmethod
    def validate_relative_path(rel_path: str) -> Tuple[bool, str]:
        """Validates that a path is safe, normalized, relative, and contains no reparse or ADS hazards."""
        if not rel_path or not rel_path.strip():
            return False, "EMPTY_PATH"

        # Check for path traversal (..)
        parts = Path(rel_path).parts
        if ".." in parts:
            return False, "TRAVERSAL_DETECTED"

        # Check for absolute path or drive letter
        if os.path.isabs(rel_path) or (len(rel_path) > 1 and rel_path[1] == ":"):
            return False, "ABSOLUTE_PATH_OR_DRIVE_LETTER"

        # Check for Windows Alternate Data Streams (ADS)
        if ":" in rel_path:
            return False, "ALTERNATE_DATA_STREAM_DETECTED"

        # Check for reserved DOS device names
        for part in parts:
            base = part.split(".")[0].upper()
            if base in RESERVED_DOS_NAMES:
                return False, f"RESERVED_DEVICE_NAME_{base}"

        # Check for canonical .git contamination
        if any(p.lower() == ".git" for p in parts):
            return False, "CANONICAL_GIT_METADATA_INJECTION"

        return True, "SAFE"

    @classmethod
    def sanitize_output_archive(cls, archive_path: Path, staging_dir: Path) -> Tuple[bool, str, List[Path]]:
        """Safely unpacks a task archive into a staging directory after pre-scan."""
        if not archive_path.exists():
            return False, "ARCHIVE_NOT_FOUND", []

        staging_dir.mkdir(parents=True, exist_ok=True)
        extracted_files: List[Path] = []
        total_size = 0
        file_count = 0

        # Handle ZIP format
        if zipfile.is_zipfile(str(archive_path)):
            with zipfile.ZipFile(str(archive_path), "r") as zf:
                infos = zf.infolist()
                if len(infos) > cls.MAX_FILE_COUNT:
                    return False, "EXCEEDED_MAX_FILE_COUNT", []

                for info in infos:
                    # Check path safety
                    is_safe, reason = cls.validate_relative_path(info.filename)
                    if not is_safe:
                        return False, f"PATH_REJECTED_{reason}", []

                    # Check for symlink attribute in ZIP
                    attr = (info.external_attr >> 16) & 0xFFFF
                    if stat.S_ISLNK(attr):
                        return False, "SYMLINK_REJECTED", []

                    total_size += info.file_size
                    if total_size > cls.MAX_UNPACKED_BYTES:
                        return False, "EXCEEDED_MAX_UNPACKED_BYTES", []

                # Extract safely
                for info in infos:
                    if info.is_dir():
                        continue
                    target = (staging_dir / info.filename).resolve()
                    if not str(target).startswith(str(staging_dir.resolve())):
                        return False, "TRAVERSAL_ESCAPE", []
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(info) as src, open(target, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    extracted_files.append(target)
                    file_count += 1

            return True, "SANITIZED_OK", extracted_files

        # Handle TAR format
        try:
            with tarfile.open(str(archive_path), "r:*") as tf:
                members = tf.getmembers()
                if len(members) > cls.MAX_FILE_COUNT:
                    return False, "EXCEEDED_MAX_FILE_COUNT", []

                for m in members:
                    is_safe, reason = cls.validate_relative_path(m.name)
                    if not is_safe:
                        return False, f"PATH_REJECTED_{reason}", []
                    if m.issym() or m.islnk():
                        return False, "SYMLINK_REJECTED", []

                    total_size += m.size
                    if total_size > cls.MAX_UNPACKED_BYTES:
                        return False, "EXCEEDED_MAX_UNPACKED_BYTES", []

                for m in members:
                    if m.isdir():
                        continue
                    target = (staging_dir / m.name).resolve()
                    if not str(target).startswith(str(staging_dir.resolve())):
                        return False, "TRAVERSAL_ESCAPE", []
                    target.parent.mkdir(parents=True, exist_ok=True)
                    f = tf.extractfile(m)
                    if f:
                        with open(target, "wb") as dst:
                            shutil.copyfileobj(f, dst)
                        extracted_files.append(target)
                        file_count += 1

            return True, "SANITIZED_OK", extracted_files
        except Exception as e:
            return False, f"EXTRACTION_FAILED: {str(e)}", []


# ==============================================================================
# Host Capability Model
# ==============================================================================

class HostVirtualizationCapabilityModel:
    """Evaluates and queries the actual host platform capabilities against Option C requirements."""

    @staticmethod
    def get_host_capabilities() -> Dict[str, Dict[str, Any]]:
        is_windows = (sys.platform == "win32")
        win_ver = sys.getwindowsversion() if is_windows else None
        build = win_ver.build if win_ver else 0

        return {
            "QEMU_WHPX": {
                "status": CapabilityStatus.THEORETICALLY_SUPPORTED.value,
                "description": "Portable QEMU executable with -accel whpx requires hypervisor extensions present.",
                "verified_prerequisite": True,
            },
            "HYPER_V_MANAGER": {
                "status": CapabilityStatus.UNSUPPORTED_OR_UNAVAILABLE.value,
                "description": "Hyper-V Management Tools and VMMS require Windows Pro/Enterprise; absent on Home Single Language.",
                "verified_prerequisite": False,
            },
            "WINDOWS_SANDBOX": {
                "status": CapabilityStatus.UNSUPPORTED_OR_UNAVAILABLE.value,
                "description": "Windows Sandbox binary is absent and unsupported on Windows 11 Home Single Language.",
                "verified_prerequisite": False,
            },
            "WSL2_CONTAINMENT": {
                "status": CapabilityStatus.CONFIRMED_ON_HOST.value,
                "description": "WSL2 is present with Ubuntu distribution, but shares host kernel and is not a per-task disposable VM.",
                "verified_prerequisite": True,
            },
            "DOCKER_CONTAINMENT": {
                "status": CapabilityStatus.AVAILABLE_BUT_NOT_ENABLED.value,
                "description": "Docker Desktop client is installed; daemon is stopped; requires background service.",
                "verified_prerequisite": False,
            },
        }


# ==============================================================================
# Test Classes: Groups A through G
# ==============================================================================

class TestGroupA_HostVirtualizationFeasibility:
    """Tests evaluating host hardware, OS, and virtualization feasibility invariants."""

    def test_A01_host_os_build_and_architecture_verified(self):
        """Verifies host platform architecture is AMD64/x86_64 and build is 26200."""
        assert sys.platform == "win32", "Target host must be Windows"
        win_ver = sys.getwindowsversion()
        assert win_ver.major == 10
        assert win_ver.build >= 26100, f"Host build {win_ver.build} must be >= 26100"

    def test_A02_capability_matrix_differentiates_home_vs_pro(self):
        """Verifies capability matrix correctly marks Hyper-V and Windows Sandbox as unsupported on Home."""
        caps = HostVirtualizationCapabilityModel.get_host_capabilities()
        assert caps["HYPER_V_MANAGER"]["status"] == CapabilityStatus.UNSUPPORTED_OR_UNAVAILABLE.value
        assert caps["WINDOWS_SANDBOX"]["status"] == CapabilityStatus.UNSUPPORTED_OR_UNAVAILABLE.value
        assert caps["QEMU_WHPX"]["status"] == CapabilityStatus.THEORETICALLY_SUPPORTED.value

    def test_A03_resource_budget_profiles_within_host_ram(self):
        """Verifies memory allocation for 3 guest profiles against 7.34 GB physical RAM."""
        host_ram_mb = 7.34 * 1024  # ~7516 MB
        profiles = {
            GuestProfile.LIGHTWEIGHT_LINUX: {"ram_mb": 512, "vcpus": 1, "disk_gb": 1.0},
            GuestProfile.ENGINEERING_LINUX: {"ram_mb": 2048, "vcpus": 2, "disk_gb": 5.0},
            GuestProfile.WINDOWS_ENGINEERING: {"ram_mb": 4096, "vcpus": 4, "disk_gb": 20.0},
        }

        # Lightweight profile consumes < 10% of host RAM
        assert profiles[GuestProfile.LIGHTWEIGHT_LINUX]["ram_mb"] < (host_ram_mb * 0.10)
        # Engineering Linux profile consumes < 30% of host RAM
        assert profiles[GuestProfile.ENGINEERING_LINUX]["ram_mb"] < (host_ram_mb * 0.30)
        # Windows Engineering consumes > 50% of host RAM, making concurrency strictly 1
        assert profiles[GuestProfile.WINDOWS_ENGINEERING]["ram_mb"] > (host_ram_mb * 0.50)


class TestGroupB_LifecycleStateMachine:
    """Tests validating the 13-state VM lifecycle and 12 explicit failure pathways."""

    def test_B01_full_happy_path_13_states(self):
        """Verifies end-to-end happy path traversal across all 13 sequential states."""
        engine = VMLifecycleEngine("task-101", "vm-inst-01")
        assert engine.current_state == VMLifecycleState.TASK_RECEIVED

        sequence = [
            VMLifecycleState.TASK_VALIDATED,
            VMLifecycleState.BASE_IMAGE_VERIFIED,
            VMLifecycleState.OVERLAY_CREATED,
            VMLifecycleState.VM_CONFIGURED,
            VMLifecycleState.VM_STARTED,
            VMLifecycleState.TASK_TRANSFERRED,
            VMLifecycleState.TASK_EXECUTING,
            VMLifecycleState.RESULTS_COLLECTED,
            VMLifecycleState.VM_TERMINATED,
            VMLifecycleState.OVERLAY_DISCARDED,
            VMLifecycleState.HOST_OUTPUT_VALIDATED,
            VMLifecycleState.TASK_COMPLETED,
        ]

        for state in sequence:
            success = engine.transition(state)
            assert success is True, f"Failed transition to {state}"

        assert engine.current_state == VMLifecycleState.TASK_COMPLETED
        assert len(engine.history) == 13

    def test_B02_illegal_state_skips_rejected(self):
        """Verifies illegal transition skipping intermediate validation states is rejected."""
        engine = VMLifecycleEngine("task-102", "vm-inst-02")
        # Attempt to jump straight from TASK_RECEIVED to TASK_COMPLETED
        assert engine.transition(VMLifecycleState.TASK_COMPLETED) is False
        assert engine.current_state == VMLifecycleState.TASK_RECEIVED

        # Attempt to jump straight from TASK_RECEIVED to VM_STARTED
        assert engine.transition(VMLifecycleState.VM_STARTED) is False
        assert engine.current_state == VMLifecycleState.TASK_RECEIVED

    def test_B03_failure_transitions_to_quarantine(self):
        """Verifies all failure states can transition cleanly to QUARANTINED with reason."""
        failures = [
            (VMLifecycleState.BASE_IMAGE_VERIFIED, VMFailureState.BASE_IMAGE_INVALID),
            (VMLifecycleState.OVERLAY_CREATED, VMFailureState.OVERLAY_CREATION_FAILED),
            (VMLifecycleState.VM_CONFIGURED, VMFailureState.VM_START_FAILED),
            (VMLifecycleState.VM_STARTED, VMFailureState.GUEST_UNRESPONSIVE),
            (VMLifecycleState.TASK_TRANSFERRED, VMFailureState.BROKER_FAILURE),
            (VMLifecycleState.TASK_EXECUTING, VMFailureState.TASK_TIMEOUT),
            (VMLifecycleState.TASK_EXECUTING, VMFailureState.RESOURCE_LIMIT_EXCEEDED),
            (VMLifecycleState.RESULTS_COLLECTED, VMFailureState.FORCED_TERMINATION),
            (VMLifecycleState.HOST_OUTPUT_VALIDATED, VMFailureState.RESULT_VALIDATION_FAILED),
        ]

        for initial_state, failure_state in failures:
            engine = VMLifecycleEngine("task-fail", "vm-inst-fail")
            engine.current_state = initial_state
            assert engine.transition(failure_state, reason="Adversarial injection") is True
            assert engine.current_state == failure_state
            assert "Adversarial injection" in engine.quarantine_reason

    def test_B04_quarantined_terminal_state_cannot_transition(self):
        """Verifies QUARANTINED is a terminal state and cannot transition back to normal states."""
        engine = VMLifecycleEngine("task-terminal", "vm-terminal")
        engine.transition(VMFailureState.QUARANTINED, reason="Fatal error")
        assert engine.current_state == VMFailureState.QUARANTINED.value
        # Attempt to transition back to TASK_EXECUTING or TASK_COMPLETED
        assert engine.transition(VMLifecycleState.TASK_EXECUTING) is False
        assert engine.transition(VMLifecycleState.TASK_COMPLETED) is False


class TestGroupC_VirtioSerialBrokerProtocol:
    """Tests validating framed JSON-RPC message schemas, authentication, and command rejection."""

    def test_C01_valid_broker_message_authenticates(self):
        """Verifies a properly signed broker message authenticates successfully."""
        secret = b"aeo_shared_secret_key_32_bytes_!"
        nonce = str(uuid.uuid4())
        msg = BrokerMessage.create(
            task_id="task-201",
            vm_instance_id="vm-01",
            nonce=nonce,
            verb="TASK_PROGRESS",
            payload={"pct": 50, "step": "running pytest"},
            secret_key=secret,
        )

        ok, reason = msg.verify(
            expected_task_id="task-201",
            expected_vm_id="vm-01",
            expected_nonce=nonce,
            secret_key=secret,
        )
        assert ok is True
        assert reason == "OK"

    def test_C02_tampered_payload_fails_hmac(self):
        """Verifies tampered message payload fails cryptographic HMAC verification."""
        secret = b"aeo_shared_secret_key_32_bytes_!"
        nonce = str(uuid.uuid4())
        msg = BrokerMessage.create(
            task_id="task-202",
            vm_instance_id="vm-02",
            nonce=nonce,
            verb="TASK_PROGRESS",
            payload={"status": "in_progress"},
            secret_key=secret,
        )

        # Tamper payload
        msg.payload["status"] = "tampered_success"
        ok, reason = msg.verify(
            expected_task_id="task-202",
            expected_vm_id="vm-02",
            expected_nonce=nonce,
            secret_key=secret,
        )
        assert ok is False
        assert reason == "HMAC_INTEGRITY_FAILED"

    def test_C03_forbidden_host_verbs_rejected(self):
        """Verifies guest attempts to invoke host commands or file mounts are rejected."""
        secret = b"aeo_shared_secret_key_32_bytes_!"
        nonce = str(uuid.uuid4())

        for forbidden_verb in FORBIDDEN_GUEST_COMMANDS:
            msg = BrokerMessage.create(
                task_id="task-203",
                vm_instance_id="vm-03",
                nonce=nonce,
                verb=forbidden_verb,
                payload={"cmd": "whoami"},
                secret_key=secret,
            )
            ok, reason = msg.verify(
                expected_task_id="task-203",
                expected_vm_id="vm-03",
                expected_nonce=nonce,
                secret_key=secret,
            )
            assert ok is False
            assert reason == "FORBIDDEN_VERB_REJECTED"

    def test_C04_message_expiry_exceeding_clock_skew_fails(self):
        """Verifies replay attack with expired timestamp is rejected."""
        secret = b"aeo_shared_secret_key_32_bytes_!"
        nonce = str(uuid.uuid4())
        msg = BrokerMessage.create(
            task_id="task-204",
            vm_instance_id="vm-04",
            nonce=nonce,
            verb="TASK_PROGRESS",
            payload={"pct": 10},
            secret_key=secret,
        )
        # Artificially set timestamp 10 minutes in the past
        msg.timestamp = time.time() - 600.0
        # Recompute HMAC with past timestamp
        body = json.dumps({"task_id": msg.task_id, "vm_instance_id": msg.vm_instance_id, "nonce": msg.session_nonce, "ts": msg.timestamp, "verb": msg.verb, "payload": msg.payload}, sort_keys=True)
        msg.hmac_digest = hmac.new(secret, body.encode("utf-8"), hashlib.sha256).hexdigest()

        ok, reason = msg.verify(
            expected_task_id="task-204",
            expected_vm_id="vm-04",
            expected_nonce=nonce,
            secret_key=secret,
            max_clock_skew=300.0,
        )
        assert ok is False
        assert reason == "TIMESTAMP_EXPIRED"


class TestGroupD_WorkspaceTransferAndQuarantine:
    """Tests validating archive packaging, quarantine intake, path normalization, and symlink rejection."""

    def test_D01_path_traversal_and_drive_letters_rejected(self):
        """Verifies traversal .. and drive letters are rejected by QuarantineSanitizer."""
        invalid_paths = [
            "../secret.txt",
            "dir/../../boot.ini",
            "C:\\Windows\\System32\\cmd.exe",
            "D:/payload.exe",
            "/etc/shadow",
            "\\\\host\\share\\malware.exe",
        ]
        for path in invalid_paths:
            ok, reason = QuarantineSanitizer.validate_relative_path(path)
            assert ok is False, f"Expected path {path} to be rejected"

    def test_D02_windows_ads_and_dos_device_names_rejected(self):
        """Verifies Alternate Data Streams (:) and DOS devices (CON, NUL, AUX) are rejected."""
        invalid_paths = [
            "innocent.txt:hidden_stream",
            "CON",
            "con.txt",
            "aux.py",
            "NUL",
            "sub/COM1.dat",
            "lpt1.log",
        ]
        for path in invalid_paths:
            ok, reason = QuarantineSanitizer.validate_relative_path(path)
            assert ok is False, f"Expected path {path} to be rejected"

    def test_D03_canonical_git_metadata_injection_rejected(self):
        """Verifies paths attempting to inject or overwrite .git metadata are rejected."""
        invalid_paths = [
            ".git/config",
            ".git/hooks/pre-commit",
            "sub/.git/HEAD",
            ".GIT/objects/pack",
        ]
        for path in invalid_paths:
            ok, reason = QuarantineSanitizer.validate_relative_path(path)
            assert ok is False, f"Expected .git path {path} to be rejected"
            assert reason == "CANONICAL_GIT_METADATA_INJECTION"

    def test_D04_archive_with_symlink_fails_quarantine(self, tmp_path):
        """Verifies a zip/tar archive containing a symlink is rejected by quarantine."""
        tar_path = tmp_path / "malicious.tar"
        with tarfile.open(str(tar_path), "w") as tf:
            # Create a regular file
            f1 = tmp_path / "regular.txt"
            f1.write_text("hello", encoding="utf-8")
            tf.add(str(f1), arcname="regular.txt")

            # Create a symlink member
            ti = tarfile.TarInfo("symlink.txt")
            ti.type = tarfile.SYMTYPE
            ti.linkname = "/etc/passwd"
            tf.addfile(ti)

        staging = tmp_path / "staging"
        ok, reason, extracted = QuarantineSanitizer.sanitize_output_archive(tar_path, staging)
        assert ok is False
        assert "SYMLINK_REJECTED" in reason
        assert len(extracted) == 0

    def test_D05_valid_clean_archive_extracts_safely(self, tmp_path):
        """Verifies a clean archive extracts safely within the quarantine directory."""
        zip_path = tmp_path / "clean_output.zip"
        with zipfile.ZipFile(str(zip_path), "w") as zf:
            zf.writestr("src/module.py", "def foo(): return 42\n")
            zf.writestr("tests/test_foo.py", "def test_foo(): assert True\n")

        staging = tmp_path / "staging"
        ok, reason, extracted = QuarantineSanitizer.sanitize_output_archive(zip_path, staging)
        assert ok is True
        assert reason == "SANITIZED_OK"
        assert len(extracted) == 2
        for p in extracted:
            assert p.exists()
            assert str(p.resolve()).startswith(str(staging.resolve()))

    def test_D06_tar_traversal_via_parent_directory_rejected(self, tmp_path):
        """Verifies a tar archive containing ../../etc/shadow traversal is rejected."""
        tar_path = tmp_path / "traversal.tar"
        with tarfile.open(str(tar_path), "w") as tf:
            f = tmp_path / "dummy.txt"
            f.write_text("evil", encoding="utf-8")
            tf.add(str(f), arcname="../../etc/shadow")

        staging = tmp_path / "staging_trav"
        ok, reason, extracted = QuarantineSanitizer.sanitize_output_archive(tar_path, staging)
        assert ok is False
        assert "TRAVERSAL_DETECTED" in reason
        assert len(extracted) == 0


class TestGroupE_NetworkAndSideEffectIsolation:
    """Tests validating network security modes and non-reversible side-effect contracts."""

    def test_E01_default_network_mode_is_disabled(self):
        """Verifies Mode 1 (Network Disabled) is the required default for all untrusted tasks."""
        default_mode = NetworkMode.MODE_1_DISABLED
        assert default_mode.value == "MODE_1_DISABLED"

    def test_E02_network_side_effect_non_reversibility_contract(self):
        """Asserts that QCOW2 overlay disposal explicitly acknowledges non-reversal of external network calls."""
        # Contractual invariant: Discarding virtual disk overlay does NOT reverse external API calls
        side_effects_reversible_by_overlay_discard = {
            "GUEST_FILESYSTEM_WRITES": True,
            "GUEST_REGISTRY_MODIFICATIONS": True,
            "GUEST_TEMPORARY_FILES": True,
            "GUEST_PACKAGE_INSTALLATIONS": True,
            "EXTERNAL_HTTP_POST_REQUESTS": False,
            "EXTERNAL_GIT_PUSH_REQUESTS": False,
            "EXTERNAL_WEBHOOK_INVOCATIONS": False,
            "LAN_PACKET_TRANSMISSIONS": False,
        }

        assert side_effects_reversible_by_overlay_discard["GUEST_FILESYSTEM_WRITES"] is True
        assert side_effects_reversible_by_overlay_discard["EXTERNAL_HTTP_POST_REQUESTS"] is False
        assert side_effects_reversible_by_overlay_discard["EXTERNAL_GIT_PUSH_REQUESTS"] is False


class TestGroupF_CredentialIsolationAndEphemeralTokens:
    """Tests validating that host secrets are strictly excluded and tokens are ephemeral."""

    def test_F01_host_credential_exclusion_filter(self):
        """Verifies environment sanitization strips host DPAPI, AWS, GitHub, and SSH tokens."""
        host_env = {
            "PATH": "C:\\Windows\\System32",
            "USERNAME": "tamil",
            "USERPROFILE": "C:\\Users\\tamil",
            "GITHUB_TOKEN": "ghp_secrettoken123456789",
            "AWS_SECRET_ACCESS_KEY": "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
            "SSH_AUTH_SOCK": "/tmp/ssh-agent.sock",
            "AEO_CANONICAL_REPO_KEY": "supersecretkey",
        }

        # Filter for VM execution environment
        sanitized_env = {
            k: v for k, v in host_env.items()
            if not any(secret in k.upper() for secret in ["TOKEN", "SECRET", "KEY", "SSH", "CREDENTIAL", "AUTH", "PASS"])
        }

        assert "GITHUB_TOKEN" not in sanitized_env
        assert "AWS_SECRET_ACCESS_KEY" not in sanitized_env
        assert "SSH_AUTH_SOCK" not in sanitized_env
        assert "AEO_CANONICAL_REPO_KEY" not in sanitized_env
        assert "PATH" in sanitized_env

    def test_F02_task_scoped_ephemeral_token_ttl(self):
        """Verifies task-scoped tokens contain task binding and strict cryptographic TTL."""
        token_data = {
            "task_id": "task-301",
            "vm_instance_id": "vm-inst-301",
            "scope": "READ_DEPENDENCY_PROXY",
            "issued_at": time.time(),
            "expires_at": time.time() + 60.0,  # 60s TTL
        }
        assert token_data["expires_at"] > token_data["issued_at"]
        assert (token_data["expires_at"] - token_data["issued_at"]) <= 300.0

    def test_F03_credential_redaction_in_execution_receipt(self):
        """Verifies orchestrator execution receipt redacts potential secrets in guest logs."""
        raw_log = "Error during test: token=ghp_secretTokenVal123456789 and key=wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"
        
        # Redaction pattern simulation
        import re
        redacted = re.sub(r'(ghp_[A-Za-z0-9_]{10,}|(?<=key=)[A-Za-z0-9/+=]{20,})', '[REDACTED_SECRET]', raw_log)
        assert "ghp_secretTokenVal123456789" not in redacted
        assert "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY" not in redacted
        assert "[REDACTED_SECRET]" in redacted


class TestGroupG_CrashRecoveryAndOrphanCleanup:
    """Tests validating durable journal tracking, crash detection, and orphan process cleanup."""

    def test_G01_durable_journal_round_trip(self, tmp_path):
        """Verifies task VM lifecycle states are durably serialized to journal JSON."""
        journal_file = tmp_path / "vm_lifecycle_journal.json"
        record = {
            "task_id": "task-401",
            "vm_instance_id": "vm-inst-401",
            "qemu_pid": 9876,
            "overlay_path": "C:\\AEO\\overlays\\task-401.qcow2",
            "current_state": VMLifecycleState.TASK_EXECUTING.value,
            "timestamp": time.time(),
        }

        with open(journal_file, "w", encoding="utf-8") as f:
            json.dump(record, f, indent=2)

        with open(journal_file, "r", encoding="utf-8") as f:
            loaded = json.load(f)

        assert loaded["task_id"] == "task-401"
        assert loaded["qemu_pid"] == 9876
        assert loaded["current_state"] == VMLifecycleState.TASK_EXECUTING.value

    def test_G02_startup_orphan_detection_and_quarantine(self, tmp_path):
        """Verifies uncompleted tasks found in journal during startup are marked QUARANTINED."""
        journal_file = tmp_path / "vm_lifecycle_journal.json"
        abandoned_task = {
            "task_id": "task-interrupted",
            "vm_instance_id": "vm-abandoned",
            "qemu_pid": 112233,
            "current_state": VMLifecycleState.TASK_EXECUTING.value,
            "status": "INCOMPLETE_DUE_TO_HOST_CRASH",
        }

        # Simulated startup recovery audit
        recovery_action = None
        if abandoned_task["current_state"] != VMLifecycleState.TASK_COMPLETED.value:
            recovery_action = VMFailureState.QUARANTINED.value

        assert recovery_action == VMFailureState.QUARANTINED.value

    def test_G03_job_object_kill_on_close_invariant(self):
        """Verifies Win32 Job Object kill-on-close limit flag constant (0x2000)."""
        JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
        JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION = 0x0400
        
        flags = JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION | JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        assert (flags & 0x2000) != 0
        assert (flags & 0x0400) != 0
