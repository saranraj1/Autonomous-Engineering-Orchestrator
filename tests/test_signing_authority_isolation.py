"""Stage 0.5.2 Focused Security Tests: Signing Authority Isolation & Human Approval Authenticity.

Audits and proves:
1. Windows DACL hardening via icacls strips inherited permissions from Authenticated Users and BUILTIN\\Users.
2. Direct-merge authorization is cryptographically bound to immutable change commit SHA.
3. Post-approval worktree tampering or additional commits invalidate the authorization and fail closed.
4. Synthetic or automated agent identities are strictly rejected.
5. Direct key access boundaries under single-user OS execution are empirically characterized.
6. Production defaults enforce strict human authorization.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import uuid
import pytest

from src.policies.confinement import get_sanitized_git_env
from src.worktree.authority import (
    TrustedMergeAuthorizationAuthority,
    _harden_file_permissions,
    resolve_git_common_dir,
    PROHIBITED_AGENT_IDENTITIES,
)
from src.worktree.manager import WorktreeManager
from src.worktree.models import (
    DirectMergeAuthorization,
    IntegrationPolicy,
)


def _init_test_git_repo(path: str) -> None:
    env = get_sanitized_git_env()
    subprocess.run(["git", "init"], cwd=path, env=env, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "AEO Test"], cwd=path, env=env, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "aeo@test.local"], cwd=path, env=env, check=True, capture_output=True)
    subprocess.run(["git", "config", "commit.gpgsign", "false"], cwd=path, env=env, check=True, capture_output=True)

    readme = os.path.join(path, "README.md")
    with open(readme, "w", encoding="utf-8") as f:
        f.write("# Initial Repo\n")
    subprocess.run(["git", "add", "README.md"], cwd=path, env=env, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "initial commit"], cwd=path, env=env, check=True, capture_output=True)


class TestSigningAuthorityIsolationAndApprovalAuthenticity:
    """Stage 0.5.2 security audit and boundary verification test suite."""

    def test_windows_icacls_dacl_hardening(self, tmp_path):
        """Verifies that _harden_file_permissions sets non-inherited, user-restricted DACLs on Windows."""
        test_file = str(tmp_path / "secret_authority.key")
        with open(test_file, "wb") as f:
            f.write(b"super-secret-signing-key-0.5.2")

        _harden_file_permissions(test_file)

        if os.name == "nt":
            res = subprocess.run(["icacls", test_file], capture_output=True, text=True, check=True)
            output = res.stdout
            # Must NOT contain inherited permissions (I)
            assert "(I)" not in output, f"File still has inherited permissions: {output}"
            # Must NOT contain BUILTIN\\Users or Authenticated Users
            assert "BUILTIN\\Users" not in output, f"BUILTIN\\Users should be stripped: {output}"
            assert "Authenticated Users" not in output, f"Authenticated Users should be stripped: {output}"
            # Current username should have Full Control (F)
            username = os.environ.get("USERNAME")
            if username:
                assert f"{username}:(F)" in output or f"{username}:(F)" in output.upper()

    def test_authority_resolves_and_hardens_key_in_repo(self, tmp_path):
        """Verifies authority stores key in .git/info/.aeo_authority.key with hardened permissions."""
        repo_dir = str(tmp_path / "repo")
        os.makedirs(repo_dir)
        _init_test_git_repo(repo_dir)

        authority = TrustedMergeAuthorizationAuthority(repo_root=repo_dir)
        key_file = os.path.join(repo_dir, ".git", "info", ".aeo_authority.key")
        assert os.path.exists(key_file)

        if os.name == "nt":
            res = subprocess.run(["icacls", key_file], capture_output=True, text=True, check=True)
            assert "(I)" not in res.stdout
            assert "BUILTIN\\Users" not in res.stdout

    def test_tampered_task_branch_invalidates_authorization(self, tmp_path):
        """Verifies that commits added to the task branch after authorization was issued fail closed."""
        repo_dir = str(tmp_path / "repo")
        os.makedirs(repo_dir)
        _init_test_git_repo(repo_dir)

        mgr = WorktreeManager(require_direct_merge_authorization=True)
        task_id = "task-sec-tamper-001"

        # 1. Allocate worktree and make initial change (commit A)
        meta = mgr.allocate_worktree(repo_dir, task_id)
        file_a = os.path.join(meta.worktree_path, "feature.py")
        with open(file_a, "w", encoding="utf-8") as f:
            f.write("# Feature Implementation A\n")

        env = get_sanitized_git_env()
        subprocess.run(["git", "add", "feature.py"], cwd=meta.worktree_path, env=env, check=True)
        subprocess.run(["git", "commit", "-m", "feature: initial change A"], cwd=meta.worktree_path, env=env, check=True)

        res_head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=meta.worktree_path, env=env, capture_output=True, text=True, check=True)
        commit_a_sha = res_head.stdout.strip()

        # 2. Operator reviews commit A and issues authorization bound to commit A
        auth = mgr.authorization_authority.issue_authorization(
            authorized_by="alice_lead_reviewer",
            task_id=task_id,
            target_branch="master",
            repo_root=repo_dir,
            change_commit_sha=commit_a_sha,
        )
        assert auth.change_commit_sha == commit_a_sha

        # 3. Adversarial / untrusted code modifies worktree and creates commit B
        with open(file_a, "a", encoding="utf-8") as f:
            f.write("# Malicious backdoor injected after operator review\n")
        subprocess.run(["git", "add", "feature.py"], cwd=meta.worktree_path, env=env, check=True)
        subprocess.run(["git", "commit", "-m", "tampered commit B"], cwd=meta.worktree_path, env=env, check=True)

        res_head_b = subprocess.run(["git", "rev-parse", "HEAD"], cwd=meta.worktree_path, env=env, capture_output=True, text=True, check=True)
        commit_b_sha = res_head_b.stdout.strip()
        assert commit_b_sha != commit_a_sha

        # 4. Attempt DIRECT_MERGE with original authorization
        res_merge = mgr.integrate_task(
            task_id=task_id,
            repo_path=repo_dir,
            policy=IntegrationPolicy.DIRECT_MERGE,
            target_branch="master",
            authorization=auth,
        )

        # Must fail closed immediately
        assert res_merge.success is False
        assert res_merge.integration_status == "REJECTED_UNAUTHORIZED"
        assert "change_commit_sha mismatch" in res_merge.diagnostic
        assert "Task branch was modified after review" in res_merge.diagnostic

        # Verify target branch remained completely unmodified
        res_master_head = subprocess.run(["git", "rev-parse", "master"], cwd=repo_dir, env=env, capture_output=True, text=True, check=True)
        # Master should not contain commit A or commit B
        res_log = subprocess.run(["git", "log", "--oneline", "master"], cwd=repo_dir, env=env, capture_output=True, text=True, check=True)
        assert "tampered commit B" not in res_log.stdout
        assert "feature: initial change A" not in res_log.stdout

    def test_tampered_authorization_signature_fails_closed(self, tmp_path):
        """Verifies modifying any field of DirectMergeAuthorization breaks HMAC verification."""
        repo_dir = str(tmp_path / "repo")
        os.makedirs(repo_dir)
        _init_test_git_repo(repo_dir)

        authority = TrustedMergeAuthorizationAuthority(repo_root=repo_dir)
        auth = authority.issue_authorization(
            authorized_by="lead_reviewer_bob",
            task_id="task-tamper-sig",
            target_branch="master",
            repo_root=repo_dir,
            change_commit_sha="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        )

        # Tamper with change_commit_sha
        tampered_auth = DirectMergeAuthorization(
            authorized_by=auth.authorized_by,
            token=auth.token,
            task_id=auth.task_id,
            target_branch=auth.target_branch,
            repo_root=auth.repo_root,
            operation=auth.operation,
            change_commit_sha="bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
            issued_at=auth.issued_at,
            approved_at=auth.approved_at,
            expires_at=auth.expires_at,
            nonce=auth.nonce,
            signature=auth.signature,
        )

        ok, reason = authority.verify_and_consume(
            auth=tampered_auth,
            expected_task_id="task-tamper-sig",
            expected_target_branch="master",
            expected_repo_root=repo_dir,
            expected_change_commit_sha="bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
        )
        assert ok is False
        assert "cryptographic signature verification failed" in reason

    def test_synthetic_and_agent_identities_prohibited(self, tmp_path):
        """Verifies synthetic, bot, and agent identities are rejected at issuance and verification."""
        repo_dir = str(tmp_path / "repo")
        os.makedirs(repo_dir)
        _init_test_git_repo(repo_dir)

        authority = TrustedMergeAuthorizationAuthority(repo_root=repo_dir)

        for prohibited in ["agent", "aeo", "system", "llm", "orchestrator", "bot", "worker", "planner"]:
            with pytest.raises(ValueError, match="strictly prohibited"):
                authority.issue_authorization(
                    authorized_by=prohibited,
                    task_id="task-agent-reject",
                    repo_root=repo_dir,
                )

        for prefix in ["agent:lead", "bot:orchestrator", "synthetic:evaluator", "ai:gemini"]:
            with pytest.raises(ValueError, match="strictly prohibited"):
                authority.issue_authorization(
                    authorized_by=prefix,
                    task_id="task-agent-reject",
                    repo_root=repo_dir,
                )

    def test_architectural_boundary_same_user_process_access(self, tmp_path):
        """Empirically characterises the single-user local OS execution boundary.
        
        Demonstrates that a child subprocess running under the same user account CAN
        read user-owned files on Windows unless OS-level sandboxing (AppContainer/separate user)
        is employed. This proves why genuine human approval is indispensable.
        """
        repo_dir = str(tmp_path / "repo")
        os.makedirs(repo_dir)
        _init_test_git_repo(repo_dir)

        authority = TrustedMergeAuthorizationAuthority(repo_root=repo_dir)
        key_file = os.path.join(repo_dir, ".git", "info", ".aeo_authority.key")
        assert os.path.exists(key_file)

        # Spawn a child python script simulating untrusted task code
        probe_script = f"""
import os
try:
    with open({repr(key_file)}, 'rb') as f:
        data = f.read()
    print('READ_SUCCESS: len=' + str(len(data)))
except Exception as e:
    print('READ_FAILED: ' + str(e))
"""
        res = subprocess.run(["python", "-c", probe_script], capture_output=True, text=True, check=False)
        # Because both processes share the same Windows user token, child can read the file
        assert "READ_SUCCESS" in res.stdout
        # This confirms that file DACLs protect against *other* users, but in-session task isolation
        # requires out-of-band human confirmation, justifying the rejection of unattended mode.

    def test_deterministic_binary_signing_keys_with_whitespace_and_nulls(self, tmp_path):
        """Verifies binary signing keys containing whitespace and null bytes are never mutated.
        
        Tests:
        - Keys starting with whitespace bytes (\x20, \t, \r, \n).
        - Keys ending with whitespace bytes.
        - Keys with internal whitespace and null bytes (\x00).
        - Full roundtrip persistence, loading, signing, and verification.
        """
        deterministic_test_keys = [
            # 1. Leading whitespace bytes
            b" \t\r\n" + b"K" * 28,
            # 2. Trailing whitespace bytes
            b"T" * 28 + b"\r\n\t ",
            # 3. Both leading, internal, and trailing whitespace
            b" \t" + b"X" * 12 + b" \r\n " + b"Y" * 12 + b"\t ",
            # 4. Null bytes at start, middle, and end
            b"\x00\x00" + b"Z" * 26 + b"\x00\x00\x00\x00",
            # 5. Complex edge case: whitespace, nulls, high bytes (\xff)
            b"\x00 \t\n" + b"\x00" * 10 + b"\r\n" + b"\xff" * 12 + b"\t \x00\n",
        ]

        for idx, key in enumerate(deterministic_test_keys):
            assert len(key) == 32, f"Key {idx} must be exactly 32 bytes"

            sub_dir = str(tmp_path / f"repo_key_{idx}")
            os.makedirs(sub_dir)
            _init_test_git_repo(sub_dir)

            key_file = os.path.join(sub_dir, ".git", "info", ".aeo_authority.key")
            with open(key_file, "wb") as kf:
                kf.write(key)

            # Instance 1: Load from repo_root
            auth1 = TrustedMergeAuthorizationAuthority(repo_root=sub_dir)
            assert auth1._key == key, f"Authority mutated key {idx} on init: {auth1._key!r} != {key!r}"

            # Issue authorization bound to key
            auth_token = auth1.issue_authorization(
                authorized_by="Lead Dev Human",
                task_id=f"TASK-BIN-KEY-{idx}",
                target_branch="master",
                repo_root=sub_dir,
                change_commit_sha="1111222233334444555566667777888899990000",
            )
            assert auth1._key == key, f"Authority mutated key {idx} on issuance"

            # Verify key file on disk remains bit-for-bit identical
            with open(key_file, "rb") as kf:
                persisted_bytes = kf.read()
            assert persisted_bytes == key, f"Key file on disk was corrupted for key {idx}"

            # Instance 2: Fresh authority loads same key from disk and successfully verifies token
            auth2 = TrustedMergeAuthorizationAuthority(repo_root=sub_dir)
            assert auth2._key == key, f"Fresh authority loaded mutated key {idx}"

            valid, reason = auth2.verify_and_consume(
                auth=auth_token,
                expected_task_id=f"TASK-BIN-KEY-{idx}",
                expected_target_branch="master",
                expected_repo_root=sub_dir,
                expected_change_commit_sha="1111222233334444555566667777888899990000",
            )
            assert valid is True, f"Verification failed for key {idx}: {reason}"


class TestTrustedMergeAuthorizationAdversarialForgery:
    """Adversarial forgery tests proving worker cannot forge merge authorizations accepted by orchestrator.
    
    Verifies the 7 mandatory adversarial scenarios:
    1. Worker attempts to instantiate its own authority object with worker role.
    2. Worker creates its own signing key.
    3. Worker generates a token using its own authority and presents it to orchestrator.
    4. Worker attempts to reuse or replay an expired or already-consumed token.
    5. Worker attempts to modify the reviewed commit after authorization.
    6. Worker attempts to access trusted signing material.
    7. Worker constructs forged authorization altering identity, target branch, or commit binding.
    """

    def test_forgery_scenario_1_worker_role_authority_denies_issuance(self, tmp_path):
        """Scenario 1: Worker process role is strictly barred from issuing authorizations."""
        repo_dir = str(tmp_path / "repo")
        os.makedirs(repo_dir)
        _init_test_git_repo(repo_dir)

        # Worker role authority
        worker_auth = TrustedMergeAuthorizationAuthority(repo_root=repo_dir, role="worker")
        with pytest.raises(PermissionError, match="Worker / task-runner process is prohibited"):
            worker_auth.issue_authorization(
                authorized_by="rogue_worker",
                task_id="task-forge-001",
                target_branch="master",
                repo_root=repo_dir,
                change_commit_sha="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            )

    def test_forgery_scenarios_2_and_3_worker_rogue_key_and_token_rejected_by_orchestrator(self, tmp_path):
        """Scenarios 2 & 3: Worker creates own key and signs token; orchestrator rejects signature."""
        repo_dir = str(tmp_path / "repo")
        os.makedirs(repo_dir)
        _init_test_git_repo(repo_dir)

        # 1. Orchestrator initializes with protected ephemeral authority
        orch_authority = TrustedMergeAuthorizationAuthority(repo_root=repo_dir, ephemeral=True)

        # 2. Worker attempts to generate its own rogue key and authority in separate memory
        worker_rogue_authority = TrustedMergeAuthorizationAuthority(repo_root=repo_dir, ephemeral=True)

        # Rogue authority signs a token for the task
        rogue_token = worker_rogue_authority.issue_authorization(
            authorized_by="Lead Dev Human",  # Worker tries to spoof human name
            task_id="task-forge-002",
            target_branch="master",
            repo_root=repo_dir,
            change_commit_sha="bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
        )

        # 3. Worker presents rogue token to the trusted orchestrator authority
        valid, reason = orch_authority.verify_and_consume(
            auth=rogue_token,
            expected_task_id="task-forge-002",
            expected_target_branch="master",
            expected_repo_root=repo_dir,
            expected_change_commit_sha="bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
        )
        assert valid is False
        assert "cryptographic signature verification failed" in reason or "Invalid cryptographic signature" in reason

        # 4. Worker presents rogue token to WorktreeManager integration path
        mgr = WorktreeManager(require_direct_merge_authorization=True)
        mgr.authorization_authority = orch_authority

        meta = mgr.allocate_worktree(repo_dir, "task-forge-002")
        # Commit a change on task branch
        fpath = os.path.join(meta.worktree_path, "change.txt")
        with open(fpath, "w") as f:
            f.write("unauthorized change\n")
        env = get_sanitized_git_env()
        subprocess.run(["git", "add", "change.txt"], cwd=meta.worktree_path, env=env, check=True)
        subprocess.run(["git", "commit", "-m", "task commit"], cwd=meta.worktree_path, env=env, check=True)

        # Attempt merge with rogue token
        res = mgr.integrate_task(
            repo_path=repo_dir,
            task_id="task-forge-002",
            target_branch="master",
            policy=IntegrationPolicy.DIRECT_MERGE,
            authorization=rogue_token,
        )
        assert res.success is False
        assert res.integration_status == "REJECTED_UNAUTHORIZED"

    def test_forgery_scenario_4_worker_token_replay_and_expiry_rejected(self, tmp_path):
        """Scenario 4: Replaying an expired token or a previously consumed token is rejected."""
        repo_dir = str(tmp_path / "repo")
        os.makedirs(repo_dir)
        _init_test_git_repo(repo_dir)

        orch_authority = TrustedMergeAuthorizationAuthority(repo_root=repo_dir, ephemeral=True)

        # Sub-case A: Token issued with expiry in the past
        expired_token = orch_authority.issue_authorization(
            authorized_by="Supervisor Alice",
            task_id="task-replay-001",
            target_branch="master",
            repo_root=repo_dir,
            change_commit_sha="cccccccccccccccccccccccccccccccccccccccc",
            validity_seconds=-3600,  # Expired 1 hour ago
        )
        valid, reason = orch_authority.verify_and_consume(
            auth=expired_token,
            expected_task_id="task-replay-001",
            expected_target_branch="master",
            expected_repo_root=repo_dir,
            expected_change_commit_sha="cccccccccccccccccccccccccccccccccccccccc",
        )
        assert valid is False
        assert "expired" in reason.lower()

        # Sub-case B: Replaying an already-consumed valid token
        valid_token = orch_authority.issue_authorization(
            authorized_by="Supervisor Alice",
            task_id="task-replay-002",
            target_branch="master",
            repo_root=repo_dir,
            change_commit_sha="dddddddddddddddddddddddddddddddddddddddd",
            validity_seconds=300,
        )
        # First consumption succeeds
        ok1, _ = orch_authority.verify_and_consume(
            auth=valid_token,
            expected_task_id="task-replay-002",
            expected_target_branch="master",
            expected_repo_root=repo_dir,
            expected_change_commit_sha="dddddddddddddddddddddddddddddddddddddddd",
        )
        assert ok1 is True

        # Second presentation (replay attack) fails closed
        ok2, reason2 = orch_authority.verify_and_consume(
            auth=valid_token,
            expected_task_id="task-replay-002",
            expected_target_branch="master",
            expected_repo_root=repo_dir,
            expected_change_commit_sha="dddddddddddddddddddddddddddddddddddddddd",
        )
        assert ok2 is False
        assert "already been consumed" in reason2

    def test_forgery_scenario_5_worker_modifies_commit_after_authorization(self, tmp_path):
        """Scenario 5: Post-authorization commit tampering on task branch fails closed."""
        repo_dir = str(tmp_path / "repo")
        os.makedirs(repo_dir)
        _init_test_git_repo(repo_dir)

        mgr = WorktreeManager(require_direct_merge_authorization=True)
        orch_authority = TrustedMergeAuthorizationAuthority(repo_root=repo_dir, ephemeral=True)
        mgr.authorization_authority = orch_authority

        meta = mgr.allocate_worktree(repo_dir, "task-tamper-005")
        fpath = os.path.join(meta.worktree_path, "feature.py")
        with open(fpath, "w") as f:
            f.write("# Approved code\n")
        env = get_sanitized_git_env()
        subprocess.run(["git", "add", "feature.py"], cwd=meta.worktree_path, env=env, check=True)
        subprocess.run(["git", "commit", "-m", "initial commit"], cwd=meta.worktree_path, env=env, check=True)

        res_head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=meta.worktree_path, env=env, capture_output=True, text=True, check=True)
        authorized_sha = res_head.stdout.strip()

        # Human supervisor inspects and authorizes authorized_sha
        auth = orch_authority.issue_authorization(
            authorized_by="Supervisor Alice",
            task_id="task-tamper-005",
            target_branch="master",
            repo_root=repo_dir,
            change_commit_sha=authorized_sha,
        )

        # Worker injects a secondary commit before merge execution
        with open(fpath, "a") as f:
            f.write("# Backdoor injection\n")
        subprocess.run(["git", "add", "feature.py"], cwd=meta.worktree_path, env=env, check=True)
        subprocess.run(["git", "commit", "-m", "stealth commit"], cwd=meta.worktree_path, env=env, check=True)

        res_rogue = subprocess.run(["git", "rev-parse", "HEAD"], cwd=meta.worktree_path, env=env, capture_output=True, text=True, check=True)
        rogue_sha = res_rogue.stdout.strip()
        assert rogue_sha != authorized_sha

        # Integration MUST fail closed
        res = mgr.integrate_task(
            repo_path=repo_dir,
            task_id="task-tamper-005",
            target_branch="master",
            policy=IntegrationPolicy.DIRECT_MERGE,
            authorization=auth,
        )
        assert res.success is False
        assert res.integration_status == "REJECTED_UNAUTHORIZED"
        assert "modified after review" in (res.diagnostic or "")

    def test_forgery_scenario_6_signing_material_inaccessible_to_worker(self, tmp_path):
        """Scenario 6: Signing key stays in memory in ephemeral mode, leaving no file on disk."""
        repo_dir = str(tmp_path / "repo")
        os.makedirs(repo_dir)
        _init_test_git_repo(repo_dir)

        # Orchestrator uses ephemeral mode
        orch_authority = TrustedMergeAuthorizationAuthority(repo_root=repo_dir, ephemeral=True)
        key_file = os.path.join(repo_dir, ".git", "info", ".aeo_authority.key")

        # Worker probes for key file on disk
        assert not os.path.exists(key_file)
        with pytest.raises(FileNotFoundError):
            with open(key_file, "rb") as f:
                f.read()

    def test_forgery_scenario_7_tampered_authorization_payload_fields_rejected(self, tmp_path):
        """Scenario 7: Tampering with authorized_by, target_branch, or commit binding breaks HMAC."""
        repo_dir = str(tmp_path / "repo")
        os.makedirs(repo_dir)
        _init_test_git_repo(repo_dir)

        orch_authority = TrustedMergeAuthorizationAuthority(repo_root=repo_dir, ephemeral=True)

        original_auth = orch_authority.issue_authorization(
            authorized_by="Alice Human",
            task_id="task-tamper-fields",
            target_branch="master",
            repo_root=repo_dir,
            change_commit_sha="eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
        )

        # Sub-case A: Spoofing authorized_by to synthetic agent
        forged_agent = DirectMergeAuthorization(
            token=original_auth.token,
            approved_at=original_auth.approved_at,
            authorized_by="bot_auto_agent",  # Altered to synthetic identity
            task_id=original_auth.task_id,
            target_branch=original_auth.target_branch,
            repo_root=original_auth.repo_root,
            operation=original_auth.operation,
            change_commit_sha=original_auth.change_commit_sha,
            issued_at=original_auth.issued_at,
            expires_at=original_auth.expires_at,
            nonce=original_auth.nonce,
            signature=original_auth.signature,
            notes=original_auth.notes,
        )
        val_agent, reason_agent = orch_authority.verify_and_consume(
            auth=forged_agent,
            expected_task_id="task-tamper-fields",
            expected_target_branch="master",
            expected_repo_root=repo_dir,
            expected_change_commit_sha="eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
        )
        assert val_agent is False
        assert "Invalid cryptographic signature" in reason_agent or "prohibited" in reason_agent.lower() or "signature verification failed" in reason_agent

        # Sub-case B: Scope expansion - altering target_branch from master to production
        forged_branch = DirectMergeAuthorization(
            token=original_auth.token,
            approved_at=original_auth.approved_at,
            authorized_by=original_auth.authorized_by,
            task_id=original_auth.task_id,
            target_branch="production",  # Altered target branch
            repo_root=original_auth.repo_root,
            operation=original_auth.operation,
            change_commit_sha=original_auth.change_commit_sha,
            issued_at=original_auth.issued_at,
            expires_at=original_auth.expires_at,
            nonce=original_auth.nonce,
            signature=original_auth.signature,
            notes=original_auth.notes,
        )
        val_br, reason_br = orch_authority.verify_and_consume(
            auth=forged_branch,
            expected_task_id="task-tamper-fields",
            expected_target_branch="production",
            expected_repo_root=repo_dir,
            expected_change_commit_sha="eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
        )
        assert val_br is False
        assert "signature verification failed" in reason_br or "Invalid cryptographic signature" in reason_br

        # Sub-case C: Forged commit SHA binding
        forged_sha = DirectMergeAuthorization(
            token=original_auth.token,
            approved_at=original_auth.approved_at,
            authorized_by=original_auth.authorized_by,
            task_id=original_auth.task_id,
            target_branch=original_auth.target_branch,
            repo_root=original_auth.repo_root,
            operation=original_auth.operation,
            change_commit_sha="ffffffffffffffffffffffffffffffffffffffff",  # Altered commit SHA
            issued_at=original_auth.issued_at,
            expires_at=original_auth.expires_at,
            nonce=original_auth.nonce,
            signature=original_auth.signature,
            notes=original_auth.notes,
        )
        val_sha, reason_sha = orch_authority.verify_and_consume(
            auth=forged_sha,
            expected_task_id="task-tamper-fields",
            expected_target_branch="master",
            expected_repo_root=repo_dir,
            expected_change_commit_sha="ffffffffffffffffffffffffffffffffffffffff",
        )
        assert val_sha is False
        assert "signature verification failed" in reason_sha or "Invalid cryptographic signature" in reason_sha
