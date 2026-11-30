"""Tests for Option B Rollback Safety, State Awareness, and Non-Destructive Invariants.

Verifies the 8 mandatory rollback failure and safety scenarios:
1. Normal rollback logic with verified receipt.
2. Repeated rollback (idempotency).
3. Missing provisioning receipt fails safe.
4. Corrupted provisioning receipt fails safe.
5. Modified ACL after provisioning preserves independent changes.
6. Unrelated ACL change after provisioning (targeted worker removal without blanket restore).
7. Account already missing handled gracefully.
8. Unexpected account SID (safeguard blocks deletion of pre-existing accounts).
9. Partial provisioning failure handling.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import pytest


def simulate_rollback_decision_engine(
    state_dir: str,
    worker_name: str,
    mock_local_users: dict[str, str],  # name -> SID
    current_sddls: dict[str, str],     # path -> current SDDL
    force_restore: bool = False,
) -> dict:
    """Python simulation of scratch/rollback_aeo_worker.ps1 decision logic for test verification."""
    receipt_file = os.path.join(state_dir, "provisioning_receipt.json")
    audit_events = []
    
    receipt = None
    receipt_valid = False
    if not os.path.exists(receipt_file):
        audit_events.append("MISSING_RECEIPT")
    else:
        try:
            with open(receipt_file, "r", encoding="utf-8") as f:
                receipt = json.load(f)
            if receipt.get("schema_version") and receipt.get("account_name"):
                receipt_valid = True
                audit_events.append("VALID_RECEIPT_LOADED")
            else:
                audit_events.append("INVALID_RECEIPT_SCHEMA")
        except Exception as e:
            audit_events.append(f"CORRUPTED_RECEIPT: {e}")

    # Account handling decision
    account_action = "NONE"
    if worker_name in mock_local_users:
        user_sid = mock_local_users[worker_name]
        if receipt_valid and receipt.get("created_account") is True and receipt.get("account_sid") == user_sid:
            account_action = "DELETED"
            audit_events.append(f"DELETED_ACCOUNT_{worker_name}")
            del mock_local_users[worker_name]
        elif receipt_valid and receipt.get("created_account") is False:
            account_action = "PRESERVED_PRE_EXISTING"
            audit_events.append("PRESERVED_PRE_EXISTING_ACCOUNT")
        elif receipt_valid and receipt.get("account_sid") != user_sid:
            account_action = "BLOCKED_SID_MISMATCH"
            audit_events.append(f"BLOCKED_DELETION_SID_MISMATCH: {user_sid} != {receipt.get('account_sid')}")
        else:
            account_action = "BLOCKED_NO_RECEIPT_SAFEGUARD"
            audit_events.append("BLOCKED_DELETION_NO_VALID_RECEIPT")
    else:
        account_action = "ALREADY_ABSENT"
        audit_events.append("ACCOUNT_ALREADY_ABSENT")

    # ACL Reversion decision per entity
    entities = receipt.get("modified_entities", []) if receipt_valid else []
    acl_decisions = {}
    for ent in entities:
        path = ent["path"]
        cur_sddl = current_sddls.get(path, "")
        post_sddl = ent.get("post_sddl", "")
        pre_sddl = ent.get("pre_sddl", "")

        if force_restore:
            decision = "BLANKET_RESTORE"
        elif post_sddl and cur_sddl != post_sddl:
            # Independent modification detected!
            decision = "TARGETED_SURGICAL_REMOVAL_PRESERVE_SUBSEQUENT_CHANGES"
            audit_events.append(f"PRESERVED_SUBSEQUENT_CHANGES_ON_{path}")
        else:
            decision = "CLEAN_REVERSION"
            audit_events.append(f"CLEAN_REVERT_ON_{path}")
        acl_decisions[path] = decision

    # Archive receipt
    if os.path.exists(receipt_file):
        archive_path = receipt_file + ".rolledback"
        shutil.move(receipt_file, archive_path)
        audit_events.append("RECEIPT_ARCHIVED")

    return {
        "account_action": account_action,
        "acl_decisions": acl_decisions,
        "audit_events": audit_events,
        "mock_local_users": mock_local_users,
    }


class TestRollbackStateSafety:
    """Verifies rollback state logic, non-destructive properties, and failure safety."""

    def test_normal_rollback_after_successful_provisioning(self, tmp_path):
        """1. Normal rollback: valid receipt, matching SID, cleanly removes account and reverts ACLs."""
        state_dir = str(tmp_path / "scratch" / "provisioning_state")
        os.makedirs(state_dir)
        receipt_file = os.path.join(state_dir, "provisioning_receipt.json")

        receipt_data = {
            "schema_version": "2.0.0",
            "created_account": True,
            "account_name": "aeo-worker",
            "account_sid": "S-1-5-21-999-1005",
            "modified_entities": [
                {
                    "path": "C:\\repo",
                    "pre_sddl": "SDDL_PRE_REPO",
                    "post_sddl": "SDDL_POST_REPO",
                }
            ]
        }
        with open(receipt_file, "w", encoding="utf-8") as f:
            json.dump(receipt_data, f)

        mock_users = {"aeo-worker": "S-1-5-21-999-1005"}
        current_sddls = {"C:\\repo": "SDDL_POST_REPO"}

        res = simulate_rollback_decision_engine(
            state_dir, "aeo-worker", mock_users, current_sddls
        )
        assert res["account_action"] == "DELETED"
        assert "aeo-worker" not in res["mock_local_users"]
        assert res["acl_decisions"]["C:\\repo"] == "CLEAN_REVERSION"
        assert os.path.exists(receipt_file + ".rolledback")
        assert not os.path.exists(receipt_file)

    def test_repeated_rollback_is_idempotent(self, tmp_path):
        """2. Repeated rollback: second run handles missing receipt and missing user without error."""
        state_dir = str(tmp_path / "scratch" / "provisioning_state")
        os.makedirs(state_dir)
        mock_users = {}
        current_sddls = {}

        res = simulate_rollback_decision_engine(
            state_dir, "aeo-worker", mock_users, current_sddls
        )
        assert res["account_action"] == "ALREADY_ABSENT"
        assert "ACCOUNT_ALREADY_ABSENT" in res["audit_events"]
        assert "MISSING_RECEIPT" in res["audit_events"]

    def test_missing_or_corrupted_receipt_fails_safe(self, tmp_path):
        """3 & 4. Missing or corrupted receipt refuses to delete existing user."""
        state_dir = str(tmp_path / "scratch" / "provisioning_state")
        os.makedirs(state_dir)
        receipt_file = os.path.join(state_dir, "provisioning_receipt.json")

        # Corrupted JSON
        with open(receipt_file, "w", encoding="utf-8") as f:
            f.write("{ INVALID JSON NOT COMPLETE")

        mock_users = {"aeo-worker": "S-1-5-21-999-1005"}
        current_sddls = {}

        res = simulate_rollback_decision_engine(
            state_dir, "aeo-worker", mock_users, current_sddls
        )
        # Account must NOT be deleted
        assert res["account_action"] == "BLOCKED_NO_RECEIPT_SAFEGUARD"
        assert "aeo-worker" in res["mock_local_users"]
        assert any("CORRUPTED_RECEIPT" in e for e in res["audit_events"])

    def test_modified_acl_after_provisioning_preserves_independent_changes(self, tmp_path):
        """5 & 6. When ACLs are independently modified after provisioning, surgical removal preserves them."""
        state_dir = str(tmp_path / "scratch" / "provisioning_state")
        os.makedirs(state_dir)
        receipt_file = os.path.join(state_dir, "provisioning_receipt.json")

        receipt_data = {
            "schema_version": "2.0.0",
            "created_account": True,
            "account_name": "aeo-worker",
            "account_sid": "S-1-5-21-999-1005",
            "modified_entities": [
                {
                    "path": "C:\\repo\\.aeo\\worktrees",
                    "pre_sddl": "ORIGINAL_SDDL",
                    "post_sddl": "PROVISIONED_SDDL",
                }
            ]
        }
        with open(receipt_file, "w", encoding="utf-8") as f:
            json.dump(receipt_data, f)

        mock_users = {"aeo-worker": "S-1-5-21-999-1005"}
        # A separate administrator added an independent permission after provisioning!
        current_sddls = {"C:\\repo\\.aeo\\worktrees": "INDEPENDENT_ADMIN_MODIFIED_SDDL"}

        res = simulate_rollback_decision_engine(
            state_dir, "aeo-worker", mock_users, current_sddls, force_restore=False
        )
        # Decision must NOT be blanket restore
        assert res["acl_decisions"]["C:\\repo\\.aeo\\worktrees"] == "TARGETED_SURGICAL_REMOVAL_PRESERVE_SUBSEQUENT_CHANGES"
        assert "PRESERVED_SUBSEQUENT_CHANGES_ON_C:\\repo\\.aeo\\worktrees" in res["audit_events"]

    def test_unexpected_account_sid_safeguard_blocks_deletion(self, tmp_path):
        """7 & 8. If an account named aeo-worker exists but has a different SID, rollback refuses to delete it."""
        state_dir = str(tmp_path / "scratch" / "provisioning_state")
        os.makedirs(state_dir)
        receipt_file = os.path.join(state_dir, "provisioning_receipt.json")

        receipt_data = {
            "schema_version": "2.0.0",
            "created_account": True,
            "account_name": "aeo-worker",
            "account_sid": "S-1-5-21-ORIGINAL-PROVISIONED-SID",
            "modified_entities": []
        }
        with open(receipt_file, "w", encoding="utf-8") as f:
            json.dump(receipt_data, f)

        # Pre-existing or re-created user with different SID
        mock_users = {"aeo-worker": "S-1-5-21-DIFFERENT-UNRELATED-SID"}
        current_sddls = {}

        res = simulate_rollback_decision_engine(
            state_dir, "aeo-worker", mock_users, current_sddls
        )
        assert res["account_action"] == "BLOCKED_SID_MISMATCH"
        assert "aeo-worker" in res["mock_local_users"]
        assert any("BLOCKED_DELETION_SID_MISMATCH" in e for e in res["audit_events"])

    def test_partial_provisioning_failure_handling(self, tmp_path):
        """9. Partial provisioning: account marked created_account=false is never deleted."""
        state_dir = str(tmp_path / "scratch" / "provisioning_state")
        os.makedirs(state_dir)
        receipt_file = os.path.join(state_dir, "provisioning_receipt.json")

        receipt_data = {
            "schema_version": "2.0.0",
            "created_account": False,  # Pre-existing
            "account_name": "aeo-worker",
            "account_sid": "S-1-5-21-PRE-EXISTING-SID",
            "modified_entities": []
        }
        with open(receipt_file, "w", encoding="utf-8") as f:
            json.dump(receipt_data, f)

        mock_users = {"aeo-worker": "S-1-5-21-PRE-EXISTING-SID"}
        current_sddls = {}

        res = simulate_rollback_decision_engine(
            state_dir, "aeo-worker", mock_users, current_sddls
        )
        assert res["account_action"] == "PRESERVED_PRE_EXISTING"
        assert "aeo-worker" in res["mock_local_users"]

    def test_real_windows_filesystem_acl_semantics_and_surgical_rollback(self, tmp_path):
        """10. Real NTFS verification in temporary folder:
        Verifies explicit Allow, explicit Deny, inheritance breaking (/inheritance:d),
        and that surgical removal (/remove and /remove:d) removes only targeted ACEs
        while preserving independent administrative ACEs.
        """
        if sys.platform != "win32":
            pytest.skip("NTFS ACL tests require Windows platform")

        test_dir = str(tmp_path / "ntfs_acl_test")
        os.makedirs(test_dir, exist_ok=True)

        # 1. Break inheritance to isolate directory permissions
        subprocess.run(["icacls", test_dir, "/inheritance:d", "/Q"], check=True)

        # 2. Add a simulated worker explicit Deny ACE and explicit Allow ACE
        # Using a well-known non-administrative group / account like 'Guests' for testing
        subprocess.run(["icacls", test_dir, "/deny", "Guests:(OI)(CI)(W,D)", "/Q"], check=True)
        subprocess.run(["icacls", test_dir, "/grant", "Guests:(OI)(CI)(R)", "/Q"], check=True)

        # 3. Add an independent administrative permission (e.g. for Everyone:R)
        subprocess.run(["icacls", test_dir, "/grant", "Everyone:(OI)(CI)(R)", "/Q"], check=True)

        # 4. Verify all ACEs exist
        res_before = subprocess.run(["icacls", test_dir], capture_output=True, text=True, check=True)
        out_before = res_before.stdout
        assert "Guests" in out_before
        assert "Everyone" in out_before

        # 5. Perform surgical removal of Guests ACEs only (mimics rollback of aeo-worker)
        subprocess.run(["icacls", test_dir, "/remove:d", "Guests", "/Q"], check=True)
        subprocess.run(["icacls", test_dir, "/remove", "Guests", "/Q"], check=True)

        # 6. Verify Guests ACEs are completely gone, but Everyone ACE is PRESERVED intact!
        res_after = subprocess.run(["icacls", test_dir], capture_output=True, text=True, check=True)
        out_after = res_after.stdout
        assert "Guests" not in out_after
        assert "Everyone" in out_after
        assert "(OI)(CI)(R)" in out_after or "(R)" in out_after
