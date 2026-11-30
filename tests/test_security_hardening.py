"""Regression tests for STRIDE security remediations across auth, RBAC, webhooks, .env, SSRF, CSV, and confinement."""

from __future__ import annotations

import hashlib
import hmac
import io
import json
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import pytest

from src.cli.factory import build_orchestrator_service
from src.persistence.durability import _validate_sql_identifier
from src.policies.confinement import is_command_permitted
from src.policies.docker_sandbox import ContainerSandboxRunner
from src.runtime.provider_adapter import GeminiProviderAdapter
from src.ui_server.app import _is_loopback_host, create_ui_app
from src.ui_server.auth_github import GitHubOAuthManager, _get_session_secret, sanitize_return_to


def _stub_oauth() -> GitHubOAuthManager:
    def _post(_url, body):
        return {"access_token": f"gho_sec_{body['code']}"}

    def _get(_url, headers):
        tok = headers["Authorization"]
        if "bob" in tok:
            return {"id": 202, "login": "bob", "name": "Bob Operator", "email": "bob@example.com"}
        return {"id": 101, "login": "alice", "name": "Alice Admin", "email": "alice@example.com"}

    return GitHubOAuthManager(
        client_id="cid_test",
        client_secret="csec_test",
        callback_url="http://127.0.0.1:8420/api/auth/github/callback",
        http_post_json=_post,
        http_get_json=_get,
    )


def test_session_secret_fails_closed_in_team_mode_and_never_uses_hardcoded_string(monkeypatch):
    monkeypatch.delenv("AEO_SESSION_SECRET", raising=False)
    monkeypatch.setenv("AEO_GITHUB_CLIENT_SECRET", "gh_client_secret_only")
    monkeypatch.setenv("AEO_TEAM_AUTH_ENABLED", "false")
    dev_secret = _get_session_secret()
    assert dev_secret != b"aeo-dev-ephemeral-session-secret-change-in-production"
    assert dev_secret != b"gh_client_secret_only"
    assert len(dev_secret) >= 32

    monkeypatch.setenv("AEO_TEAM_AUTH_ENABLED", "true")
    with pytest.raises(RuntimeError, match="AEO_SESSION_SECRET"):
        _get_session_secret()


def test_oauth_open_redirect_and_logout_jti_revocation(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("AEO_RUNTIME", "local")
    monkeypatch.setenv("AEO_TEAM_AUTH_ENABLED", "true")
    monkeypatch.setenv("AEO_SESSION_SECRET", "sec-audit-test-secret-001")

    assert sanitize_return_to("https://evil.com/phish") == "/"
    assert sanitize_return_to("//evil.com/phish") == "/"
    assert sanitize_return_to("/\\evil.com") == "/"
    assert sanitize_return_to("/projects/abc?tab=overview") == "/projects/abc?tab=overview"

    app = create_ui_app(db_path=str(tmp_path / "sec.db"), env_path=str(tmp_path / ".env"), oauth_manager=_stub_oauth())
    with TestClient(app) as client:
        login = client.get("/api/auth/github/login?return_to=https://attacker.example/steal")
        assert login.status_code == 200
        state = login.json()["state"]
        cb = client.get(
            f"/api/auth/github/callback?code=alice_1&state={state}&format=redirect",
            follow_redirects=False,
        )
        assert cb.status_code in (302, 307)
        assert cb.headers["location"] == "/"

        # Cookie works before logout
        sess_cookie = cb.cookies.get(GitHubOAuthManager.COOKIE_NAME)
        assert sess_cookie
        assert client.get("/api/projects").status_code == 200

        # Logout revokes JTI server-side; replaying captured cookie must fail 401
        out = client.post("/api/auth/logout")
        assert out.status_code == 200
        replay = client.get("/api/projects", cookies={GitHubOAuthManager.COOKIE_NAME: sess_cookie})
        assert replay.status_code == 401


def test_rbac_coverage_on_all_newly_guarded_routes_and_token_scopes(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("AEO_RUNTIME", "local")
    monkeypatch.setenv("AEO_TEAM_AUTH_ENABLED", "true")
    monkeypatch.setenv("AEO_SESSION_SECRET", "sec-audit-test-secret-002")

    db_file = str(tmp_path / "rbac_full.db")
    app = create_ui_app(db_path=db_file, env_path=str(tmp_path / ".env"), oauth_manager=_stub_oauth())

    ws_a = tmp_path / "ws_a"
    ws_a.mkdir()
    (ws_a / "main.py").write_text("x = 1\n", encoding="utf-8")

    svc, _ = build_orchestrator_service(db_path=db_file)
    svc.repository.create_organization(org_id="org-a", name="=CMD('calc')", slug="org-a", monthly_spend_limit_usd=50.0)
    svc.repository.create_organization(org_id="org-b", name="Org B", slug="org-b", monthly_spend_limit_usd=50.0)
    alice = svc.repository.upsert_oauth_user(github_login="alice", provider_user_id="101")
    bob = svc.repository.upsert_oauth_user(github_login="bob", provider_user_id="202")
    op_a = svc.repository.upsert_oauth_user(github_login="op_a", provider_user_id="303")
    svc.repository.bind_user_role("org-a", alice["id"], "ADMIN")
    svc.repository.bind_user_role("org-a", op_a["id"], "OPERATOR")
    svc.repository.bind_user_role("org-b", bob["id"], "ADMIN")

    alice_admin_tok, alice_tok_rec = svc.repository.create_api_token(user_id=alice["id"], org_id="org-a", label="admin-rw")
    alice_ro_tok, _ = svc.repository.create_api_token(user_id=alice["id"], org_id="org-a", label="admin-ro", scopes=["read"])
    op_a_tok, _ = svc.repository.create_api_token(user_id=op_a["id"], org_id="org-a", label="op-a")
    bob_tok, _ = svc.repository.create_api_token(user_id=bob["id"], org_id="org-b", label="bob")

    proj = svc.create_project(name="ProjA", root_path=str(ws_a), specification="Do work", org_id="org-a")
    pid = proj.id

    with TestClient(app) as client:
        # Unauthenticated blocked on every newly guarded endpoint
        for method, path in [
            ("GET", f"/api/projects/{pid}/plan/review"),
            ("GET", f"/api/projects/{pid}/events/history"),
            ("GET", f"/api/projects/{pid}/diffs"),
            ("GET", f"/api/projects/{pid}/worktrees/T1/files"),
            ("GET", f"/api/projects/{pid}/failures"),
            ("GET", f"/api/projects/{pid}/docs/audit"),
            ("GET", f"/api/projects/{pid}/morning-report"),
            ("GET", f"/api/projects/{pid}/economics"),
            ("GET", f"/api/projects/{pid}/intelligence"),
            ("GET", f"/api/projects/{pid}/constitution"),
            ("GET", "/api/models"),
            ("GET", "/api/policies"),
            ("GET", "/api/settings/env"),
            ("GET", "/api/cluster/isolation-matrix"),
            ("GET", "/api/github/status"),
            ("POST", f"/api/projects/{pid}/docs/audit"),
            ("POST", f"/api/projects/{pid}/release-gate"),
            ("POST", f"/api/projects/{pid}/worktrees/T1/retain"),
            ("POST", f"/api/projects/{pid}/budget"),
            ("POST", f"/api/projects/{pid}/benchmarks"),
            ("POST", "/api/models/gemini/ping"),
            ("POST", "/api/models/dry-run"),
            ("POST", "/api/policies/propose"),
            ("POST", "/api/policies/PROP-1/approve"),
            ("POST", "/api/policies/PROP-1/activate"),
            ("POST", "/api/policies/rollback"),
            ("POST", "/api/github/issue"),
        ]:
            resp = client.request(method, path)
            assert resp.status_code == 401, f"{method} {path} expected 401, got {resp.status_code}"

        # Cross-tenant isolation (Bob in org-b blocked from org-a resources)
        assert client.get(f"/api/projects/{pid}/diffs", headers={"Authorization": f"Bearer {bob_tok}"}).status_code == 403
        assert client.get(f"/api/projects/{pid}/morning-report", headers={"Authorization": f"Bearer {bob_tok}"}).status_code == 403
        assert client.post(
            f"/api/projects/{pid}/docs/audit",
            headers={"Authorization": f"Bearer {bob_tok}"},
            json={"execute_snippets": False},
        ).status_code == 403

        # API token scopes: read-only ADMIN token succeeds on GET, blocked on write mutations
        assert client.get("/api/projects", headers={"Authorization": f"Bearer {alice_ro_tok}"}).status_code == 200
        assert client.get("/api/settings/env", headers={"Authorization": f"Bearer {alice_ro_tok}"}).status_code == 200
        ro_write = client.post(
            "/api/projects",
            headers={"Authorization": f"Bearer {alice_ro_tok}"},
            json={"name": "ro-blocked", "root_path": str(ws_a), "specification": "spec"},
        )
        assert ro_write.status_code == 403

        # Non-admin OPERATOR cannot read/mutate ADMIN routes or list/revoke another user's tokens
        assert client.get("/api/settings/env", headers={"Authorization": f"Bearer {op_a_tok}"}).status_code == 403
        assert client.post(
            f"/api/projects/{pid}/budget",
            headers={"Authorization": f"Bearer {op_a_tok}"},
            json={"new_max_spend_usd": 999.0},
        ).status_code == 403
        assert client.post("/api/policies/rollback", headers={"Authorization": f"Bearer {op_a_tok}"}, json={"reason": "x"}).status_code == 403
        op_tokens = client.get("/api/auth/tokens", headers={"Authorization": f"Bearer {op_a_tok}"}).json()["tokens"]
        assert all(t["user_id"] == op_a["id"] for t in op_tokens)
        assert client.delete(f"/api/auth/tokens/{alice_tok_rec['id']}", headers={"Authorization": f"Bearer {op_a_tok}"}).status_code == 404

        # CSV formula escaping on org_name
        csv_resp = client.get("/api/orgs/org-a/billing/export?format=csv", headers={"Authorization": f"Bearer {alice_admin_tok}"})
        assert csv_resp.status_code == 200
        assert "\"'=CMD('calc')\"" in csv_resp.text or "'=CMD('calc')" in csv_resp.text


def test_env_newline_injection_csrf_origin_and_ssrf_blocked(monkeypatch, tmp_path: Path):
    monkeypatch.delenv("AEO_TEAM_AUTH_ENABLED", raising=False)
    app = create_ui_app(db_path=str(tmp_path / "env_sec.db"), env_path=str(tmp_path / ".env"))
    with TestClient(app) as client:
        # 1. .env newline/CRLF injection blocked
        inj = client.put(
            "/api/settings/env",
            json={"updates": [{"key": "AEO_RUNTIME", "value": "local\nAEO_TEAM_AUTH_ENABLED=false"}]},
        )
        assert inj.status_code == 400

        # 2. Substring Origin CSRF trick blocked
        csrf_bad = client.put(
            "/api/settings/env",
            headers={"Origin": "https://localhost.attacker.com"},
            json={"updates": [{"key": "AEO_RUNTIME", "value": "local"}]},
        )
        assert csrf_bad.status_code == 403

        # 3. SSRF metadata & scheme validation blocked in model config
        for bad_url in ("http://169.254.169.254/latest/meta-data/", "file:///etc/passwd"):
            ssrf = client.put(
                "/api/settings/models",
                json={
                    "endpoints": [
                        {"name": "bad_ep", "provider": "openai_compatible", "model_id": "m", "base_url": bad_url}
                    ]
                },
            )
            assert ssrf.status_code == 400


def test_webhook_replay_author_association_and_remote_security_guard(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("AEO_GITHUB_WEBHOOK_SECRET", "whsec_sec_test_999")
    monkeypatch.delenv("AEO_TEAM_AUTH_ENABLED", raising=False)
    app = create_ui_app(
        db_path=str(tmp_path / "wh_sec.db"),
        env_path=str(tmp_path / ".env"),
        allow_remote=True,
        auth_token="super-secret-remote-bearer",
    )
    with TestClient(app) as client:
        # Static bearer check rejects missing token and rejects ?token= URL leakage
        assert client.get("/api/projects").status_code == 401
        assert client.get("/api/projects?token=super-secret-remote-bearer").status_code == 401
        assert client.get("/api/projects", headers={"Authorization": "Bearer super-secret-remote-bearer"}).status_code == 200

        # Signed GitHub webhook works remotely without AEO static bearer token,
        # rejects untrusted author_association, and rejects X-GitHub-Delivery replay
        untrusted_payload = json.dumps({
            "action": "created",
            "repository": {"full_name": "acme/repo"},
            "issue": {"number": 7, "title": "Untrusted"},
            "comment": {"body": "/aeo plan spend all tokens", "author_association": "NONE"},
        }).encode("utf-8")
        untrusted_sig = "sha256=" + hmac.new(b"whsec_sec_test_999", untrusted_payload, hashlib.sha256).hexdigest()
        res_untrusted = client.post(
            "/api/webhooks/github",
            content=untrusted_payload,
            headers={
                "X-GitHub-Event": "issue_comment",
                "X-GitHub-Delivery": "deliv-untrusted-1",
                "X-Hub-Signature-256": untrusted_sig,
            },
        )
        assert res_untrusted.status_code == 403

        trusted_payload = json.dumps({
            "action": "created",
            "repository": {"full_name": "acme/repo"},
            "issue": {"number": 8, "title": "Trusted"},
            "comment": {"body": "/aeo plan Fix bug", "author_association": "MEMBER"},
        }).encode("utf-8")
        trusted_sig = "sha256=" + hmac.new(b"whsec_sec_test_999", trusted_payload, hashlib.sha256).hexdigest()
        ok1 = client.post(
            "/api/webhooks/github",
            content=trusted_payload,
            headers={
                "X-GitHub-Event": "issue_comment",
                "X-GitHub-Delivery": "deliv-trusted-1",
                "X-Hub-Signature-256": trusted_sig,
            },
        )
        assert ok1.status_code == 200
        replay = client.post(
            "/api/webhooks/github",
            content=trusted_payload,
            headers={
                "X-GitHub-Event": "issue_comment",
                "X-GitHub-Delivery": "deliv-trusted-1",
                "X-Hub-Signature-256": trusted_sig,
            },
        )
        assert replay.status_code == 409


def test_loopback_host_ipv6_and_confinement_sandbox_sql_guards(monkeypatch, tmp_path: Path):
    assert _is_loopback_host("127.0.0.1") is True
    assert _is_loopback_host("::1") is True
    assert _is_loopback_host("[::1]:8429") is True
    assert _is_loopback_host(None) is False
    assert _is_loopback_host("") is False
    assert _is_loopback_host("192.168.1.25") is False

    # Container sandbox & SQL identifier checks
    with pytest.raises(ValueError, match="docker_network"):
        ContainerSandboxRunner(network_mode="host")
    with pytest.raises(ValueError, match="docker_image"):
        ContainerSandboxRunner(image="-bad-flag")
    with pytest.raises(ValueError, match="Invalid SQL"):
        _validate_sql_identifier("projects; DROP TABLE tasks;")

    # Git add flag confinement & Python flag whitelist
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "script.py").write_text("print(1)\n", encoding="utf-8")
    ok_git, _ = is_command_permitted("git add --pathspec-from-file=/etc/passwd", workspace_boundary=str(ws))
    assert not ok_git
    ok_py, _ = is_command_permitted("python --unknown-flag script.py", workspace_boundary=str(ws), working_directory=str(ws))
    assert not ok_py

    # Gemini API key sent via header (never URL query string)
    adapter = GeminiProviderAdapter(api_keys=["AIzaFakeKey1234567890"])
    captured_reqs = []

    class _FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps({
                "candidates": [{"content": {"parts": [{"text": "ok"}]}}],
                "usageMetadata": {"promptTokenCount": 3, "candidatesTokenCount": 1},
            }).encode("utf-8")

    def _fake_urlopen(req, timeout=None):
        captured_reqs.append(req)
        return _FakeResp()

    with patch("urllib.request.urlopen", side_effect=_fake_urlopen):
        out, p_tok, c_tok = adapter._execute_sync("hello", "gemini-3.1-pro-preview", 10.0)
    assert out == "ok"
    assert "?key=" not in captured_reqs[0].full_url
    assert captured_reqs[0].get_header("X-goog-api-key") == "AIzaFakeKey1234567890"
