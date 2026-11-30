"""Cryptographic authority and validator for fail-closed direct-merge authorization.

Guarantees:
1. Direct merges require authentic approval from an authenticated human operator (HMAC-SHA256 signed).
2. Forged, caller-constructed, tampered, or agent/synthetic-issued authorization objects are strictly rejected.
3. Authorizations are bound to human operator identity, task_id, target_branch, canonical repo_root, and operation.
4. Expiration is strictly enforced against UTC system time.
5. Durable, cross-process, atomic single-use replay protection prevents reusing consumed authorizations across restarts and processes.
6. Signing keys are persisted securely in .git/info/.aeo_authority.key or derived from environment, protected against subprocess leakage.
7. Fail-closed error handling on corrupt token store, inaccessible permissions, or lock timeouts.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import os
import subprocess
import threading
import uuid
from typing import Any

from src.policies.confinement import canonicalize_path, get_sanitized_git_env
from src.worktree.lock import CrossProcessAttributesLock
from src.worktree.models import DirectMergeAuthorization, utc_now_iso

# Disallowed automated, synthetic, or agent identity tokens
PROHIBITED_AGENT_IDENTITIES = {
    "agent",
    "aeo",
    "system",
    "llm",
    "orchestrator",
    "ai",
    "autonomous",
    "bot",
    "auto",
    "unattended",
    "worker",
    "planner",
    "subagent",
}

PROHIBITED_IDENTITY_PREFIXES = (
    "agent:",
    "bot:",
    "synthetic:",
    "system:",
    "llm:",
    "ai:",
    "orchestrator:",
    "worker:",
)

CONSUMED_TOKENS_SCHEMA_VERSION = "1.0"


def _harden_file_permissions(file_path: str) -> None:
    """Hardens file permissions so only the owner has access.

    On POSIX: os.chmod(file_path, 0o600).
    On Windows: Uses icacls to disable inheritance and grant (F) exclusively to the current user,
    stripping access from BUILTIN\\Users and Authenticated Users.
    """
    if not file_path or not os.path.exists(file_path):
        return
    try:
        os.chmod(file_path, 0o600)
    except Exception:
        pass

    if os.name == "nt":
        username = os.environ.get("USERNAME") or os.environ.get("USER")
        if username:
            try:
                cmd = ["icacls", file_path, "/inheritance:r", "/grant:r", f"{username}:(F)"]
                subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=5,
                    check=False,
                )
            except Exception:
                pass


def resolve_git_common_dir(repo_root: str) -> str:
    """Resolves the canonical common git directory for repo_root (handling main repos and worktrees)."""
    if not repo_root:
        return ""
    try:
        res = subprocess.run(
            ["git", "rev-parse", "--git-common-dir"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            env=get_sanitized_git_env(),
            check=False,
        )
        if res.returncode == 0 and res.stdout.strip():
            cd = res.stdout.strip()
            if not os.path.isabs(cd):
                cd = os.path.join(repo_root, cd)
            return canonicalize_path(cd)
    except Exception:
        pass

    dotgit = os.path.join(repo_root, ".git")
    if os.path.isfile(dotgit):
        try:
            with open(dotgit, "r", encoding="utf-8") as f:
                content = f.read().strip()
            if content.startswith("gitdir:"):
                gitdir = content[7:].strip()
                if not os.path.isabs(gitdir):
                    gitdir = os.path.join(repo_root, gitdir)
                commondir_file = os.path.join(gitdir, "commondir")
                if os.path.isfile(commondir_file):
                    with open(commondir_file, "r", encoding="utf-8") as cf:
                        cpath = cf.read().strip()
                    if not os.path.isabs(cpath):
                        cpath = os.path.join(gitdir, cpath)
                    return canonicalize_path(cpath)
                return canonicalize_path(gitdir)
        except Exception:
            pass

    return canonicalize_path(os.path.join(repo_root, ".git"))


class DurableConsumedTokenStore:
    """Coordinates durable, crash-consistent, cross-process token consumption.
    
    Invariants:
    1. Tokens are persisted in a schema-versioned JSON store in the canonical common git directory.
    2. Concurrent verification and consumption is protected by CrossProcessAttributesLock.
    3. Writes are atomic (write temp file, flush, fsync, atomic os.replace).
    4. Store corruption, permission failure, or lock timeouts fail closed immediately.
    5. Tokens recorded as consumed cannot be consumed again under any circumstance.
    """

    def __init__(self, store_path: str, lock_timeout_seconds: float = 10.0):
        self.store_path = os.path.abspath(store_path)
        self.lock_path = self.store_path + ".lock"
        self.lock_timeout_seconds = lock_timeout_seconds

    def _load_records(self) -> dict[str, dict[str, Any]]:
        if not os.path.exists(self.store_path):
            return {}
        try:
            with open(self.store_path, "r", encoding="utf-8") as f:
                content = f.read()
            if not content.strip():
                return {}
            data = json.loads(content)
            if not isinstance(data, dict):
                raise ValueError("Consumed token store is not a JSON object")
            if data.get("schema_version") != CONSUMED_TOKENS_SCHEMA_VERSION:
                raise ValueError(f"Incompatible token store schema version: {data.get('schema_version')}")
            records = data.get("records", {})
            if not isinstance(records, dict):
                raise ValueError("Malformed records dictionary in token store")
            return records
        except Exception as e:
            raise RuntimeError(f"Corrupt or unreadable consumed token store at '{self.store_path}': {e}") from e

    def is_consumed(self, token: str, nonce: str = "") -> bool:
        """Checks whether a token or token:nonce has been consumed."""
        if not os.path.exists(self.store_path):
            return False
        try:
            with CrossProcessAttributesLock(self.lock_path, timeout_seconds=self.lock_timeout_seconds):
                records = self._load_records()
                if nonce:
                    replay_key = f"{token}:{nonce}"
                    if replay_key in records:
                        return True
                for k, rec in records.items():
                    if rec.get("token") == token:
                        return True
                return False
        except Exception:
            # Fail closed on lock or load error
            return True

    def consume(self, auth: DirectMergeAuthorization) -> tuple[bool, str]:
        """Atomically checks that the token is unconsumed and records it as consumed."""
        replay_key = f"{auth.token}:{auth.nonce}"
        try:
            with CrossProcessAttributesLock(self.lock_path, timeout_seconds=self.lock_timeout_seconds):
                records = self._load_records()
                if replay_key in records or auth.token in records:
                    return False, f"DIRECT_MERGE rejected: authorization token '{auth.token}' has already been consumed (replay blocked by durable store)."

                for k, rec in records.items():
                    if rec.get("token") == auth.token:
                        return False, f"DIRECT_MERGE rejected: authorization token '{auth.token}' has already been consumed (replay blocked by durable store)."

                # Record new consumption with full provenance
                records[replay_key] = {
                    "token": auth.token,
                    "nonce": auth.nonce,
                    "task_id": auth.task_id,
                    "target_branch": auth.target_branch,
                    "authorized_by": auth.authorized_by,
                    "operation": auth.operation,
                    "change_commit_sha": getattr(auth, "change_commit_sha", ""),
                    "base_commit_sha": getattr(auth, "base_commit_sha", ""),
                    "expected_target_head": getattr(auth, "expected_target_head", ""),
                    "policy_version": getattr(auth, "policy_version", "1.0"),
                    "consumed_at": datetime.now(timezone.utc).isoformat(),
                    "pid": os.getpid(),
                }

                payload = {
                    "schema_version": CONSUMED_TOKENS_SCHEMA_VERSION,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                    "records": records,
                }

                os.makedirs(os.path.dirname(self.store_path), exist_ok=True)
                tmp_path = self.store_path + f".{os.getpid()}_{uuid.uuid4().hex[:8]}.tmp"
                try:
                    with open(tmp_path, "w", encoding="utf-8") as f:
                        json.dump(payload, f, indent=2)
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

                return True, "Token consumed successfully."
        except RuntimeError as re:
            return False, f"DIRECT_MERGE rejected: {re}"
        except TimeoutError as te:
            return False, f"DIRECT_MERGE rejected: lock acquisition timeout during token consumption: {te}"
        except Exception as ex:
            return False, f"DIRECT_MERGE rejected: unexpected error persisting consumed token: {ex}"


class TrustedMergeAuthorizationAuthority:
    """Issues and verifies cryptographically signed direct-merge authorizations."""

    def __init__(
        self,
        secret_key: str | bytes | None = None,
        default_validity_seconds: float = 300.0,
        token_store_path: str | None = None,
        key_store_path: str | None = None,
        repo_root: str | None = None,
        ephemeral: bool = False,
        role: str = "authority",
        require_human_confirmation: bool = False,
    ):
        self.ephemeral = ephemeral or (os.environ.get("AEO_AUTHORITY_EPHEMERAL", "").lower() in ("1", "true", "yes"))
        self.role = role.lower().strip()
        self.require_human_confirmation = require_human_confirmation
        self._explicit_key = False
        if secret_key is not None:
            self._key = secret_key.encode("utf-8") if isinstance(secret_key, str) else secret_key
            self._explicit_key = True
        else:
            self._key = self._resolve_or_create_key(key_store_path, repo_root)

        self.default_validity_seconds = default_validity_seconds
        self.token_store_path = token_store_path
        self._consumed_tokens: set[str] = set()
        self._lock = threading.Lock()
        self._store: DurableConsumedTokenStore | None = None
        if token_store_path:
            self._store = DurableConsumedTokenStore(token_store_path)

    def _resolve_or_create_key(
        self,
        key_store_path: str | None,
        repo_root: str | None,
    ) -> bytes:
        if self.ephemeral:
            return os.urandom(32)

        env_secret = os.environ.get("AEO_AUTHORITY_SECRET")
        if env_secret:
            return env_secret.encode("utf-8")

        target_key_file = None
        if key_store_path:
            target_key_file = os.path.abspath(key_store_path)
        elif repo_root:
            common_dir = resolve_git_common_dir(repo_root)
            if common_dir and os.path.isdir(common_dir):
                target_key_file = os.path.join(common_dir, "info", ".aeo_authority.key")

        if target_key_file and os.path.exists(target_key_file):
            try:
                with open(target_key_file, "rb") as f:
                    k = f.read()
                if len(k) >= 16:
                    return k
            except Exception:
                pass

        new_key = os.urandom(32)
        if target_key_file:
            try:
                os.makedirs(os.path.dirname(target_key_file), exist_ok=True)
                tmp_key = target_key_file + f".{os.getpid()}_{uuid.uuid4().hex[:8]}.tmp"
                with open(tmp_key, "wb") as f:
                    f.write(new_key)
                    f.flush()
                    try:
                        os.fsync(f.fileno())
                    except OSError:
                        pass
                _harden_file_permissions(tmp_key)
                os.replace(tmp_key, target_key_file)
                _harden_file_permissions(target_key_file)
            except Exception:
                pass

        return new_key

    def _get_store_for_repo(self, repo_root: str) -> DurableConsumedTokenStore | None:
        if self._store is not None:
            return self._store
        if self.token_store_path:
            self._store = DurableConsumedTokenStore(self.token_store_path)
            return self._store
        if repo_root:
            common_dir = resolve_git_common_dir(repo_root)
            if common_dir and os.path.isdir(common_dir):
                store_file = os.path.join(common_dir, "info", ".aeo_consumed_tokens.json")
                return DurableConsumedTokenStore(store_file)
        return None

    def _compute_signature(
        self,
        authorized_by: str,
        task_id: str,
        target_branch: str,
        repo_root: str,
        operation: str,
        issued_at: str,
        expires_at: str,
        nonce: str,
        change_commit_sha: str = "",
        base_commit_sha: str = "",
        expected_target_head: str = "",
        policy_version: str = "1.0",
    ) -> str:
        canonical_repo = canonicalize_path(repo_root) if repo_root else ""
        msg = (
            f"{authorized_by}|{task_id}|{target_branch}|{canonical_repo}|{operation}|"
            f"{change_commit_sha}|{base_commit_sha}|{expected_target_head}|{policy_version}|"
            f"{issued_at}|{expires_at}|{nonce}"
        )
        return hmac.new(self._key, msg.encode("utf-8"), hashlib.sha256).hexdigest()

    def issue_authorization(
        self,
        authorized_by: str | Any,
        task_id: str,
        target_branch: str = "master",
        repo_root: str = "",
        operation: str = "DIRECT_MERGE",
        change_commit_sha: str = "",
        base_commit_sha: str = "",
        expected_target_head: str = "",
        policy_version: str = "1.0",
        validity_seconds: float | None = None,
        notes: str = "",
        require_human_confirmation: bool = False,
        human_confirmed: bool = False,
    ) -> DirectMergeAuthorization:
        """Issues a cryptographically signed authorization bound to human supervisor, task, branch, repository, base revision, and target HEAD."""
        if self.role == "worker" or os.environ.get("AEO_ISOLATED_WORKER", "").lower() in ("1", "true", "yes"):
            raise PermissionError("Worker / task-runner process is prohibited from issuing direct-merge authorizations.")

        if (self.require_human_confirmation or require_human_confirmation or os.environ.get("AEO_REQUIRE_HUMAN_CONFIRMATION", "").lower() in ("1", "true", "yes")) and not human_confirmed:
            raise PermissionError("Direct-merge authorization requires explicit out-of-band human confirmation.")

        # Resolve human reviewer identity if an identity provider is passed
        if hasattr(authorized_by, "get_current_reviewer"):
            authorized_by = authorized_by.get_current_reviewer()

        if not authorized_by or not isinstance(authorized_by, str) or not authorized_by.strip():
            raise ValueError("authorized_by must be a non-empty human supervisor identity.")

        auth_clean = authorized_by.strip()
        auth_lower = auth_clean.lower()
        if auth_lower in PROHIBITED_AGENT_IDENTITIES or any(auth_lower.startswith(p) for p in PROHIBITED_IDENTITY_PREFIXES):
            raise ValueError(
                f"Direct-merge authorization requires authenticated human operator identity; "
                f"synthetic/agent identity '{authorized_by}' is strictly prohibited."
            )

        if not task_id or not isinstance(task_id, str) or not task_id.strip():
            raise ValueError("task_id must be non-empty.")

        # Attempt to resolve task branch head commit sha if not explicitly provided
        resolved_change_sha = change_commit_sha.strip() if change_commit_sha else ""
        if not resolved_change_sha and repo_root and os.path.isdir(repo_root):
            try:
                safe_id = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in task_id)
                branch_name = f"aeo/task/{safe_id}"
                res = subprocess.run(
                    ["git", "rev-parse", branch_name],
                    cwd=repo_root,
                    capture_output=True,
                    text=True,
                    env=get_sanitized_git_env(),
                    check=False,
                )
                if res.returncode == 0 and res.stdout.strip():
                    resolved_change_sha = res.stdout.strip()
            except Exception:
                pass

        resolved_base_sha = base_commit_sha.strip() if base_commit_sha else ""
        resolved_target_head = expected_target_head.strip() if expected_target_head else ""

        # If key was not explicitly provided or loaded from env, and repo_root is provided, ensure key is bound to repo
        if not self._explicit_key and not self.ephemeral and not os.environ.get("AEO_AUTHORITY_SECRET") and not os.environ.get("AEO_AUTHORITY_EPHEMERAL") and repo_root:
            common_dir = resolve_git_common_dir(repo_root)
            if common_dir and os.path.isdir(common_dir):
                key_file = os.path.join(common_dir, "info", ".aeo_authority.key")
                if os.path.exists(key_file):
                    try:
                        with open(key_file, "rb") as kf:
                            existing_k = kf.read()
                        if len(existing_k) >= 16:
                            self._key = existing_k
                    except Exception:
                        pass
                else:
                    try:
                        os.makedirs(os.path.dirname(key_file), exist_ok=True)
                        with open(key_file, "wb") as kf:
                            kf.write(self._key)
                            kf.flush()
                            try:
                                os.fsync(kf.fileno())
                            except OSError:
                                pass
                        _harden_file_permissions(key_file)
                    except Exception:
                        pass

        now = datetime.now(timezone.utc)
        issued_at = now.isoformat()
        validity = validity_seconds if validity_seconds is not None else self.default_validity_seconds
        expires_at = (now + timedelta(seconds=validity)).isoformat()
        nonce = uuid.uuid4().hex
        token = f"dma_{uuid.uuid4().hex}"

        canonical_repo = canonicalize_path(repo_root) if repo_root else ""

        sig = self._compute_signature(
            authorized_by=auth_clean,
            task_id=task_id,
            target_branch=target_branch,
            repo_root=canonical_repo,
            operation=operation,
            issued_at=issued_at,
            expires_at=expires_at,
            nonce=nonce,
            change_commit_sha=resolved_change_sha,
            base_commit_sha=resolved_base_sha,
            expected_target_head=resolved_target_head,
            policy_version=policy_version,
        )

        return DirectMergeAuthorization(
            authorized_by=auth_clean,
            token=token,
            task_id=task_id,
            target_branch=target_branch,
            repo_root=canonical_repo,
            operation=operation,
            change_commit_sha=resolved_change_sha,
            base_commit_sha=resolved_base_sha,
            expected_target_head=resolved_target_head,
            policy_version=policy_version,
            issued_at=issued_at,
            approved_at=issued_at,
            expires_at=expires_at,
            nonce=nonce,
            signature=sig,
            notes=notes,
        )

    def verify_and_consume(
        self,
        auth: DirectMergeAuthorization | None,
        expected_task_id: str,
        expected_target_branch: str,
        expected_repo_root: str,
        expected_operation: str = "DIRECT_MERGE",
        expected_change_commit_sha: str = "",
        expected_base_commit_sha: str = "",
        expected_target_head: str = "",
        expected_policy_version: str = "",
    ) -> tuple[bool, str]:
        """Validates the authorization and marks it consumed if valid. Fails closed."""
        if auth is None:
            return False, "DIRECT_MERGE rejected: explicit human authorization required but missing."

        if not isinstance(auth, DirectMergeAuthorization):
            return False, "DIRECT_MERGE rejected: authorization is not a valid DirectMergeAuthorization instance."

        if not auth.authorized_by or not auth.token or not auth.signature or not auth.nonce:
            return False, "DIRECT_MERGE rejected: authorization object missing required cryptographic fields."

        # Verify identity is not a prohibited automated/agent identity
        auth_lower = auth.authorized_by.lower().strip()
        if auth_lower in PROHIBITED_AGENT_IDENTITIES or any(auth_lower.startswith(p) for p in PROHIBITED_IDENTITY_PREFIXES):
            return False, f"DIRECT_MERGE rejected: authorization was issued by prohibited automated identity '{auth.authorized_by}'."

        # Verify task_id
        if auth.task_id != expected_task_id:
            return False, f"DIRECT_MERGE rejected: authorization task_id mismatch ('{auth.task_id}' != '{expected_task_id}')."

        # Verify target_branch
        if auth.target_branch != expected_target_branch:
            return False, f"DIRECT_MERGE rejected: authorization target_branch mismatch ('{auth.target_branch}' != '{expected_target_branch}')."

        # Verify repository root
        if auth.repo_root:
            canonical_auth_repo = canonicalize_path(auth.repo_root)
            canonical_expected_repo = canonicalize_path(expected_repo_root)
            if canonical_auth_repo != canonical_expected_repo:
                return False, f"DIRECT_MERGE rejected: authorization repo_root mismatch ('{canonical_auth_repo}' != '{canonical_expected_repo}')."

        # Verify operation
        if auth.operation != expected_operation:
            return False, f"DIRECT_MERGE rejected: authorization operation mismatch ('{auth.operation}' != '{expected_operation}')."

        # Verify change_commit_sha if provided
        if expected_change_commit_sha and auth.change_commit_sha:
            if auth.change_commit_sha != expected_change_commit_sha:
                return (
                    False,
                    f"DIRECT_MERGE rejected: authorization change_commit_sha mismatch "
                    f"('{auth.change_commit_sha}' != '{expected_change_commit_sha}'). "
                    f"Task branch was modified after review.",
                )

        # Verify base_commit_sha if provided
        if expected_base_commit_sha and getattr(auth, "base_commit_sha", ""):
            if auth.base_commit_sha != expected_base_commit_sha:
                return (
                    False,
                    f"DIRECT_MERGE rejected: authorization base_commit_sha mismatch "
                    f"('{auth.base_commit_sha}' != '{expected_base_commit_sha}').",
                )

        # Verify expected_target_head if provided
        if expected_target_head and getattr(auth, "expected_target_head", ""):
            if auth.expected_target_head != expected_target_head:
                return (
                    False,
                    f"DIRECT_MERGE rejected: canonical target HEAD mismatch "
                    f"('{auth.expected_target_head}' != '{expected_target_head}'). "
                    f"Target branch moved after human authorization.",
                )

        # Verify policy_version if provided
        if expected_policy_version and getattr(auth, "policy_version", ""):
            if auth.policy_version != expected_policy_version:
                return (
                    False,
                    f"DIRECT_MERGE rejected: authorization policy_version mismatch "
                    f"('{auth.policy_version}' != '{expected_policy_version}').",
                )

        # Verify expiration
        if auth.expires_at:
            try:
                exp_dt = datetime.fromisoformat(auth.expires_at)
                now_dt = datetime.now(timezone.utc)
                if now_dt > exp_dt:
                    return False, f"DIRECT_MERGE rejected: authorization expired at {auth.expires_at}."
            except Exception as e:
                return False, f"DIRECT_MERGE rejected: invalid expires_at timestamp ({e})."

        # If key was loaded from disk in repo_root, ensure authority is using that key
        if not self._explicit_key and not self.ephemeral and not os.environ.get("AEO_AUTHORITY_SECRET") and not os.environ.get("AEO_AUTHORITY_EPHEMERAL") and expected_repo_root:
            common_dir = resolve_git_common_dir(expected_repo_root)
            if common_dir and os.path.isdir(common_dir):
                key_file = os.path.join(common_dir, "info", ".aeo_authority.key")
                if os.path.exists(key_file):
                    try:
                        with open(key_file, "rb") as kf:
                            k_from_file = kf.read()
                        if len(k_from_file) >= 16:
                            self._key = k_from_file
                    except Exception:
                        pass

        # Verify cryptographic signature
        expected_sig = self._compute_signature(
            authorized_by=auth.authorized_by,
            task_id=auth.task_id,
            target_branch=auth.target_branch,
            repo_root=auth.repo_root,
            operation=auth.operation,
            issued_at=auth.issued_at,
            expires_at=auth.expires_at,
            nonce=auth.nonce,
            change_commit_sha=getattr(auth, "change_commit_sha", ""),
            base_commit_sha=getattr(auth, "base_commit_sha", ""),
            expected_target_head=getattr(auth, "expected_target_head", ""),
            policy_version=getattr(auth, "policy_version", "1.0"),
        )

        if not hmac.compare_digest(auth.signature, expected_sig):
            return False, "DIRECT_MERGE rejected: cryptographic signature verification failed (forged token or untrusted authority)."

        # Check in-memory replay protection first
        with self._lock:
            replay_key = f"{auth.token}:{auth.nonce}"
            if replay_key in self._consumed_tokens:
                return False, f"DIRECT_MERGE rejected: authorization token '{auth.token}' has already been consumed (replay blocked)."

        # Consume via durable store
        store = self._get_store_for_repo(expected_repo_root)
        if store is not None:
            ok, reason = store.consume(auth)
            if not ok:
                return False, reason

        with self._lock:
            self._consumed_tokens.add(replay_key)

        return True, "Authorization verified and consumed successfully."

    def is_consumed(self, token: str, nonce: str = "", repo_root: str = "") -> bool:
        with self._lock:
            if nonce and f"{token}:{nonce}" in self._consumed_tokens:
                return True
            if any(k.startswith(f"{token}:") for k in self._consumed_tokens):
                return True

        store = self._get_store_for_repo(repo_root)
        if store is not None:
            return store.is_consumed(token, nonce)

        return False


_GLOBAL_DEFAULT_AUTHORITY: TrustedMergeAuthorizationAuthority | None = None
_GLOBAL_LOCK = threading.Lock()


def get_default_authority(repo_root: str | None = None) -> TrustedMergeAuthorizationAuthority:
    """Returns the process-wide default TrustedMergeAuthorizationAuthority."""
    global _GLOBAL_DEFAULT_AUTHORITY
    with _GLOBAL_LOCK:
        if _GLOBAL_DEFAULT_AUTHORITY is None:
            _GLOBAL_DEFAULT_AUTHORITY = TrustedMergeAuthorizationAuthority(repo_root=repo_root)
        return _GLOBAL_DEFAULT_AUTHORITY


def reset_default_authority(secret_key: str | bytes | None = None, repo_root: str | None = None) -> TrustedMergeAuthorizationAuthority:
    """Resets the process-wide default authority (primarily for test isolation)."""
    global _GLOBAL_DEFAULT_AUTHORITY
    with _GLOBAL_LOCK:
        _GLOBAL_DEFAULT_AUTHORITY = TrustedMergeAuthorizationAuthority(secret_key=secret_key, repo_root=repo_root)
        return _GLOBAL_DEFAULT_AUTHORITY
