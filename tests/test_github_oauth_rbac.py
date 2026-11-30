"""Integration tests for GitHub OAuth SSO, RBAC, Multi-Tenancy, Quotas, SIEM Audit & Signed Webhooks."""

from __future__ import annotations

import hashlib
import hmac
import json
from fastapi.testclient import TestClient

from src.persistence.postgres_migrations import POSTGRES_SCHEMA_DDL
from src.economics.models import ModelInvocationRecord
from src.ui_server.app import create_ui_app
from src.ui_server.auth_github import GitHubOAuthManager
from src.ui_server.webhooks import verify_github_webhook_signature, WebhookSignatureError


def _make_stub_oauth() -> GitHubOAuthManager:
    def _post_json(_url, body):
        return {"access_token": f"gho_test_{body['code']}"}

    def _get_json(_url, headers):
        tok = headers["Authorization"]
        if "alice" in tok:
            return {"id": 101, "login": "alice", "name": "Alice Admin", "email": "alice@example.com"}
        return {"id": 202, "login": "bob", "name": "Bob Operator", "email": "bob@example.com"}

    return GitHubOAuthManager(
        client_id="client_test_id",
        client_secret="client_test_secret",
        callback_url="http://127.0.0.1:8420/api/auth/github/callback",
        http_post_json=_post_json,
        http_get_json=_get_json,
    )


def test_postgres_ddl_contains_commercial_rbac_tables():
    for table in ("organizations", "users", "oauth_identities", "api_tokens", "role_bindings", "audit_logs"):
        assert table in POSTGRES_SCHEMA_DDL


def test_solo_mode_remains_unlocked_by_default(monkeypatch, tmp_path):
    monkeypatch.delenv("AEO_TEAM_AUTH_ENABLED", raising=False)
    app = create_ui_app(db_path=str(tmp_path / "solo.db"), env_path=str(tmp_path / ".env"))
    with TestClient(app) as client:
        me = client.get("/api/auth/me")
        assert me.status_code == 200
        assert me.json()["team_auth_enabled"] is False
        assert me.json()["actor"]["role"] == "ADMIN"
        projs = client.get("/api/projects")
        assert projs.status_code == 200


def test_github_oauth_rbac_multitenancy_sod_quota_tokens_and_audit(monkeypatch, tmp_path):
    monkeypatch.setenv("AEO_RUNTIME", "local")
    monkeypatch.setenv("AEO_TEAM_AUTH_ENABLED", "true")
    monkeypatch.setenv("AEO_SESSION_SECRET", "unit-test-secret-key")
    monkeypatch.setenv("AEO_GITHUB_WEBHOOK_SECRET", "whsec_unit_test_123")

    db_file = str(tmp_path / "team.db")
    oauth_mgr = _make_stub_oauth()
    app = create_ui_app(db_path=db_file, env_path=str(tmp_path / ".env"), oauth_manager=oauth_mgr)

    repo_ws_a = tmp_path / "ws_org_a"
    repo_ws_a.mkdir()
    (repo_ws_a / "main.py").write_text("print('org-a')\n", encoding="utf-8")

    with TestClient(app) as client:
        # Unauthenticated requests blocked in Team mode
        assert client.get("/api/projects").status_code == 401

        # OAuth login for alice (gets default OPERATOR in org-default)
        login_res = client.get("/api/auth/github/login")
        state = login_res.json()["state"]
        cb = client.get(f"/api/auth/github/callback?code=alice_1&state={state}")
        assert cb.status_code == 200
        alice_id = cb.json()["user"]["id"]

        # Seed org-a (ADMIN=alice) & org-b (ADMIN=bob) directly via service repository
        from src.cli.factory import build_orchestrator_service
        svc, _ = build_orchestrator_service(db_path=db_file)
        svc.repository.create_organization(org_id="org-a", name="Acme Corp", slug="acme", monthly_spend_limit_usd=5.0)
        svc.repository.create_organization(org_id="org-b", name="Beta LLC", slug="beta", monthly_spend_limit_usd=100.0)
        svc.repository.bind_user_role("org-a", alice_id, "ADMIN")
        bob = svc.repository.upsert_oauth_user(github_login="bob", provider_user_id="202")
        svc.repository.bind_user_role("org-b", bob["id"], "ADMIN")
        viewer = svc.repository.upsert_oauth_user(github_login="vic", provider_user_id="303")
        svc.repository.bind_user_role("org-a", viewer["id"], "VIEWER")

        # Create API bearer tokens for alice(org-a ADMIN), bob(org-b ADMIN), viewer(org-a VIEWER)
        alice_tok, _ = svc.repository.create_api_token(user_id=alice_id, org_id="org-a", label="alice-cli")
        bob_tok, _ = svc.repository.create_api_token(user_id=bob["id"], org_id="org-b", label="bob-cli")
        viewer_tok, viewer_rec = svc.repository.create_api_token(user_id=viewer["id"], org_id="org-a", label="viewer-cli")

        # Viewer cannot create project (403)
        c_view = client.post(
            "/api/projects",
            headers={"Authorization": f"Bearer {viewer_tok}"},
            json={"name": "denied", "root_path": str(repo_ws_a), "specification": "spec"},
        )
        assert c_view.status_code == 403

        # Alice creates project in org-a
        c_alice = client.post(
            "/api/projects",
            headers={"Authorization": f"Bearer {alice_tok}"},
            json={"name": "org-a-proj", "root_path": str(repo_ws_a), "specification": "spec"},
        )
        assert c_alice.status_code == 201
        pid = c_alice.json()["project"]["project_id"]

        # Separation of duties: author generates plan, author cannot self-approve -> 403; reviewer can -> 200
        plan_res = client.post(f"/api/projects/{pid}/plan", headers={"Authorization": f"Bearer {alice_tok}"})
        assert plan_res.status_code == 200
        rev_hash = plan_res.json()["review"]["content_hash"]
        self_app = client.post(
            f"/api/projects/{pid}/plan/approve",
            headers={"Authorization": f"Bearer {alice_tok}"},
            json={"expected_content_hash": rev_hash, "notes": "self-approve attempt"},
        )
        assert self_app.status_code == 403

        reviewer = svc.repository.upsert_oauth_user(github_login="rev_indep", provider_user_id="404")
        svc.repository.bind_user_role("org-a", reviewer["id"], "REVIEWER")
        rev_tok, _ = svc.repository.create_api_token(user_id=reviewer["id"], org_id="org-a", label="rev-cli")
        good_app = client.post(
            f"/api/projects/{pid}/plan/approve",
            headers={"Authorization": f"Bearer {rev_tok}"},
            json={"expected_content_hash": rev_hash, "notes": "independent sign-off"},
        )
        assert good_app.status_code == 200

        # Bob (org-b) cannot list or fetch Alice's org-a project
        bob_list = client.get("/api/projects", headers={"Authorization": f"Bearer {bob_tok}"}).json()["projects"]
        assert all(p["project_id"] != pid for p in bob_list)
        assert client.get(f"/api/projects/{pid}", headers={"Authorization": f"Bearer {bob_tok}"}).status_code == 403

        # Quota enforcement: record $6.00 spend against org-a's $5.00 monthly limit -> 402
        svc.repository.create_model_invocation(
            ModelInvocationRecord(
                project_id=pid,
                graph_version=1,
                run_id="run-quota-test",
                provider="gemini",
                model="gemini-2.5-pro",
                category="BACKEND",
                input_tokens=1000,
                output_tokens=500,
                estimated_cost_usd=6.0,
                actual_cost_usd=6.0,
                latency_ms=10.0,
            )
        )
        exec_blocked = client.post(f"/api/projects/{pid}/execute", headers={"Authorization": f"Bearer {alice_tok}"})
        assert exec_blocked.status_code == 402

        # SIEM audit logs & billing CSV export
        jsonl_logs = client.get("/api/orgs/org-a/audit-logs?format=jsonl", headers={"Authorization": f"Bearer {alice_tok}"})
        assert jsonl_logs.status_code == 200
        assert "project.create" in jsonl_logs.text
        billing_csv = client.get("/api/orgs/org-a/billing/export?format=csv", headers={"Authorization": f"Bearer {alice_tok}"})
        assert billing_csv.status_code == 200
        assert "6.0000,5.0000" in billing_csv.text

        # Token revocation + mutating route RBAC enforcement for VIEWER before revocation
        assert client.post(f"/api/projects/{pid}/inspect", headers={"Authorization": f"Bearer {viewer_tok}"}).status_code == 403
        assert client.put(
            f"/api/projects/{pid}/settings",
            headers={"Authorization": f"Bearer {viewer_tok}"},
            json={"execution_strategy": "single"},
        ).status_code == 403
        assert client.post(f"/api/projects/{pid}/resume", headers={"Authorization": f"Bearer {viewer_tok}"}).status_code == 403
        assert client.post(f"/api/projects/{pid}/pause", headers={"Authorization": f"Bearer {viewer_tok}"}).status_code == 403
        assert client.post(f"/api/projects/{pid}/cancel", headers={"Authorization": f"Bearer {viewer_tok}"}).status_code == 403

        rev = client.delete(f"/api/auth/tokens/{viewer_rec['id']}", headers={"Authorization": f"Bearer {alice_tok}"})
        assert rev.status_code == 200
        assert client.get("/api/projects", headers={"Authorization": f"Bearer {viewer_tok}"}).status_code == 401

        # Signed Webhook verification
        bad_wh = client.post("/api/webhooks/github", json={"action": "created"}, headers={"X-GitHub-Event": "issue_comment"})
        assert bad_wh.status_code == 401

        wh_payload = json.dumps({
            "action": "created",
            "repository": {"full_name": "acme/repo"},
            "issue": {"number": 42, "title": "Fix JWT bug"},
            "comment": {"body": "/aeo plan Implement RS256 verification", "author_association": "OWNER"},
        }).encode("utf-8")
        good_sig = "sha256=" + hmac.new(b"whsec_unit_test_123", wh_payload, hashlib.sha256).hexdigest()
        good_wh = client.post(
            "/api/webhooks/github",
            content=wh_payload,
            headers={
                "X-GitHub-Event": "issue_comment",
                "X-GitHub-Delivery": "deliv-rbac-unit-1",
                "X-Hub-Signature-256": good_sig,
                "Content-Type": "application/json",
            },
        )
        assert good_wh.status_code == 200
        assert good_wh.json()["accepted"] is True
        assert good_wh.json()["trigger"] == "issue_comment:/aeo plan"
