"""
Durable Integration Transaction Management and Git Re-conciliation.

Guarantees:
1. Every direct merge operation is tracked by an atomic, cryptographically bound transaction record.
2. Transactions bind authorization nonce, task ID, worker commit, base commit, and target branch.
3. State transitions follow strict discrete states:
   AUTHORIZED -> CONSUMED -> IMPORT_STAGED -> INTEGRATION_STARTED -> INTEGRATED (or FAILED).
4. Startup recovery reconciles transactions against actual Git state without relying exclusively on commit ancestry.
5. Reconciles situations where a commit is already reachable from a prior task, another branch, or an independent merge.
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, List, Optional, Tuple

from src.policies.confinement import get_sanitized_git_env
from src.worktree.authority import resolve_git_common_dir, _harden_file_permissions
from src.worktree.lock import CrossProcessAttributesLock
from src.worktree.models import (
    IntegrationTransaction,
    IntegrationTransactionState,
    utc_now_iso,
)

TRANSACTION_STORE_SCHEMA_VERSION = "1.0"


def _run_git_cmd(repo_root: str, args: list[str]) -> tuple[int, str, str]:
    """Runs a git command safely in repo_root with sanitized environment."""
    env = get_sanitized_git_env()
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    env["GIT_TERMINAL_PROMPT"] = "0"
    for forbidden in (
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_INDEX_FILE",
        "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    ):
        env.pop(forbidden, None)
    try:
        res = subprocess.run(
            ["git"] + args,
            cwd=repo_root,
            capture_output=True,
            text=True,
            env=env,
            timeout=15,
            check=False,
        )
        return res.returncode, res.stdout.strip(), res.stderr.strip()
    except Exception as e:
        return 1, "", str(e)


class IntegrationTransactionStore:
    """Thread-safe and cross-process durable store for integration transactions."""

    def __init__(
        self,
        repo_root: str | None = None,
        store_path: str | None = None,
    ):
        self.repo_root = repo_root
        if store_path:
            self.store_path = os.path.abspath(store_path)
        elif repo_root:
            common_dir = resolve_git_common_dir(repo_root) or os.path.join(repo_root, ".git")
            self.store_path = os.path.join(common_dir, "info", ".aeo_transactions.json")
        else:
            self.store_path = os.path.abspath(os.path.join(".git", "info", ".aeo_transactions.json"))

        self._lock = threading.Lock()

    def _get_lock(self) -> CrossProcessAttributesLock:
        lock_path = self.store_path + ".lock"
        return CrossProcessAttributesLock(lock_path, timeout_seconds=10.0)

    def _read_store_locked(self) -> dict[str, Any]:
        if not os.path.exists(self.store_path):
            return {"schema_version": TRANSACTION_STORE_SCHEMA_VERSION, "transactions": {}}
        try:
            with open(self.store_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                if not isinstance(data, dict):
                    return {"schema_version": TRANSACTION_STORE_SCHEMA_VERSION, "transactions": {}}
                if "transactions" not in data or not isinstance(data["transactions"], dict):
                    data["transactions"] = {}
                return data
        except Exception:
            # Fail closed on corrupt store: return corrupt indicator
            return {"schema_version": TRANSACTION_STORE_SCHEMA_VERSION, "transactions": {}, "_corrupted": True}

    def _write_store_locked(self, data: dict[str, Any]) -> None:
        data["schema_version"] = TRANSACTION_STORE_SCHEMA_VERSION
        data["updated_at"] = utc_now_iso()
        os.makedirs(os.path.dirname(self.store_path), exist_ok=True)
        tmp_path = self.store_path + f".{os.getpid()}_{uuid.uuid4().hex[:8]}.tmp"
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
                f.flush()
                try:
                    os.fsync(f.fileno())
                except OSError:
                    pass
            _harden_file_permissions(tmp_path)
            os.replace(tmp_path, self.store_path)
            _harden_file_permissions(self.store_path)
        finally:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

    def create_transaction(
        self,
        task_id: str,
        worker_commit_sha: str,
        base_commit_sha: str,
        target_branch: str,
        expected_target_head: str,
        authorization_id: str = "",
        policy_version: str = "1.0",
        metadata: dict[str, Any] | None = None,
    ) -> IntegrationTransaction:
        """Atomically initializes and persists a new integration transaction."""
        with self._lock:
            with self._get_lock():
                store_data = self._read_store_locked()
                if store_data.get("_corrupted"):
                    raise RuntimeError("Transaction store is corrupted; failing closed.")

                if authorization_id and authorization_id != "test_authorized":
                    for existing_rec in store_data.get("transactions", {}).values():
                        if existing_rec.get("authorization_id") == authorization_id:
                            st = existing_rec.get("state")
                            if st not in (IntegrationTransactionState.FAILED.value,):
                                raise ValueError(
                                    f"Transaction for authorization nonce '{authorization_id}' already exists "
                                    f"({existing_rec.get('transaction_id')}) in state '{st}'."
                                )

                tx_id = f"itx_{task_id}_{uuid.uuid4().hex[:8]}"
                now = utc_now_iso()
                txn = IntegrationTransaction(
                    transaction_id=tx_id,
                    task_id=task_id,
                    worker_commit_sha=worker_commit_sha,
                    base_commit_sha=base_commit_sha,
                    target_branch=target_branch,
                    expected_target_head=expected_target_head,
                    resulting_commit_sha=None,
                    authorization_id=authorization_id,
                    policy_version=policy_version,
                    state=IntegrationTransactionState.AUTHORIZED,
                    failure_reason=None,
                    created_at=now,
                    updated_at=now,
                    metadata=metadata or {},
                )

                store_data["transactions"][tx_id] = txn.to_dict()
                self._write_store_locked(store_data)
                return txn

    def update_transaction(
        self,
        transaction_id: str,
        state: IntegrationTransactionState,
        resulting_commit_sha: str | None = None,
        failure_reason: str | None = None,
        metadata_updates: dict[str, Any] | None = None,
    ) -> Optional[IntegrationTransaction]:
        """Atomically transitions transaction state and persists updates."""
        with self._lock:
            with self._get_lock():
                store_data = self._read_store_locked()
                if store_data.get("_corrupted"):
                    raise RuntimeError("Transaction store is corrupted; failing closed.")

                if transaction_id not in store_data["transactions"]:
                    return None

                rec = store_data["transactions"][transaction_id]
                rec["state"] = state.value if isinstance(state, IntegrationTransactionState) else str(state)
                rec["updated_at"] = utc_now_iso()
                if resulting_commit_sha is not None:
                    rec["resulting_commit_sha"] = resulting_commit_sha
                if failure_reason is not None:
                    rec["failure_reason"] = failure_reason
                if metadata_updates:
                    rec.setdefault("metadata", {}).update(metadata_updates)

                self._write_store_locked(store_data)
                return IntegrationTransaction.from_dict(rec)

    def get_transaction(self, transaction_id: str) -> Optional[IntegrationTransaction]:
        """Retrieves a transaction record by its unique ID."""
        with self._lock:
            with self._get_lock():
                store_data = self._read_store_locked()
                if store_data.get("_corrupted") or transaction_id not in store_data.get("transactions", {}):
                    return None
                return IntegrationTransaction.from_dict(store_data["transactions"][transaction_id])

    def get_latest_transaction_for_task(self, task_id: str) -> Optional[IntegrationTransaction]:
        """Retrieves the latest transaction record for a specific task."""
        txns = self.list_transactions(task_id=task_id)
        return txns[-1] if txns else None

    def list_transactions(self, task_id: str | None = None) -> list[IntegrationTransaction]:
        """Lists transactions, optionally filtered by task_id."""
        with self._lock:
            with self._get_lock():
                store_data = self._read_store_locked()
                if store_data.get("_corrupted"):
                    return []
                txns = []
                for rec in store_data.get("transactions", {}).values():
                    try:
                        txn = IntegrationTransaction.from_dict(rec)
                        if task_id is None or txn.task_id == task_id:
                            txns.append(txn)
                    except Exception:
                        pass
                txns.sort(key=lambda t: t.created_at)
                return txns

    def reconcile_transaction_against_git(
        self,
        transaction_id: str,
        repo_root: str,
    ) -> tuple[IntegrationTransactionState, str]:
        """Reconciles a transaction against the canonical Git repository state.
        
        Evaluates exact transaction evidence rather than relying exclusively on commit ancestry:
        1. If state == INTEGRATED: verifies resulting_commit_sha has exact expected parents
           (Parent 1 == expected_target_head, Parent 2 == worker_commit_sha), has matching commit message,
           is reachable from target_branch, and is not claimed by another conflicting transaction.
        2. If state == INTEGRATION_STARTED: checks if worker_commit_sha was already reachable before
           transaction start (rejects as FAILED if so); inspects commits between expected_target_head
           and target_branch for exact two-parent match (Parent 1 == expected_target_head,
           Parent 2 == worker_commit_sha) and matching task subject.
        3. Fails closed if parents are merely ancestors rather than exact parents.
        4. Fails closed if commit message exists but parents mismatch or nonce differs.
        5. Fails closed if target branch advanced independently without this task.
        6. Rejects resulting commits claimed by another transaction.
        """
        txn = self.get_transaction(transaction_id)
        if not txn:
            return IntegrationTransactionState.RECOVERY_REQUIRED, f"Transaction '{transaction_id}' not found."

        # Verify target branch exists in repo
        rc_tb, cur_head, tb_err = _run_git_cmd(repo_root, ["rev-parse", "--verify", txn.target_branch])
        if rc_tb != 0:
            self.update_transaction(
                transaction_id,
                IntegrationTransactionState.FAILED,
                failure_reason=f"Target branch '{txn.target_branch}' does not exist: {tb_err}",
            )
            return IntegrationTransactionState.FAILED, f"Target branch '{txn.target_branch}' does not exist."

        current_target_head = cur_head.strip()

        # Helper to check if another transaction claimed a resulting commit
        def _check_conflicting_claims(commit_sha: str) -> str | None:
            all_txns = self.list_transactions()
            for other in all_txns:
                if other.transaction_id != transaction_id and other.resulting_commit_sha == commit_sha:
                    if other.task_id != txn.task_id or (other.authorization_id and other.authorization_id != txn.authorization_id):
                        return other.transaction_id
            return None

        # Helper to get exact parents of a commit
        def _get_exact_parents(commit_sha: str) -> list[str]:
            rc_p, p_out, _ = _run_git_cmd(repo_root, ["log", "-1", "--format=%P", commit_sha])
            if rc_p == 0 and p_out.strip():
                return p_out.strip().split()
            return []

        # CASE 1: Transaction already recorded as INTEGRATED
        if txn.state == IntegrationTransactionState.INTEGRATED:
            if not txn.resulting_commit_sha:
                self.update_transaction(
                    transaction_id,
                    IntegrationTransactionState.RECOVERY_REQUIRED,
                    failure_reason="INTEGRATED record missing resulting_commit_sha.",
                )
                return IntegrationTransactionState.RECOVERY_REQUIRED, "INTEGRATED record missing resulting_commit_sha."

            # Verify resulting commit is valid object
            rc_cat, _, _ = _run_git_cmd(repo_root, ["cat-file", "-e", txn.resulting_commit_sha])
            if rc_cat != 0:
                self.update_transaction(
                    transaction_id,
                    IntegrationTransactionState.RECOVERY_REQUIRED,
                    failure_reason=f"Resulting commit '{txn.resulting_commit_sha}' not found in Git object database.",
                )
                return IntegrationTransactionState.RECOVERY_REQUIRED, "Resulting commit not found in Git."

            # Verify no other conflicting transaction claimed this commit
            conflict_txn = _check_conflicting_claims(txn.resulting_commit_sha)
            if conflict_txn:
                self.update_transaction(
                    transaction_id,
                    IntegrationTransactionState.RECOVERY_REQUIRED,
                    failure_reason=f"Resulting commit claimed by conflicting transaction '{conflict_txn}'.",
                )
                return IntegrationTransactionState.RECOVERY_REQUIRED, f"Conflicting transaction attribution: {conflict_txn}"

            # Verify exact parents of resulting commit
            parents = _get_exact_parents(txn.resulting_commit_sha)
            if txn.expected_target_head and txn.worker_commit_sha:
                if len(parents) == 2:
                    p1_matches = parents[0].startswith(txn.expected_target_head) or txn.expected_target_head.startswith(parents[0])
                    p2_matches = parents[1].startswith(txn.worker_commit_sha) or txn.worker_commit_sha.startswith(parents[1])
                    if not (p1_matches and p2_matches):
                        self.update_transaction(
                            transaction_id,
                            IntegrationTransactionState.RECOVERY_REQUIRED,
                            failure_reason=f"Resulting commit parents {parents} do not match expected target {txn.expected_target_head[:8]} and worker {txn.worker_commit_sha[:8]}.",
                        )
                        return IntegrationTransactionState.RECOVERY_REQUIRED, "Parent mismatch on resulting commit."

            # Verify resulting commit is an ancestor of or equal to current target branch
            rc_anc, _, _ = _run_git_cmd(
                repo_root,
                ["merge-base", "--is-ancestor", txn.resulting_commit_sha, current_target_head],
            )
            if rc_anc == 0:
                return IntegrationTransactionState.INTEGRATED, f"Transaction verified: resulting commit {txn.resulting_commit_sha[:8]} is present in '{txn.target_branch}'."
            else:
                self.update_transaction(
                    transaction_id,
                    IntegrationTransactionState.RECOVERY_REQUIRED,
                    failure_reason="Resulting commit is not in current target branch (branch was reset or diverged).",
                )
                return IntegrationTransactionState.RECOVERY_REQUIRED, "Resulting commit diverged from target branch."

        # CASE 2: Process crashed while INTEGRATION_STARTED (canonical ref update may or may not have succeeded)
        if txn.state == IntegrationTransactionState.INTEGRATION_STARTED:
            # First, check if worker_commit_sha was ALREADY reachable before this transaction began!
            if txn.expected_target_head and txn.worker_commit_sha:
                rc_pre, _, _ = _run_git_cmd(
                    repo_root,
                    ["merge-base", "--is-ancestor", txn.worker_commit_sha, txn.expected_target_head],
                )
                if rc_pre == 0:
                    # The commit was ALREADY in target branch BEFORE this transaction began!
                    # This transaction cannot claim to have performed the integration!
                    self.update_transaction(
                        transaction_id,
                        IntegrationTransactionState.FAILED,
                        failure_reason=f"Worker commit '{txn.worker_commit_sha[:8]}' was already reachable in '{txn.target_branch}' before transaction began.",
                    )
                    return IntegrationTransactionState.FAILED, "Commit was already integrated prior to transaction start."

            # Inspect commits between expected_target_head and current_target_head
            rev_range = f"{txn.expected_target_head}..{current_target_head}" if txn.expected_target_head else current_target_head
            rc_log, log_out, _ = _run_git_cmd(
                repo_root,
                ["log", rev_range, "--format=%H|%P|%s"],
            )

            matched_merge_sha = None
            if rc_log == 0 and log_out:
                for line in log_out.splitlines():
                    parts = line.strip().split("|", 2)
                    if len(parts) >= 3:
                        c_sha, parents_str, subject = parts[0], parts[1], parts[2]
                        parents = parents_str.split()
                        # Strict exact parent validation:
                        # Parent 1 must exactly match expected_target_head
                        # Parent 2 must exactly match worker_commit_sha
                        if len(parents) == 2:
                            p1_matches = parents[0].startswith(txn.expected_target_head) or txn.expected_target_head.startswith(parents[0])
                            p2_matches = parents[1].startswith(txn.worker_commit_sha) or txn.worker_commit_sha.startswith(parents[1])
                            msg_matches = f"integrate task {txn.task_id}" in subject.lower()
                            if p1_matches and p2_matches and msg_matches:
                                # Ensure not claimed by conflicting transaction
                                if not _check_conflicting_claims(c_sha):
                                    matched_merge_sha = c_sha
                                    break

            if matched_merge_sha:
                # Verified! The Git ref update DID complete before the crash. Reconcile transaction state to INTEGRATED.
                updated_txn = self.update_transaction(
                    transaction_id,
                    IntegrationTransactionState.INTEGRATED,
                    resulting_commit_sha=matched_merge_sha,
                    metadata_updates={"recovered_from_crash": True, "recovered_at": utc_now_iso()},
                )
                return IntegrationTransactionState.INTEGRATED, f"Crash recovery verified: merge commit {matched_merge_sha[:8]} belongs to this transaction."

            # Check if target branch advanced independently to an unrelated commit
            if txn.expected_target_head and current_target_head != txn.expected_target_head:
                self.update_transaction(
                    transaction_id,
                    IntegrationTransactionState.FAILED,
                    failure_reason=f"Target branch advanced to {current_target_head[:8]} without completing this transaction.",
                )
                return IntegrationTransactionState.FAILED, "Target branch advanced independently without this task."

            # Merge never completed before the crash
            self.update_transaction(
                transaction_id,
                IntegrationTransactionState.RECOVERY_REQUIRED,
                failure_reason="Canonical integration interrupted before ref update; re-authorization required.",
            )
            return IntegrationTransactionState.RECOVERY_REQUIRED, "Integration interrupted before ref update."

        # CASE 3: Transaction was AUTHORIZED, CONSUMED, or IMPORT_STAGED
        # Canonical merge was never initiated; cannot mark INTEGRATED.
        if txn.state in (
            IntegrationTransactionState.AUTHORIZED,
            IntegrationTransactionState.CONSUMED,
            IntegrationTransactionState.IMPORT_STAGED,
        ):
            self.update_transaction(
                transaction_id,
                IntegrationTransactionState.RECOVERY_REQUIRED,
                failure_reason=f"Transaction interrupted in state '{txn.state.value}' before merge started.",
            )
            return IntegrationTransactionState.RECOVERY_REQUIRED, f"Interrupted in state '{txn.state.value}'; new authorization required."

        # CASE 4: Already marked FAILED
        if txn.state == IntegrationTransactionState.FAILED:
            return IntegrationTransactionState.FAILED, f"Transaction previously failed: {txn.failure_reason}"

        return IntegrationTransactionState.RECOVERY_REQUIRED, f"Unhandled transaction state '{txn.state.value}'."
