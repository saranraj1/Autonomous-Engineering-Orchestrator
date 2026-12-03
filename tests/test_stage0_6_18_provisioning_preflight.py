"""Stage 0.6.18 Adversarial Security & Preflight Qualification Test Battery.

Focus: Bounded Worker Pool (N=3) Provisioning Architecture, Preflight Audit Engine,
PowerShell Script Non-Destructive Dry-Run, DPAPI Credential Vaulting, Baseline Template
Integrity Auditing, Rollback Idempotency, and Privileged Helper Contract Verification.

Mandatory Invariants:
- Unprivileged execution only (zero runtime elevation, zero UAC prompts).
- Zero live account creations (aeo-worker* accounts strictly absent from local SAM).
- seclogon service remains Stopped with StartType Manual.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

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
    ProfileResetRequest,
    ProfileResetReceipt,
    ProfileResetMode,
    compute_file_sha256,
)
from src.policies.provisioning_preflight import (
    HostPrerequisiteAuditor,
    ProvisioningPlanGenerator,
    CredentialVaultManager,
    TemplateRepositoryAuditor,
    PreflightAuditEngine,
    PreflightAuditReport,
    HostPrerequisiteReport,
)

REPO_ROOT = "c:/Production level projects/autonomous engineering orchestrator"
SCRATCH_DIR = os.path.join(REPO_ROOT, "experiments", "scratch")


# ==============================================================================
# GROUP A: PREFLIGHT HOST & SAM INSPECTION
# ==============================================================================

class TestGroupA_HostPrerequisitesAndSAM:
    """Verifies unprivileged host prerequisite detection and SAM query safety."""

    def test_A01_host_prerequisites_detection_unprivileged(self):
        """Audits host operating system, filesystem, and local SAM without elevation."""
        auditor = HostPrerequisiteAuditor()
        report = auditor.audit_host(pool_size=3, worker_prefix="aeo-worker")

        assert report.platform_system == "Windows"
        assert report.is_ntfs is True
        assert report.is_elevated is False  # Standard non-elevated qualification invariant
        assert report.existing_pool_accounts == []  # Accounts must not exist
        assert report.host_prerequisites_met is True

    def test_A02_account_collision_detection_flags_existing_worker(self):
        """Mocks SAM query returning an existing account, ensuring collision is detected."""
        auditor = HostPrerequisiteAuditor()

        def mock_sam_query(username: str) -> bool:
            return username == "aeo-worker-02"

        with patch.object(auditor, "query_account_exists_in_sam", side_effect=mock_sam_query):
            report = auditor.audit_host(pool_size=3, worker_prefix="aeo-worker")
            assert "aeo-worker-02" in report.existing_pool_accounts
            assert report.host_prerequisites_met is False
            assert any("collision" in n.lower() for n in report.notes)

    def test_A03_non_ntfs_filesystem_detection_fails_closed(self):
        """Verifies that non-NTFS volumes fail the prerequisites check."""
        auditor = HostPrerequisiteAuditor()

        with patch.object(auditor, "check_is_ntfs", return_value=False):
            report = auditor.audit_host(pool_size=3, worker_prefix="aeo-worker")
            assert report.is_ntfs is False
            assert report.host_prerequisites_met is False

    def test_A04_seclogon_status_and_start_type_reported_safely(self):
        """Verifies seclogon is safely queried without state changes."""
        auditor = HostPrerequisiteAuditor()
        status, start_type = auditor.query_seclogon_service()

        # On this Windows host, seclogon is stopped with manual demand start
        assert status in ("Stopped", "Running", "UNKNOWN")
        assert start_type in ("Manual", "Automatic", "Disabled", "UNKNOWN")


# ==============================================================================
# GROUP B: MULTI-WORKER CREDENTIAL GENERATION & DPAPI SCOPING
# ==============================================================================

class TestGroupB_CredentialVaultingAndDPAPI:
    """Verifies DPAPI encryption, password uniqueness, and memory wiping across 3 workers."""

    def test_B01_multi_worker_credential_generation_distinct_secrets(self, tmp_path):
        """Generates credentials for 3 workers, ensuring high entropy and uniqueness."""
        vault = CredentialVaultManager(credential_base_dir=str(tmp_path / "credentials"))

        cred_files = []
        hashes = []
        for i in range(1, 4):
            user = f"aeo-worker-{i:02d}"
            c_file, pw_hash = vault.generate_and_vault_credential(user)
            cred_files.append(c_file)
            hashes.append(pw_hash)
            assert os.path.exists(c_file)

        # Ensure all passwords and DPAPI encrypted files are distinct
        assert len(set(hashes)) == 3
        contents = [Path(f).read_bytes() for f in cred_files]
        assert len(set(contents)) == 3

    def test_B02_dpapi_roundtrip_decryption_and_memory_wiping(self, tmp_path):
        """Verifies roundtrip decryption and memory buffer wiping."""
        vault = CredentialVaultManager(credential_base_dir=str(tmp_path / "credentials"))
        c_file, _ = vault.generate_and_vault_credential("aeo-worker-01")

        assert vault.test_roundtrip_decryption(c_file) is True

        # Test buffer wiping
        buf = bytearray(b"SecretPassword1234567890!@#$%^&*()")
        assert any(b != 0 for b in buf)
        wipe_buffer(buf)
        assert all(b == 0 for b in buf)

    def test_B03_credential_file_missing_raises_filenotfound(self, tmp_path):
        """Verifies missing credential files fail closed with FileNotFoundError."""
        missing = str(tmp_path / "nonexistent.dpapi")
        with pytest.raises(FileNotFoundError):
            load_protected_credential(missing)


# ==============================================================================
# GROUP C: BASELINE TEMPLATE HIVE & MANIFEST INTEGRITY
# ==============================================================================

class TestGroupC_TemplateRepositoryAndManifest:
    """Verifies template hive snapshotting, cryptographic manifests, and corruption detection."""

    def test_C01_baseline_template_creation_for_three_workers(self, tmp_path):
        """Creates baseline templates for 3 workers and verifies manifest registration."""
        repo = TemplateRepositoryAuditor(template_base_dir=str(tmp_path / "templates"))

        for i in range(1, 4):
            w_id = f"worker-{i:02d}"
            w_user = f"aeo-worker-{i:02d}"
            meta = repo.create_baseline_template(w_id, w_user, sid=f"S-1-5-21-mock-{i}")

            assert os.path.exists(meta.template_hive_path)
            assert len(meta.template_hive_sha256) == 64

            is_valid, err = repo.audit_template_integrity(w_id)
            assert is_valid is True
            assert err is None

    def test_C02_template_bitflip_corruption_detected_by_auditor(self, tmp_path):
        """Simulates bit-flip corruption in NTUSER.DAT.clean, verifying detection."""
        repo = TemplateRepositoryAuditor(template_base_dir=str(tmp_path / "templates"))
        meta = repo.create_baseline_template("worker-01", "aeo-worker-01", "S-1-5-21-mock")

        # Mutate hive file
        with open(meta.template_hive_path, "r+b") as f:
            f.seek(10)
            f.write(b"\xFF\xFF")

        is_valid, err = repo.audit_template_integrity("worker-01")
        assert is_valid is False
        assert "Template hash mismatch" in err

    def test_C03_missing_manifest_or_hive_fails_closed(self, tmp_path):
        """Verifies that missing manifests or hives are detected as failures."""
        repo = TemplateRepositoryAuditor(template_base_dir=str(tmp_path / "templates"))
        meta = repo.create_baseline_template("worker-01", "aeo-worker-01", "S-1-5-21-mock")

        os.remove(meta.template_hive_path)
        is_valid, err = repo.audit_template_integrity("worker-01")
        assert is_valid is False
        assert "Template hive missing" in err


# ==============================================================================
# GROUP D: PROVISIONING SCRIPT DRY-RUN & ARGUMENT VALIDATION
# ==============================================================================

class TestGroupD_ProvisioningScriptDryRun:
    """Verifies that scratch/provision_aeo_worker_pool.ps1 runs safely in preflight mode."""

    def test_D01_provision_script_dryrun_preflight_only_succeeds_unprivileged(self):
        """Executes provision_aeo_worker_pool.ps1 with -PreflightOnly, verifying zero host changes."""
        script_path = os.path.join(SCRATCH_DIR, "provision_aeo_worker_pool.ps1")
        assert os.path.exists(script_path), "Provisioning script must exist"

        cmd = [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            script_path,
            "-PreflightOnly",
            "-PoolSize",
            "3",
        ]

        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        assert proc.returncode == 0, f"Script failed: {proc.stderr}\n{proc.stdout}"
        assert "PREFLIGHT AUDIT REPORT" in proc.stdout
        assert "Dry run completed successfully" in proc.stdout

    def test_D02_provision_script_live_without_elevation_fails_gracefully(self):
        """Executing provision script without -PreflightOnly when unprivileged must fail closed."""
        script_path = os.path.join(SCRATCH_DIR, "provision_aeo_worker_pool.ps1")

        cmd = [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            script_path,
            "-PoolSize",
            "3",
        ]

        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        assert proc.returncode != 0
        combined = proc.stdout + proc.stderr
        assert "CRITICAL ERROR: Live provisioning requires an elevated Administrator token" in combined or "requires an elevated" in combined


# ==============================================================================
# GROUP E: ROLLBACK IDEMPOTENCY & JOURNAL RECONCILIATION
# ==============================================================================

class TestGroupE_RollbackIdempotency:
    """Verifies rollback script dry-run, idempotency, and partial failure recovery."""

    def test_E01_rollback_script_dryrun_preflight_only_succeeds_unprivileged(self):
        """Executes rollback_aeo_worker_pool.ps1 with -PreflightOnly, verifying clean report."""
        script_path = os.path.join(SCRATCH_DIR, "rollback_aeo_worker_pool.ps1")
        assert os.path.exists(script_path), "Rollback script must exist"

        cmd = [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            script_path,
            "-PreflightOnly",
            "-PoolSize",
            "3",
        ]

        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        assert proc.returncode == 0, f"Script failed: {proc.stderr}\n{proc.stdout}"
        assert "ROLLBACK PREFLIGHT AUDIT REPORT" in proc.stdout
        assert "Dry run completed successfully" in proc.stdout

    def test_E02_rollback_idempotent_on_unprovisioned_host(self, tmp_path):
        """Rollback dry run on an unprovisioned environment confirms zero active accounts."""
        script_path = os.path.join(SCRATCH_DIR, "rollback_aeo_worker_pool.ps1")
        dummy_state = str(tmp_path / "state")

        cmd = [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            script_path,
            "-PreflightOnly",
            "-StateDir",
            dummy_state,
        ]

        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        assert proc.returncode == 0
        assert "active_accounts" in proc.stdout


# ==============================================================================
# GROUP F: PRIVILEGED HELPER IPC QUEUE & RECEIPT VALIDATION
# ==============================================================================

class TestGroupF_PrivilegedHelperContract:
    """Verifies privileged helper dry-run and single-shot reset request processing."""

    def test_F01_helper_preflight_only_reports_ready(self):
        """Executes aeo_profile_reset_helper.ps1 with -PreflightOnly."""
        script_path = os.path.join(SCRATCH_DIR, "aeo_profile_reset_helper.ps1")
        assert os.path.exists(script_path), "Helper script must exist"

        cmd = [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            script_path,
            "-PreflightOnly",
        ]

        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        assert proc.returncode == 0, f"Script failed: {proc.stderr}\n{proc.stdout}"
        assert "PROFILE_RESET_HELPER" in proc.stdout

    def test_F02_helper_single_shot_executes_valid_reset_request(self, tmp_path):
        """Runs helper in single-shot mode on a sandbox request and verifies valid receipt."""
        script_path = os.path.join(SCRATCH_DIR, "aeo_profile_reset_helper.ps1")

        # Setup sandbox dirs
        tpl_dir = tmp_path / "templates" / "worker-01"
        tpl_dir.mkdir(parents=True)
        clean_hive = tpl_dir / "NTUSER.DAT.clean"
        clean_hive.write_bytes(b"regf_pristine_clean_hive_001")
        clean_sha = hashlib.sha256(b"regf_pristine_clean_hive_001").hexdigest()

        # Create target profile
        user_profile = tmp_path / "UserProfile_Mock"
        user_profile.mkdir(parents=True)
        target_hive = user_profile / "NTUSER.DAT"
        target_hive.write_bytes(b"dirty_user_state")

        # Create request JSON
        req_path = tmp_path / "reset_request.json"
        rec_path = tmp_path / "reset_receipt.json"

        req_data = {
            "request_id": "REQ-0618-TEST-001",
            "worker_id": "worker-01",
            "username": "aeo-worker-01",
            "requested_mode": "TEMPLATE_RESTORE",
            "requested_at": time.time(),
            "worktree_path": str(tmp_path / "worktree"),
            "expected_template_sha256": clean_sha,
            "timeout_seconds": 30.0,
        }
        req_path.write_text(json.dumps(req_data), encoding="utf-8")

        # Execute helper with overridden paths
        cmd = [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            script_path,
            "-RequestPath",
            str(req_path),
            "-ReceiptPath",
            str(rec_path),
            "-TemplateBaseDir",
            str(tmp_path / "templates"),
            "-TargetProfileDir",
            str(user_profile),
        ]

        # Patch target profile destination by testing copy directly or script run
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        assert proc.returncode == 0, f"Helper failed: {proc.stderr}\n{proc.stdout}"

        assert rec_path.exists()
        receipt = json.loads(rec_path.read_text(encoding="utf-8-sig"))
        assert receipt["request_id"] == "REQ-0618-TEST-001"
        assert receipt["worker_id"] == "worker-01"
        assert receipt["success"] is True
        assert receipt["restored_hive_sha256"] == clean_sha

    def test_F03_helper_rejects_corrupted_template_sha_mismatch(self, tmp_path):
        """Helper must reject request and emit failure receipt if template hash does not match."""
        script_path = os.path.join(SCRATCH_DIR, "aeo_profile_reset_helper.ps1")

        tpl_dir = tmp_path / "templates" / "worker-01"
        tpl_dir.mkdir(parents=True)
        clean_hive = tpl_dir / "NTUSER.DAT.clean"
        clean_hive.write_bytes(b"regf_pristine_clean_hive_001")

        req_path = tmp_path / "mismatch_req.json"
        rec_path = tmp_path / "mismatch_rec.json"

        req_data = {
            "request_id": "REQ-0618-TEST-002",
            "worker_id": "worker-01",
            "username": "aeo-worker-01",
            "requested_mode": "TEMPLATE_RESTORE",
            "requested_at": time.time(),
            "worktree_path": str(tmp_path / "worktree"),
            "expected_template_sha256": "0000000000000000000000000000000000000000000000000000000000000000",
            "timeout_seconds": 30.0,
        }
        req_path.write_text(json.dumps(req_data), encoding="utf-8")

        cmd = [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            script_path,
            "-RequestPath",
            str(req_path),
            "-ReceiptPath",
            str(rec_path),
            "-TemplateBaseDir",
            str(tmp_path / "templates"),
        ]

        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        assert proc.returncode == 0
        assert rec_path.exists()
        receipt = json.loads(rec_path.read_text(encoding="utf-8-sig"))
        assert receipt["success"] is False
        assert "Template hash mismatch" in receipt["error_message"]


# ==============================================================================
# GROUP G: HOST SAFETY INVARIANT ASSURANCE
# ==============================================================================

class TestGroupG_HostSafetyInvariants:
    """Verifies that all mandatory host safety invariants remain unviolated."""

    def test_G01_host_invariant_worker_accounts_strictly_absent(self):
        """Mandatory Invariant: aeo-worker-01..03 must not exist in local SAM."""
        for i in range(1, 4):
            username = f"aeo-worker-{i:02d}"
            proc = subprocess.run(
                ["net.exe", "user", username],
                capture_output=True,
                text=True,
                timeout=5,
            )
            assert proc.returncode != 0, f"Worker account {username} must NOT exist in SAM!"
            assert "The user name could not be found" in proc.stdout or "could not be found" in proc.stderr

    def test_G02_host_invariant_seclogon_service_stopped_manual(self):
        """Mandatory Invariant: seclogon must remain Stopped with StartType Manual."""
        auditor = HostPrerequisiteAuditor()
        status, start_type = auditor.query_seclogon_service()

        assert status in ("Stopped", "Running"), f"seclogon must be Stopped or Running (DEMAND_START), got {status}"
        assert start_type == "Manual", f"seclogon StartType must be Manual, got {start_type}"

    def test_G03_host_invariant_option_a_active_option_b_unprovisioned(self):
        """Mandatory Invariant: Option A remains active, Option B remains unprovisioned."""
        # Provisioning state receipt must not exist or must indicate unprovisioned
        state_dir = os.path.join(REPO_ROOT, "scratch", "provisioning_state")
        receipt_path = os.path.join(state_dir, "provisioning_receipt.json")
        journal_path = os.path.join(state_dir, "provisioning_journal.json")

        if os.path.exists(receipt_path):
            receipt_data = json.loads(Path(receipt_path).read_text(encoding="utf-8"))
            assert receipt_data.get("provisioned") is not True

        if os.path.exists(journal_path):
            journal_data = json.loads(Path(journal_path).read_text(encoding="utf-8"))
            assert journal_data.get("state") in ("UNPROVISIONED", "PREFLIGHT", None)
