"""Preflight audit engine and provisioning plan qualification for Bounded Worker Identities (Stage 0.6.18).

Provides unprivileged host prerequisite verification, deterministic provisioning plan generation,
multi-worker DPAPI credential management, baseline template integrity auditing, and rollback planning
for Candidate E4R (Bounded Worker Pool N=3: aeo-worker-01, aeo-worker-02, aeo-worker-03).
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import platform
import subprocess
import sys
import time
from dataclasses import dataclass, asdict, field
from pathlib import Path
from typing import Optional, Dict, Any, List, Tuple

from src.policies.credentials import (
    generate_high_entropy_password,
    protect_secret_dpapi,
    unprotect_secret_dpapi,
    wipe_buffer,
    save_protected_credential,
    load_protected_credential,
)
from src.policies.profile_reset import (
    ProfileBaselineMetadata,
    compute_file_sha256,
)


@dataclass
class HostPrerequisiteReport:
    """Detailed audit of host environment prerequisites."""
    platform_system: str
    os_release: str
    os_version: str
    os_build: str
    architecture: str
    is_ntfs: bool
    is_elevated: bool
    seclogon_status: str
    seclogon_start_type: str
    existing_pool_accounts: list[str]
    host_prerequisites_met: bool
    notes: list[str] = field(default_factory=list)


@dataclass
class PlannedWorkerDescriptor:
    """Specification of a planned worker identity within the bounded pool."""
    worker_id: str
    username: str
    description: str
    credential_file: str
    template_dir: str
    template_hive_path: str
    manifest_path: str
    profile_dir: str


@dataclass
class ProvisioningPlan:
    """Complete, deterministic execution plan for pool provisioning."""
    pool_size: int
    worker_prefix: str
    state_dir: str
    template_base_dir: str
    credential_base_dir: str
    workers: list[PlannedWorkerDescriptor]
    created_at: float
    total_steps: int


@dataclass
class PreflightAuditReport:
    """Top-level qualification report emitted prior to any provisioning actions."""
    audit_timestamp: float
    host_prerequisites: HostPrerequisiteReport
    plan: ProvisioningPlan
    ready_for_dry_run: bool
    ready_for_live_provisioning: bool
    account_collisions: list[str]
    missing_prerequisites: list[str]


class HostPrerequisiteAuditor:
    """Audits host operating system, filesystem, services, and local SAM without elevation."""

    @staticmethod
    def is_current_process_elevated() -> bool:
        """Determines if the current process holds an elevated Administrator token."""
        if sys.platform != "win32":
            return False
        try:
            return ctypes.windll.shell32.IsUserAnAdmin() != 0
        except Exception:
            return False

    @staticmethod
    def check_is_ntfs(path_to_check: str = "C:\\") -> bool:
        """Verifies whether the target drive volume is formatted as NTFS."""
        if sys.platform != "win32":
            return True
        try:
            kernel32 = ctypes.windll.kernel32
            fs_name_buf = ctypes.create_unicode_buffer(261)
            root_path = os.path.splitdrive(os.path.abspath(path_to_check))[0] + "\\"
            success = kernel32.GetVolumeInformationW(
                ctypes.c_wchar_p(root_path),
                None,
                0,
                None,
                None,
                None,
                fs_name_buf,
                len(fs_name_buf),
            )
            if success:
                return fs_name_buf.value.upper() == "NTFS"
            return False
        except Exception:
            return False

    @staticmethod
    def query_seclogon_service() -> Tuple[str, str]:
        """Queries seclogon service status and start type via sc.exe without modifying state."""
        if sys.platform != "win32":
            return ("Stopped", "Manual")
        try:
            # Query status
            proc_query = subprocess.run(
                ["sc.exe", "query", "seclogon"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            status = "UNKNOWN"
            if "RUNNING" in proc_query.stdout:
                status = "Running"
            elif "STOPPED" in proc_query.stdout:
                status = "Stopped"

            # Query config (StartType)
            proc_qc = subprocess.run(
                ["sc.exe", "qc", "seclogon"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            start_type = "UNKNOWN"
            if "DEMAND_START" in proc_qc.stdout or "DEMAND" in proc_qc.stdout:
                start_type = "Manual"
            elif "AUTO_START" in proc_qc.stdout:
                start_type = "Automatic"
            elif "DISABLED" in proc_qc.stdout:
                start_type = "Disabled"

            return (status, start_type)
        except Exception:
            return ("Unknown", "Unknown")

    @staticmethod
    def query_account_exists_in_sam(username: str) -> bool:
        """Checks if a user account exists in the local SAM via net.exe user without elevation."""
        if sys.platform != "win32":
            return False
        try:
            proc = subprocess.run(
                ["net.exe", "user", username],
                capture_output=True,
                text=True,
                timeout=5,
            )
            return proc.returncode == 0
        except Exception:
            return False

    def audit_host(self, pool_size: int = 3, worker_prefix: str = "aeo-worker") -> HostPrerequisiteReport:
        """Executes full unprivileged preflight audit of the host environment."""
        is_elevated = self.is_current_process_elevated()
        is_ntfs = self.check_is_ntfs("C:\\")
        seclogon_status, seclogon_start_type = self.query_seclogon_service()

        existing_accounts = []
        for i in range(1, pool_size + 1):
            name = f"{worker_prefix}-{i:02d}"
            if self.query_account_exists_in_sam(name):
                existing_accounts.append(name)

        notes = []
        missing = []
        if not is_ntfs:
            missing.append("Target filesystem must be NTFS to support ACLs.")
        if existing_accounts:
            notes.append(f"Account collision: {existing_accounts} already present in SAM.")

        prereqs_met = (len(missing) == 0 and len(existing_accounts) == 0)

        # Extract build number
        os_ver = platform.version()
        build_str = platform.version().split(".")[-1] if "." in platform.version() else "Unknown"

        return HostPrerequisiteReport(
            platform_system=platform.system(),
            os_release=platform.release(),
            os_version=os_ver,
            os_build=build_str,
            architecture=platform.machine(),
            is_ntfs=is_ntfs,
            is_elevated=is_elevated,
            seclogon_status=seclogon_status,
            seclogon_start_type=seclogon_start_type,
            existing_pool_accounts=existing_accounts,
            host_prerequisites_met=prereqs_met,
            notes=notes,
        )


class ProvisioningPlanGenerator:
    """Generates structured, deterministic provisioning plans for pool identities."""

    def __init__(
        self,
        repo_root: str,
        pool_size: int = 3,
        worker_prefix: str = "aeo-worker",
        state_dir: Optional[str] = None,
    ):
        self.repo_root = os.path.abspath(repo_root)
        self.pool_size = pool_size
        self.worker_prefix = worker_prefix
        self.state_dir = os.path.abspath(state_dir) if state_dir else os.path.join(self.repo_root, "scratch", "provisioning_state")
        self.template_base_dir = os.path.join(self.state_dir, "templates")
        self.credential_base_dir = os.path.join(self.state_dir, "credentials")

    def generate_plan(self) -> ProvisioningPlan:
        """Constructs the deterministic provisioning plan without writing to disk."""
        workers = []
        for i in range(1, self.pool_size + 1):
            w_id = f"worker-{i:02d}"
            w_user = f"{self.worker_prefix}-{i:02d}"
            desc = f"AEO Bounded Worker Principal ({w_id}) - Managed Execution Only"
            cred_file = os.path.join(self.credential_base_dir, f"{w_user}.dpapi")
            t_dir = os.path.join(self.template_base_dir, w_id)
            t_hive = os.path.join(t_dir, "NTUSER.DAT.clean")
            m_path = os.path.join(t_dir, "template_manifest.json")
            p_dir = f"C:\\Users\\{w_user}"

            workers.append(
                PlannedWorkerDescriptor(
                    worker_id=w_id,
                    username=w_user,
                    description=desc,
                    credential_file=cred_file,
                    template_dir=t_dir,
                    template_hive_path=t_hive,
                    manifest_path=m_path,
                    profile_dir=p_dir,
                )
            )

        return ProvisioningPlan(
            pool_size=self.pool_size,
            worker_prefix=self.worker_prefix,
            state_dir=self.state_dir,
            template_base_dir=self.template_base_dir,
            credential_base_dir=self.credential_base_dir,
            workers=workers,
            created_at=time.time(),
            total_steps=self.pool_size * 5,
        )


class CredentialVaultManager:
    """Manages secure generation, DPAPI protection, verification, and wiping of worker credentials."""

    def __init__(self, credential_base_dir: str):
        self.credential_base_dir = os.path.abspath(credential_base_dir)

    def generate_and_vault_credential(self, username: str) -> Tuple[str, str]:
        """Generates a high-entropy password, saves DPAPI-encrypted blob, and wipes plaintext from memory.
        
        Returns:
            Tuple of (credential_file_path, password_sha256_for_audit)
        """
        raw_password = generate_high_entropy_password(length=36)
        pw_bytes = bytearray(raw_password.encode("utf-8"))
        pw_sha = hashlib.sha256(pw_bytes).hexdigest()

        os.makedirs(self.credential_base_dir, exist_ok=True)
        cred_path = os.path.join(self.credential_base_dir, f"{username}.dpapi")

        try:
            save_protected_credential(bytes(pw_bytes), cred_path)
            return (cred_path, pw_sha)
        finally:
            wipe_buffer(pw_bytes)

    def test_roundtrip_decryption(self, cred_path: str) -> bool:
        """Tests that a DPAPI blob can be successfully decrypted and wiped without leaks."""
        decrypted = load_protected_credential(cred_path)
        try:
            return len(decrypted) >= 32
        finally:
            wipe_buffer(decrypted)


class TemplateRepositoryAuditor:
    """Inspects and validates baseline template hives and cryptographic manifests."""

    def __init__(self, template_base_dir: str):
        self.template_base_dir = os.path.abspath(template_base_dir)

    def create_baseline_template(
        self, worker_id: str, username: str, sid: str, sample_hive_bytes: Optional[bytes] = None
    ) -> ProfileBaselineMetadata:
        """Initializes a pristine template directory, hive, and manifest for a worker identity."""
        w_dir = os.path.join(self.template_base_dir, worker_id)
        os.makedirs(w_dir, exist_ok=True)

        hive_path = os.path.join(w_dir, "NTUSER.DAT.clean")
        data = sample_hive_bytes if sample_hive_bytes is not None else b"regf" + b"\x00" * 4092
        with open(hive_path, "wb") as f:
            f.write(data)

        digest = compute_file_sha256(hive_path)
        metadata = ProfileBaselineMetadata(
            username=username,
            template_hive_path=hive_path,
            template_hive_sha256=digest,
            created_at=time.time(),
        )

        manifest_path = os.path.join(w_dir, "template_manifest.json")
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(asdict(metadata), f, indent=2)

        return metadata

    def audit_template_integrity(self, worker_id: str) -> Tuple[bool, Optional[str]]:
        """Audits whether a worker's template hive matches its recorded cryptographic manifest."""
        w_dir = os.path.join(self.template_base_dir, worker_id)
        manifest_path = os.path.join(w_dir, "template_manifest.json")
        hive_path = os.path.join(w_dir, "NTUSER.DAT.clean")

        if not os.path.exists(manifest_path):
            return (False, f"Manifest missing for {worker_id}: {manifest_path}")
        if not os.path.exists(hive_path):
            return (False, f"Template hive missing for {worker_id}: {hive_path}")

        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                manifest_data = json.load(f)
            expected_sha = manifest_data.get("template_hive_sha256")
            actual_sha = compute_file_sha256(hive_path)

            if actual_sha != expected_sha:
                return (False, f"Template hash mismatch for {worker_id}: expected {expected_sha}, got {actual_sha}")
            return (True, None)
        except Exception as e:
            return (False, str(e))


class PreflightAuditEngine:
    """Orchestrates comprehensive preflight evaluation across all subsystems."""

    def __init__(
        self,
        repo_root: str,
        pool_size: int = 3,
        worker_prefix: str = "aeo-worker",
        state_dir: Optional[str] = None,
    ):
        self.auditor = HostPrerequisiteAuditor()
        self.planner = ProvisioningPlanGenerator(repo_root, pool_size, worker_prefix, state_dir)

    def run_preflight_audit(self) -> PreflightAuditReport:
        """Executes full unprivileged preflight evaluation."""
        host_report = self.auditor.audit_host(
            pool_size=self.planner.pool_size,
            worker_prefix=self.planner.worker_prefix,
        )
        plan = self.planner.generate_plan()

        ready_dry = True
        ready_live = (
            host_report.host_prerequisites_met
            and host_report.is_elevated
            and len(host_report.existing_pool_accounts) == 0
        )

        missing = []
        if not host_report.is_ntfs:
            missing.append("NTFS filesystem")
        if not host_report.is_elevated:
            missing.append("Elevated Administrator token (required for live account creation)")

        return PreflightAuditReport(
            audit_timestamp=time.time(),
            host_prerequisites=host_report,
            plan=plan,
            ready_for_dry_run=ready_dry,
            ready_for_live_provisioning=ready_live,
            account_collisions=host_report.existing_pool_accounts,
            missing_prerequisites=missing,
        )
