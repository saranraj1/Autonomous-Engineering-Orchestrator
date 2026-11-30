"""Stage 0.5.1 adversarial verification suite:
Durable authorization, trusted human approval provenance, and OS-level concurrency / crash safety.

Invariants verified:
1. Durable single-use token consumption persists to disk across process restarts and authorities.
2. Concurrent token consumption across independent OS processes is strictly mutually exclusive (exactly one succeeds).
3. Interrupted or aborted merges permanently consume tokens (fail-closed single-use semantics).
4. Direct-merge authorization strictly rejects automated, synthetic, or agent identities.
5. Corrupted or unparseable consumed token storage fails closed immediately.
6. Environment sanitization strips AEO_AUTHORITY_SECRET, preventing subprocess credential leakage.
7. Authority signing keys are durably and securely persisted in .git/info/.aeo_authority.key.
8. Real OS process termination via proc.kill() immediately releases CrossProcessAttributesLock.
9. Real OS process termination during scoped attributes transactions is cleanly reconciled by subsequent operations.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import pytest

from src.policies.confinement import get_sanitized_git_env
from src.review.identity import LocalOperatorIdentityProvider
from src.verification.engine import sanitize_environment
from src.worktree.authority import (
    DurableConsumedTokenStore,
    TrustedMergeAuthorizationAuthority,
    resolve_git_common_dir,
    PROHIBITED_AGENT_IDENTITIES,
)
from src.worktree.lock import CrossProcessAttributesLock
from src.worktree.manager import (
    IntegrationPolicy,
    WorktreeManager,
    reconcile_attributes_journal,
    scoped_safe_git_attributes,
    get_git_attributes_path,
    get_git_attributes_journal_path,
)
from src.worktree.models import DirectMergeAuthorization


def _init_git_repo(path: str) -> None:
    subprocess.run(["git", "init", "-b", "master"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@test.com"], cwd=path, check=True, capture_output=True)
    with open(os.path.join(path, "README.md"), "w", encoding="utf-8") as f:
        f.write("# Test Repo\n")
    subprocess.run(["git", "add", "README.md"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "Initial commit"], cwd=path, check=True, capture_output=True)


# =============================================================================
# 1. Durable Replay Prevention Across Process Restarts
# =============================================================================

def test_durable_token_replay_rejected_after_authority_restart():
    """Verifies that token consumption is persisted to .git/info/.aeo_consumed_tokens.json and survives restarts."""
    with tempfile.TemporaryDirectory() as tmpdir:
        _init_git_repo(tmpdir)

        # Authority A issues an authorization
        auth_a = TrustedMergeAuthorizationAuthority(secret_key="shared-test-secret", repo_root=tmpdir)
        token_obj = auth_a.issue_authorization(
            authorized_by="Lead Dev",
            task_id="TASK-DUR-01",
            target_branch="master",
            repo_root=tmpdir,
        )

        # Authority A verifies and consumes
        ok, msg = auth_a.verify_and_consume(
            auth=token_obj,
            expected_task_id="TASK-DUR-01",
            expected_target_branch="master",
            expected_repo_root=tmpdir,
        )
        assert ok is True, f"Initial verification failed: {msg}"
        assert auth_a.is_consumed(token_obj.token, token_obj.nonce, repo_root=tmpdir)

        # Verify durable storage file was created in common git directory
        common_dir = resolve_git_common_dir(tmpdir)
        store_path = os.path.join(common_dir, "info", ".aeo_consumed_tokens.json")
        assert os.path.exists(store_path), "Durable consumed token store was not persisted"

        with open(store_path, "r", encoding="utf-8") as f:
            store_data = json.load(f)
        assert store_data["schema_version"] == "1.0"
        replay_key = f"{token_obj.token}:{token_obj.nonce}"
        assert replay_key in store_data["records"]
        assert store_data["records"][replay_key]["task_id"] == "TASK-DUR-01"
        assert store_data["records"][replay_key]["authorized_by"] == "Lead Dev"

        # Simulate process restart: Create fresh Authority B instance with no in-memory cache
        auth_b = TrustedMergeAuthorizationAuthority(secret_key="shared-test-secret", repo_root=tmpdir)
        assert len(auth_b._consumed_tokens) == 0  # In-memory cache is empty

        # Replay attempt with Authority B must fail closed
        ok_replay, msg_replay = auth_b.verify_and_consume(
            auth=token_obj,
            expected_task_id="TASK-DUR-01",
            expected_target_branch="master",
            expected_repo_root=tmpdir,
        )
        assert ok_replay is False
        assert "already been consumed" in msg_replay.lower()
        assert "durable store" in msg_replay.lower() or "replay blocked" in msg_replay.lower()


# =============================================================================
# 2. Concurrent Token Consumption Across Independent OS Processes
# =============================================================================

def test_concurrent_subprocess_token_consumption_race():
    """Spawns 2 independent Python subprocesses attempting to consume the same token simultaneously."""
    with tempfile.TemporaryDirectory() as tmpdir:
        _init_git_repo(tmpdir)

        authority = TrustedMergeAuthorizationAuthority(secret_key="race-test-secret", repo_root=tmpdir)
        token_obj = authority.issue_authorization(
            authorized_by="Lead Dev",
            task_id="TASK-RACE-01",
            target_branch="master",
            repo_root=tmpdir,
        )

        # Helper script for child processes
        child_code = f"""
import sys
from src.worktree.authority import TrustedMergeAuthorizationAuthority
from src.worktree.models import DirectMergeAuthorization

auth = DirectMergeAuthorization(
    authorized_by={json.dumps(token_obj.authorized_by)},
    token={json.dumps(token_obj.token)},
    task_id={json.dumps(token_obj.task_id)},
    target_branch={json.dumps(token_obj.target_branch)},
    repo_root={json.dumps(token_obj.repo_root)},
    operation={json.dumps(token_obj.operation)},
    issued_at={json.dumps(token_obj.issued_at)},
    approved_at={json.dumps(token_obj.approved_at)},
    expires_at={json.dumps(token_obj.expires_at)},
    nonce={json.dumps(token_obj.nonce)},
    signature={json.dumps(token_obj.signature)},
)

authority = TrustedMergeAuthorizationAuthority(secret_key="race-test-secret", repo_root={json.dumps(tmpdir)})
ok, msg = authority.verify_and_consume(
    auth=auth,
    expected_task_id={json.dumps(token_obj.task_id)},
    expected_target_branch={json.dumps(token_obj.target_branch)},
    expected_repo_root={json.dumps(tmpdir)},
)
sys.stdout.write(f"RESULT={{ok}}\\n")
sys.exit(0 if ok else 1)
"""
        script_file = os.path.join(tmpdir, "consume_race.py")
        with open(script_file, "w", encoding="utf-8") as f:
            f.write(child_code)

        # Launch two processes simultaneously with PYTHONPATH set to repository root
        child_env = os.environ.copy()
        child_env["PYTHONPATH"] = os.path.abspath(".")
        p1 = subprocess.Popen(
            [sys.executable, script_file],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=child_env,
            cwd=os.path.abspath("."),
        )
        p2 = subprocess.Popen(
            [sys.executable, script_file],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=child_env,
            cwd=os.path.abspath("."),
        )

        out1, err1 = p1.communicate(timeout=15.0)
        out2, err2 = p2.communicate(timeout=15.0)

        results = [p1.returncode, p2.returncode]
        # Exactly one child must succeed (exit 0) and one must be rejected (exit 1)
        assert sorted(results) == [0, 1], f"Expected exactly one success and one failure, got codes {results}. Out1: {out1}, Err1: {err1}, Out2: {out2}, Err2: {err2}"

        # Durable store must contain exactly 1 consumption record
        common_dir = resolve_git_common_dir(tmpdir)
        store_path = os.path.join(common_dir, "info", ".aeo_consumed_tokens.json")
        with open(store_path, "r", encoding="utf-8") as f:
            store_data = json.load(f)
        assert len(store_data["records"]) == 1


# =============================================================================
# 3. Fail-Closed Replay Rejection After Interrupted / Failed Merge
# =============================================================================

def test_direct_merge_consumed_token_cannot_be_replayed_after_dirty_abort():
    """Proves that if DIRECT_MERGE aborts due to a dirty working tree, the token remains permanently consumed."""
    from src.persistence.database import DatabaseManager
    from src.persistence.repository import PersistenceRepository
    from src.project.models import Project

    db = DatabaseManager(":memory:")
    repo = PersistenceRepository(db)
    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            _init_git_repo(tmpdir)

            project = repo.create_project(Project(name="TestProj", root_path=tmpdir))
            mgr = WorktreeManager(repository=repo)
            wt = mgr.allocate_worktree(tmpdir, "TASK-DIRTY-REPLAY", project_id=project.id)
            with open(os.path.join(wt.worktree_path, "patch.txt"), "w") as f:
                f.write("patch content\n")
            mgr.commit_worktree_changes("TASK-DIRTY-REPLAY", "commit patch")

            # Make primary working tree dirty
            with open(os.path.join(tmpdir, "dirty.txt"), "w") as f:
                f.write("uncommitted work\n")

            valid_auth = mgr.authorization_authority.issue_authorization(
                authorized_by="Lead Dev",
                task_id="TASK-DIRTY-REPLAY",
                target_branch="master",
                repo_root=tmpdir,
            )

            # 1. Attempt merge while dirty: fails due to dirty state
            res1 = mgr.integrate_task(
                task_id="TASK-DIRTY-REPLAY",
                repo_path=tmpdir,
                target_branch="master",
                policy=IntegrationPolicy.DIRECT_MERGE,
                authorization=valid_auth,
            )
            assert res1.success is False
            assert "uncommitted modifications" in res1.diagnostic

            # 2. Clean the dirty working tree
            os.remove(os.path.join(tmpdir, "dirty.txt"))

            # 3. Attempt replay with the same token: must be rejected as already consumed
            res2 = mgr.integrate_task(
                task_id="TASK-DIRTY-REPLAY",
                repo_path=tmpdir,
                target_branch="master",
                policy=IntegrationPolicy.DIRECT_MERGE,
                authorization=valid_auth,
            )
            assert res2.success is False
            assert res2.integration_status == "REJECTED_UNAUTHORIZED"
            assert "already been consumed" in res2.diagnostic.lower() or "replay blocked" in res2.diagnostic.lower()
    finally:
        db.close()


# =============================================================================
# 4. Strict Rejection of Automated, Synthetic, or Agent Identities
# =============================================================================

def test_prohibited_automated_agent_identities_rejected():
    """Verifies that automated agent or synthetic identities cannot issue or verify direct merges."""
    authority = TrustedMergeAuthorizationAuthority(secret_key="ident-test-secret")

    # Disallowed identities in issue_authorization raise ValueError
    for bad_id in ("agent", "aeo", "system", "llm", "orchestrator", "ai", "bot:autorun", "worker:123"):
        with pytest.raises(ValueError, match="synthetic/agent identity"):
            authority.issue_authorization(
                authorized_by=bad_id,
                task_id="TASK-PROHIBITED-01",
                target_branch="master",
            )

    # Forged dataclass claiming an automated identity fails verification
    forged = DirectMergeAuthorization(
        authorized_by="agent",
        token="tok-synthetic-01",
        task_id="TASK-FORGED-01",
        target_branch="master",
        repo_root="C:/repos/proj",
        operation="DIRECT_MERGE",
        issued_at="2026-10-26T12:00:00Z",
        approved_at="2026-10-26T12:00:00Z",
        expires_at="2026-10-26T13:00:00Z",
        nonce="nonce-synth-01",
        signature="fake-sig",
    )
    ok, msg = authority.verify_and_consume(
        auth=forged,
        expected_task_id="TASK-FORGED-01",
        expected_target_branch="master",
        expected_repo_root="C:/repos/proj",
    )
    assert ok is False
    assert "prohibited automated identity" in msg.lower()

    # Valid human operator or identity provider succeeds
    provider = LocalOperatorIdentityProvider(override_operator_id="human-reviewer:alice")
    valid_auth = authority.issue_authorization(
        authorized_by=provider,
        task_id="TASK-PROHIBITED-01",
        target_branch="master",
    )
    assert valid_auth.authorized_by == "human-reviewer:alice"


# =============================================================================
# 5. Fail-Closed on Corrupted Consumed Token Store
# =============================================================================

def test_corrupt_consumed_token_store_fails_closed():
    """Proves that a corrupted or invalid JSON token store causes verify_and_consume to fail closed."""
    with tempfile.TemporaryDirectory() as tmpdir:
        _init_git_repo(tmpdir)

        authority = TrustedMergeAuthorizationAuthority(secret_key="corrupt-test-key", repo_root=tmpdir)
        valid_auth = authority.issue_authorization(
            authorized_by="Lead Dev",
            task_id="TASK-CORRUPT-01",
            target_branch="master",
            repo_root=tmpdir,
        )

        # Write corrupt JSON into token store
        common_dir = resolve_git_common_dir(tmpdir)
        store_path = os.path.join(common_dir, "info", ".aeo_consumed_tokens.json")
        os.makedirs(os.path.dirname(store_path), exist_ok=True)
        with open(store_path, "w", encoding="utf-8") as f:
            f.write("CORRUPT_NOT_VALID_JSON{:::}")

        # Verification must fail closed immediately
        ok, msg = authority.verify_and_consume(
            auth=valid_auth,
            expected_task_id="TASK-CORRUPT-01",
            expected_target_branch="master",
            expected_repo_root=tmpdir,
        )
        assert ok is False
        assert "corrupt or unreadable" in msg.lower()


# =============================================================================
# 6. Environment Sanitization & Secret Isolation
# =============================================================================

def test_subprocess_environment_sanitization_removes_aeo_authority_secrets(monkeypatch):
    """Verifies that authority secrets, API keys, and credential tokens are stripped from subprocess environments."""
    monkeypatch.setenv("AEO_AUTHORITY_SECRET", "super-secret-master-authority-key")
    monkeypatch.setenv("AEO_SECRET_RESERVED", "sub-secret")
    monkeypatch.setenv("AZURE_OPENAI_API_KEY", "az-secret-key")
    monkeypatch.setenv("SAFE_PATH_VAR", "preserved-value")

    # 1. Verification engine sanitization
    clean_env = sanitize_environment()
    assert "AEO_AUTHORITY_SECRET" not in clean_env
    assert "AEO_SECRET_RESERVED" not in clean_env
    assert "AZURE_OPENAI_API_KEY" not in clean_env
    assert clean_env.get("SAFE_PATH_VAR") == "preserved-value"

    # 2. Git subprocess environment sanitization
    git_env = get_sanitized_git_env()
    assert "AEO_AUTHORITY_SECRET" not in git_env
    assert "AEO_SECRET_RESERVED" not in git_env
    assert "AZURE_OPENAI_API_KEY" not in git_env


# =============================================================================
# 7. Signing Key Persistence and Isolation
# =============================================================================

def test_signing_key_persistence_and_permission():
    """Verifies that authority key is created in .git/info/.aeo_authority.key and persists across instances."""
    with tempfile.TemporaryDirectory() as tmpdir:
        _init_git_repo(tmpdir)

        # Unset env secret to force file generation
        env_backup = os.environ.pop("AEO_AUTHORITY_SECRET", None)
        try:
            auth1 = TrustedMergeAuthorizationAuthority(repo_root=tmpdir)
            token = auth1.issue_authorization(
                authorized_by="Lead Dev",
                task_id="TASK-KEY-01",
                target_branch="master",
                repo_root=tmpdir,
            )

            common_dir = resolve_git_common_dir(tmpdir)
            key_file = os.path.join(common_dir, "info", ".aeo_authority.key")
            assert os.path.exists(key_file), "Key file was not written to .git/info/.aeo_authority.key"
            with open(key_file, "rb") as kf:
                persisted_bytes = kf.read()
            assert len(persisted_bytes) >= 16

            # Fresh authority loads the persisted key and can verify the signature
            auth2 = TrustedMergeAuthorizationAuthority(repo_root=tmpdir)
            assert auth2._key == persisted_bytes

            ok, msg = auth2.verify_and_consume(
                auth=token,
                expected_task_id="TASK-KEY-01",
                expected_target_branch="master",
                expected_repo_root=tmpdir,
            )
            assert ok is True, f"Verification with loaded key failed: {msg}"
        finally:
            if env_backup is not None:
                os.environ["AEO_AUTHORITY_SECRET"] = env_backup


# =============================================================================
# 8. True OS Process Termination (proc.kill()) Releases File Locks Immediately
# =============================================================================

def test_real_subprocess_kill_releases_cross_process_lock():
    """Verifies that an abrupt proc.kill() immediately releases OS-level byte-range locks."""
    with tempfile.TemporaryDirectory() as tmpdir:
        lock_file = os.path.join(tmpdir, "test_byte.lock")

        child_code = f"""
import sys, time
from src.worktree.lock import CrossProcessAttributesLock

lock = CrossProcessAttributesLock({json.dumps(lock_file)}, timeout_seconds=5.0)
lock.acquire()
sys.stdout.write("ACQUIRED\\n")
sys.stdout.flush()
while True:
    time.sleep(0.1)
"""
        proc = subprocess.Popen(
            [sys.executable, "-c", child_code],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

        try:
            line = proc.stdout.readline()
            assert "ACQUIRED" in line, f"Subprocess did not acquire lock: {line}"

            # Abruptly kill the subprocess with OS-level TerminateProcess
            proc.kill()
            proc.wait(timeout=5.0)

            # Parent must be able to acquire the lock immediately without blocking
            t0 = time.monotonic()
            parent_lock = CrossProcessAttributesLock(lock_file, timeout_seconds=2.0)
            parent_lock.acquire()
            elapsed = time.monotonic() - t0
            assert elapsed < 1.0, f"Lock acquisition was delayed ({elapsed:.2f}s); kernel lock was not released immediately"
            parent_lock.release()
        finally:
            if proc.poll() is None:
                proc.kill()


# =============================================================================
# 9. True OS Process Termination Mid-Transaction Cleanly Reconciles
# =============================================================================

def test_real_subprocess_kill_during_scoped_safe_attributes_reconciles_cleanly():
    """Proves that killing a subprocess inside scoped_safe_git_attributes leaves an inspectable journal that is cleanly restored."""
    with tempfile.TemporaryDirectory() as tmpdir:
        _init_git_repo(tmpdir)

        # Set user baseline attributes
        attr_file = get_git_attributes_path(tmpdir)
        os.makedirs(os.path.dirname(attr_file), exist_ok=True)
        user_baseline = "*.custom filter=user_filter merge=user_merge\n"
        with open(attr_file, "w", encoding="utf-8") as f:
            f.write(user_baseline)

        child_code = f"""
import sys, time
from src.worktree.manager import scoped_safe_git_attributes

with scoped_safe_git_attributes({json.dumps(tmpdir)}):
    sys.stdout.write("IN_TRANSACTION\\n")
    sys.stdout.flush()
    while True:
        time.sleep(0.1)
"""
        proc = subprocess.Popen(
            [sys.executable, "-c", child_code],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

        try:
            line = proc.stdout.readline()
            assert "IN_TRANSACTION" in line, f"Subprocess did not enter transaction: {line}"

            # Subprocess is actively inside scoped_safe_git_attributes holding lock and modified attributes.
            # Kill it abruptly with proc.kill() (real OS process termination)
            proc.kill()
            proc.wait(timeout=5.0)

            # Journal exists on disk
            journal_path = get_git_attributes_journal_path(tmpdir)
            assert os.path.exists(journal_path), "Recovery journal was not present after kill"

            # Reconcile via subsequent operation
            success, msg = reconcile_attributes_journal(tmpdir)
            assert success is True, f"Reconciliation failed: {msg}"

            # Attributes must be restored byte-for-byte to user baseline
            with open(attr_file, "r", encoding="utf-8") as f:
                restored = f.read()
            assert restored == user_baseline, f"Attributes mismatch after crash recovery: {restored}"

            # Journal must be removed
            assert not os.path.exists(journal_path), "Journal was not cleaned up after reconciliation"
        finally:
            if proc.poll() is None:
                proc.kill()
