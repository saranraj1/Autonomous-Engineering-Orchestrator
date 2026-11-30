"""GitHub OAuth SSO, Signed HTTP-only Cookie / Bearer Token Auth, and PostgreSQL/SQLite RBAC Guard."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import hmac
import json
import os
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, Optional, Sequence

from fastapi import HTTPException, Request


ROLE_HIERARCHY = {
    "VIEWER": 1,
    "OPERATOR": 2,
    "REVIEWER": 3,
    "ADMIN": 4,
}


_PROCESS_EPHEMERAL_SECRET: bytes = secrets.token_bytes(32)


def is_team_auth_enabled() -> bool:
    """Returns True only when team OAuth/RBAC enforcement is explicitly enabled."""
    return os.environ.get("AEO_TEAM_AUTH_ENABLED", "false").strip().lower() in ("1", "true", "yes")


def _get_session_secret() -> bytes:
    raw = os.environ.get("AEO_SESSION_SECRET", "").strip()
    if raw:
        return raw.encode("utf-8")
    if is_team_auth_enabled():
        raise RuntimeError(
            "AEO_SESSION_SECRET must be explicitly set when AEO_TEAM_AUTH_ENABLED=true."
        )
    return _PROCESS_EPHEMERAL_SECRET


def sanitize_return_to(return_to: str | None) -> str:
    """Allows only local relative URL paths to prevent OAuth callback open redirects."""
    raw = (return_to or "").strip()
    if not raw or not raw.startswith("/") or raw.startswith("//") or "\\" in raw:
        return "/"
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme or parsed.netloc:
        return "/"
    return raw


@dataclass(frozen=True)
class AuthenticatedActor:
    """Authenticated user context bound to a request when AEO_TEAM_AUTH_ENABLED=true."""

    user_id: str
    github_login: str
    display_name: str
    org_id: str | None
    role: str
    auth_method: str  # "cookie" | "api_token" | "solo"
    avatar_url: str = ""
    token_scopes: tuple[str, ...] = ("read", "write", "admin")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "user_id": self.user_id,
            "github_login": self.github_login,
            "display_name": self.display_name,
            "org_id": self.org_id,
            "role": self.role,
            "auth_method": self.auth_method,
            "avatar_url": self.avatar_url,
        }


class GitHubOAuthManager:
    """Handles GitHub OAuth 2.0 authorization URL, code exchange, HMAC session cookies, and DB user sync."""

    AUTHORIZE_URL = "https://github.com/login/oauth/authorize"
    TOKEN_URL = "https://github.com/login/oauth/access_token"
    USER_API_URL = "https://api.github.com/user"
    COOKIE_NAME = "aeo_session"

    def __init__(
        self,
        client_id: Optional[str] = None,
        client_secret: Optional[str] = None,
        callback_url: Optional[str] = None,
        http_post_json: Any = None,
        http_get_json: Any = None,
    ) -> None:
        self.client_id = client_id or os.environ.get("AEO_GITHUB_CLIENT_ID", "").strip()
        self.client_secret = client_secret or os.environ.get("AEO_GITHUB_CLIENT_SECRET", "").strip()
        self.callback_url = callback_url or os.environ.get(
            "AEO_GITHUB_CALLBACK_URL", "http://127.0.0.1:8420/api/auth/github/callback"
        ).strip()
        self._http_post_json = http_post_json
        self._http_get_json = http_get_json

    def create_state_token(self, return_to: str = "/") -> str:
        safe_next = sanitize_return_to(return_to)
        payload = json.dumps({"nonce": secrets.token_urlsafe(12), "ts": int(time.time()), "next": safe_next})
        b64 = _b64u_encode(payload.encode("utf-8"))
        sig = hmac.new(_get_session_secret(), b64.encode("ascii"), hashlib.sha256).hexdigest()
        return f"{b64}.{sig}"

    def verify_state_token(self, state: str, max_age_seconds: int = 600) -> dict[str, Any]:
        if not state or "." not in state:
            raise ValueError("Invalid OAuth state parameter.")
        b64, sig = state.rsplit(".", 1)
        expected = hmac.new(_get_session_secret(), b64.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            raise ValueError("OAuth state signature mismatch.")
        data = json.loads(_b64u_decode(b64).decode("utf-8"))
        if int(time.time()) - int(data.get("ts", 0)) > max_age_seconds:
            raise ValueError("OAuth state expired.")
        return data

    def build_authorize_url(self, state: str) -> str:
        if not self.client_id:
            raise ValueError("AEO_GITHUB_CLIENT_ID is not configured.")
        params = urllib.parse.urlencode({
            "client_id": self.client_id,
            "redirect_uri": self.callback_url,
            "scope": "read:user user:email read:org",
            "state": state,
        })
        return f"{self.AUTHORIZE_URL}?{params}"

    def exchange_code_for_profile(self, code: str) -> dict[str, Any]:
        if not self.client_id or not self.client_secret:
            raise ValueError("GitHub OAuth credentials (AEO_GITHUB_CLIENT_ID / AEO_GITHUB_CLIENT_SECRET) missing.")

        token_payload = {
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "code": code,
            "redirect_uri": self.callback_url,
        }
        if self._http_post_json is not None:
            token_resp = self._http_post_json(self.TOKEN_URL, token_payload)
        else:
            token_resp = _urllib_json_request(self.TOKEN_URL, method="POST", body=token_payload)

        access_token = str(token_resp.get("access_token") or "").strip()
        if not access_token:
            raise ValueError(f"GitHub OAuth token exchange failed: {token_resp.get('error_description') or token_resp.get('error') or 'no access_token'}")

        headers = {"Authorization": f"Bearer {access_token}", "Accept": "application/vnd.github+json"}
        if self._http_get_json is not None:
            profile = self._http_get_json(self.USER_API_URL, headers)
        else:
            profile = _urllib_json_request(self.USER_API_URL, method="GET", headers=headers)

        return {
            "provider_user_id": str(profile.get("id") or ""),
            "github_login": str(profile.get("login") or ""),
            "display_name": str(profile.get("name") or profile.get("login") or ""),
            "avatar_url": str(profile.get("avatar_url") or ""),
            "email": str(profile.get("email") or ""),
            "access_token": access_token,
        }

    def sign_session_cookie(self, user_id: str, org_id: str, ttl_seconds: int = 86400 * 7) -> str:
        payload = json.dumps({
            "uid": user_id,
            "org_id": org_id,
            "jti": secrets.token_urlsafe(16),
            "exp": int(time.time()) + ttl_seconds,
        })
        b64 = _b64u_encode(payload.encode("utf-8"))
        sig = hmac.new(_get_session_secret(), b64.encode("ascii"), hashlib.sha256).hexdigest()
        return f"{b64}.{sig}"

    def verify_session_cookie(self, token: str) -> dict[str, Any] | None:
        if not token or "." not in token:
            return None
        b64, sig = token.rsplit(".", 1)
        expected = hmac.new(_get_session_secret(), b64.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        try:
            data = json.loads(_b64u_decode(b64).decode("utf-8"))
        except Exception:
            return None
        if int(data.get("exp", 0)) < int(time.time()):
            return None
        return data


class RBACGuard:
    """Resolves authenticated actors and enforces tenant & role permissions when AEO_TEAM_AUTH_ENABLED=true."""

    def __init__(self, repository: Any, oauth_manager: Optional[GitHubOAuthManager] = None) -> None:
        self.repository = repository
        self.oauth = oauth_manager or GitHubOAuthManager()

    def resolve_actor(self, request: Request, required_org_id: str | None = None) -> AuthenticatedActor:
        if not is_team_auth_enabled():
            return AuthenticatedActor(
                user_id="local-operator",
                github_login="local-operator",
                display_name="Local Operator",
                org_id=required_org_id,
                role="ADMIN",
                auth_method="solo",
            )

        # 1. Check Bearer API token (`aeo_tok_...`) — explicit Bearer header must never fall back to session cookie
        auth_header = request.headers.get("Authorization", "").strip()
        if auth_header.startswith("Bearer "):
            raw_token = auth_header[7:].strip()
            tok = self.repository.resolve_api_token(raw_token)
            if not tok:
                raise HTTPException(status_code=401, detail="Invalid or revoked Bearer API token.")
            target_org = required_org_id or tok["org_id"]
            if target_org != tok["org_id"]:
                raise HTTPException(status_code=403, detail="API token not authorized for target organization.")
            role = self.repository.get_user_role_in_org(tok["user_id"], target_org)
            if not role:
                raise HTTPException(status_code=403, detail="User holds no role binding in target organization.")
            user = self.repository.get_user(tok["user_id"])
            raw_scopes = tuple(str(s).strip().lower() for s in (tok.get("scopes") or ["read", "write"]) if str(s).strip())
            return AuthenticatedActor(
                user_id=tok["user_id"],
                github_login=user["github_login"] if user else tok["user_id"],
                display_name=(user.get("display_name") or user["github_login"]) if user else tok["user_id"],
                org_id=target_org,
                role=role,
                auth_method="api_token",
                avatar_url=user.get("avatar_url", "") if user else "",
                token_scopes=raw_scopes or ("read",),
            )

        # 2. Check signed HTTP-only session cookie
        cookie_val = request.cookies.get(GitHubOAuthManager.COOKIE_NAME, "")
        sess = self.oauth.verify_session_cookie(cookie_val)
        if not sess:
            raise HTTPException(status_code=401, detail="Team authentication required. Sign in via GitHub OAuth or pass an API Bearer token.")
        jti = str(sess.get("jti") or "")
        if jti and hasattr(self.repository, "is_session_jti_revoked") and self.repository.is_session_jti_revoked(jti):
            raise HTTPException(status_code=401, detail="Session has been revoked. Sign in again.")

        user_id = str(sess.get("uid") or "")
        user = self.repository.get_user(user_id)
        if not user:
            raise HTTPException(status_code=401, detail="Session references an unknown user.")

        target_org = required_org_id or str(sess.get("org_id") or "")
        role = self.repository.get_user_role_in_org(user_id, target_org) if target_org else None
        if not role:
            raise HTTPException(status_code=403, detail="Forbidden: user lacks access to organization.")

        return AuthenticatedActor(
            user_id=user_id,
            github_login=user["github_login"],
            display_name=user.get("display_name") or user["github_login"],
            org_id=target_org,
            role=role,
            auth_method="cookie",
            avatar_url=user.get("avatar_url", ""),
        )

    def require_role(
        self,
        request: Request,
        allowed_roles: Sequence[str],
        *,
        org_id: str | None = None,
        required_scope: str | None = None,
    ) -> AuthenticatedActor:
        actor = self.resolve_actor(request, required_org_id=org_id)
        if not is_team_auth_enabled():
            return actor
        if actor.role not in set(allowed_roles):
            raise HTTPException(
                status_code=403,
                detail=f"Role '{actor.role}' forbidden; requires one of {sorted(allowed_roles)}.",
            )
        if actor.auth_method == "api_token":
            eff_scope = (required_scope or ("read" if request.method.upper() in ("GET", "HEAD", "OPTIONS") else "write")).lower()
            scopes = set(actor.token_scopes)
            has_scope = (
                eff_scope in scopes
                or ("admin" in scopes)
                or (eff_scope == "read" and "write" in scopes)
            )
            if not has_scope:
                raise HTTPException(
                    status_code=403,
                    detail=f"API token lacks required '{eff_scope}' scope.",
                )
        return actor

    def enforce_project_access(
        self,
        request: Request,
        project_id: str,
        allowed_roles: Sequence[str] = ("VIEWER", "OPERATOR", "REVIEWER", "ADMIN"),
        *,
        required_scope: str | None = None,
    ) -> tuple[AuthenticatedActor, Any]:
        project = self.repository.get_project(project_id)
        if not project:
            raise HTTPException(status_code=404, detail=f"Project '{project_id}' not found.")
        actor = self.require_role(request, allowed_roles, org_id=project.org_id, required_scope=required_scope)
        if is_team_auth_enabled() and project.org_id and actor.org_id != project.org_id:
            raise HTTPException(status_code=403, detail="Cross-tenant project access denied.")
        return actor, project


def enforce_separation_of_duties(actor: AuthenticatedActor, plan_author_id: str | None) -> None:
    """When separation-of-duties is enabled in Team mode, prevents plan authors from approving their own plans."""
    if not is_team_auth_enabled():
        return
    sod = os.environ.get("AEO_REQUIRE_SEPARATION_OF_DUTIES", "true").strip().lower() in ("1", "true", "yes")
    if sod and plan_author_id and actor.user_id == plan_author_id:
        raise HTTPException(
            status_code=403,
            detail="Separation of duties violation: plan author cannot self-approve.",
        )


def _b64u_encode(raw: bytes) -> str:
    import base64
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64u_decode(s: str) -> bytes:
    import base64
    pad = "=" * ((4 - len(s) % 4) % 4)
    return base64.urlsafe_b64decode(s + pad)


def _urllib_json_request(url: str, *, method: str = "GET", body: dict[str, Any] | None = None, headers: dict[str, str] | None = None) -> dict[str, Any]:
    hdrs = {"Accept": "application/json", "User-Agent": "AEO-Control-Plane"}
    if headers:
        hdrs.update(headers)
    data = None
    if body is not None:
        hdrs["Content-Type"] = "application/json"
        data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    with urllib.request.urlopen(req, timeout=15.0) as resp:
        return json.loads(resp.read().decode("utf-8"))
