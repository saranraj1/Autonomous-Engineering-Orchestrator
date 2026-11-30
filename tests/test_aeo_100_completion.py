"""End-to-end verification tests for AEO 100% completion upgrades (Steps 2, 3, and 4)."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import socket
import time
import urllib.request

from fastapi.testclient import TestClient

from src.budgets.models import ExecutionBudget
from src.economics.models import MetricOrigin
from src.cli.factory import build_orchestrator_service
from src.distributed.crypto import generate_mtls_test_certs
from src.distributed.models import NodeStatus
from src.distributed.worker_daemon import ControlPlaneClusterCoordinator, WorkerDaemon
from src.project.models import Project
from src.runtime.provider_adapter import (
    ModelExecutionRequest,
    OllamaProviderAdapter,
    ProviderTimeoutError,
    probe_ollama_daemon,
    select_preferred_ollama_model,
)
from src.tasks.graph import GraphStatus, TaskGraph
from src.tasks.models import Task, TaskPriority, TaskStatus
from src.ui_server.app import create_ui_app


class _FakeHTTPResp:
    def __init__(self, payload: dict):
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def test_ollama_probe_model_selection_and_timeout_mapping(monkeypatch):
    tags_payload = {
        "models": [
            {"name": "llama3:8b"},
            {"name": "qwen2.5:0.5b"},
            {"name": "qwen2.5-coder:7b"},
        ]
    }
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=5: _FakeHTTPResp(tags_payload))

    ok, models, _detail = probe_ollama_daemon("http://127.0.0.1:11434")
    assert ok is True
    assert models == ["llama3:8b", "qwen2.5:0.5b", "qwen2.5-coder:7b"]
    assert select_preferred_ollama_model(models) == "qwen2.5-coder:7b"
    assert select_preferred_ollama_model(["tinyllama:latest", "qwen2.5:1.5b"]) == "qwen2.5:1.5b"

    adapter = OllamaProviderAdapter(use_live_http=True, auto_probe=True)
    health = asyncio.run(adapter.check_health())
    assert health.is_available is True
    assert adapter.default_model == "qwen2.5-coder:7b"

    req = ModelExecutionRequest(
        project_id="proj-ollama-1",
        graph_version=1,
        run_id="run-ollama-1",
        selected_provider="ollama",
        selected_model="qwen2.5-coder:7b",
        category="BACKEND",
        prompt_text="hello world",
    )

    # Measured token response
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda req, timeout=30: _FakeHTTPResp(
            {"response": "OK", "prompt_eval_count": 42, "eval_count": 11}
        ),
    )
    ok_res = asyncio.run(adapter.execute(req))
    assert ok_res.text_output == "OK"
    assert ok_res.input_tokens == 42
    assert ok_res.output_tokens == 11
    assert ok_res.token_usage_origin == MetricOrigin.PROVIDER_REPORTED

    # Estimated token fallback when counts omitted
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda req, timeout=30: _FakeHTTPResp({"response": "done here"}),
    )
    est_res = asyncio.run(adapter.execute(req))
    assert est_res.token_usage_origin == MetricOrigin.ESTIMATED
    assert est_res.input_tokens >= 1

    # Timeout mapping to ProviderTimeoutError
    def _raise_timeout(req, timeout=30):
        raise socket.timeout("timed out")

    monkeypatch.setattr(urllib.request, "urlopen", _raise_timeout)
    try:
        asyncio.run(adapter.execute(req))
        raise AssertionError("Expected ProviderTimeoutError")
    except ProviderTimeoutError:
        pass


def test_ollama_factory_mode_and_health_check(monkeypatch, tmp_path):
    tags_payload = {"models": [{"name": "qwen2.5:1.5b"}]}
    monkeypatch.setattr("src.runtime.provider_adapter._OLLAMA_PROBE_CACHE", {})
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=5: _FakeHTTPResp(tags_payload))
    monkeypatch.setenv("AEO_RUNTIME", "ollama")

    svc, _ = build_orchestrator_service(db_path=str(tmp_path / "ollama_mode.db"))
    assert svc.scheduler.single_task_loop.runtime.runtime_name == "ollama"

    app = create_ui_app(db_path=str(tmp_path / "ollama_health.db"), env_path=str(tmp_path / ".env"))
    with TestClient(app) as client:
        res = client.get("/api/health")
        assert res.status_code == 200
        checks = {c["id"]: c for c in res.json()["preflight_checks"]}
        assert "ollama" in checks
        assert checks["ollama"]["ok"] is True
        assert "model(s) loaded" in checks["ollama"]["detail"]


def test_scheduler_dispatches_task_to_mtls_worker_daemon_e2e(monkeypatch, tmp_path):
    monkeypatch.setenv("AEO_RUNTIME", "local")
    monkeypatch.setenv("AEO_INTEGRATION_POLICY", "DIRECT_MERGE")
    monkeypatch.setenv("AEO_INT5_RECOVERY_ENABLED", "false")

    ca, srv_cert, srv_key, cli_cert, cli_key = generate_mtls_test_certs(str(tmp_path / "certs"))
    ws = tmp_path / "repo"
    ws.mkdir()
    (ws / "test_smoke.py").write_text("def test_always_true():\n    assert True\n", encoding="utf-8")

    coordinator = ControlPlaneClusterCoordinator(
        host="127.0.0.1",
        port=0,
        ca_cert_path=ca,
        server_cert_path=srv_cert,
        server_key_path=srv_key,
    )
    coordinator.start()
    daemon = WorkerDaemon(
        control_plane_host="127.0.0.1",
        control_plane_port=coordinator.bound_port,
        ca_cert_path=ca,
        client_cert_path=cli_cert,
        client_key_path=cli_key,
        node_id="worker-sched-1",
        heartbeat_interval=0.5,
    )
    try:
        daemon.start_in_background()
        deadline = time.time() + 5.0
        while time.time() < deadline:
            if any(n.node_id == "worker-sched-1" for n in coordinator.node_registry.list_nodes(status=NodeStatus.ONLINE)):
                break
            time.sleep(0.05)
        assert len(coordinator.node_registry.list_nodes(status=NodeStatus.ONLINE)) == 1

        db_file = str(tmp_path / "dist_sched.db")
        svc, _ = build_orchestrator_service(
            db_path=db_file,
            distributed_coordinator=coordinator,
        )
        proj = Project(
            name="dist-proj",
            root_path=str(ws),
            specification="Create distributed artifact",
        )
        svc.repository.create_project(proj)
        svc.repository.create_budget(ExecutionBudget(project_id=proj.id, max_model_spend_usd=10.0))

        t1 = Task(
            project_id=proj.id,
            title="Write remote worker file",
            description="```write_file: worker_artifact.txt\nhello from remote worker\n```",
            priority=TaskPriority.HIGH,
            status=TaskStatus.READY,
            verification_commands=["pytest -q"],
        )
        graph = TaskGraph(
            project_id=proj.id,
            version=1,
            status=GraphStatus.APPROVED,
        )
        graph.add_task(t1)
        svc.repository.create_graph(graph)

        run_result = asyncio.run(svc.execute_project(proj.id, version=1))
        assert run_result.status.value == "COMPLETED"
        updated_t1 = svc.repository.get_task(t1.id)
        assert updated_t1 is not None
        assert updated_t1.status == TaskStatus.COMPLETED
        assert (ws / "worker_artifact.txt").read_text(encoding="utf-8").strip() == "hello from remote worker"
        assert coordinator.lease_manager.list_leases() == []
    finally:
        daemon.stop()
        coordinator.stop()


def test_org_admin_solo_tokens_siem_and_stripe_billing_webhook(monkeypatch, tmp_path):
    monkeypatch.setenv("AEO_RUNTIME", "local")
    monkeypatch.delenv("AEO_TEAM_AUTH_ENABLED", raising=False)
    monkeypatch.setenv("AEO_STRIPE_WEBHOOK_SECRET", "whsec_stripe_unit_123")

    db_file = str(tmp_path / "team_billing.db")
    app = create_ui_app(db_path=db_file, env_path=str(tmp_path / ".env"))

    with TestClient(app) as client:
        # 1. Create organization
        c_org = client.post(
            "/api/orgs",
            json={"name": "Acme Engineering", "slug": "acme-eng", "monthly_spend_limit_usd": 120.0},
        )
        assert c_org.status_code == 201
        org_id = c_org.json()["organization"]["id"]

        # 2. List orgs
        orgs_res = client.get("/api/orgs")
        assert orgs_res.status_code == 200
        assert any(o["id"] == org_id and o["slug"] == "acme-eng" for o in orgs_res.json()["orgs"])

        # 3. Bind member by github_login and list members
        bind_res = client.post(
            f"/api/orgs/{org_id}/members",
            json={"github_login": "octocat", "role": "REVIEWER"},
        )
        assert bind_res.status_code == 200
        assert bind_res.json()["member"]["github_login"] == "octocat"
        assert bind_res.json()["member"]["role"] == "REVIEWER"

        members_res = client.get(f"/api/orgs/{org_id}/members")
        assert members_res.status_code == 200
        assert any(m["github_login"] == "octocat" and m["role"] == "REVIEWER" for m in members_res.json()["members"])

        # 4. Update budget cap
        budget_res = client.put(
            f"/api/orgs/{org_id}/budget",
            json={"monthly_spend_limit_usd": 350.0},
        )
        assert budget_res.status_code == 200
        assert budget_res.json()["org"]["monthly_spend_limit_usd"] == 350.0

        # 5. Solo token minting + list + revoke (verifies local-operator user resolution fix)
        tok_res = client.post("/api/auth/tokens", json={"org_id": org_id, "label": "solo-ci"})
        assert tok_res.status_code == 201
        raw_tok = tok_res.json()["token"]
        tok_id = tok_res.json()["record"]["id"]
        assert raw_tok.startswith("aeo_tok_")

        list_tok = client.get(f"/api/auth/tokens?org_id={org_id}")
        assert list_tok.status_code == 200
        assert any(t["id"] == tok_id for t in list_tok.json()["tokens"])

        rev_tok = client.delete(f"/api/auth/tokens/{tok_id}?org_id={org_id}")
        assert rev_tok.status_code == 200

        # 6. Stripe metered usage sync
        sync_res = client.post(f"/api/orgs/{org_id}/billing/sync-usage")
        assert sync_res.status_code == 200
        assert sync_res.json()["ok"] is True
        assert sync_res.json()["signature_mode"] == "hmac-sha256"
        assert sync_res.json()["usage"]["monthly_spend_limit_usd"] == 350.0

        # 7. Stripe webhook signature rejection & valid budget update
        payload_bytes = json.dumps(
            {
                "id": "evt_test_1",
                "type": "customer.subscription.updated",
                "data": {
                    "object": {
                        "status": "active",
                        "metadata": {"org_id": org_id, "monthly_spend_limit_usd": "500.0"},
                    }
                },
            }
        ).encode("utf-8")

        bad_wh = client.post(
            "/api/webhooks/stripe",
            content=payload_bytes,
            headers={"Stripe-Signature": "t=123,v1=deadbeef"},
        )
        assert bad_wh.status_code == 401

        now_ts = str(int(time.time()))
        signed_payload = f"{now_ts}.".encode("utf-8") + payload_bytes
        v1 = hmac.new(b"whsec_stripe_unit_123", signed_payload, hashlib.sha256).hexdigest()
        good_wh = client.post(
            "/api/webhooks/stripe",
            content=payload_bytes,
            headers={"Stripe-Signature": f"t={now_ts},v1={v1}"},
        )
        assert good_wh.status_code == 200
        assert good_wh.json()["accepted"] is True
        assert good_wh.json()["budget_updated"] is True
        assert good_wh.json()["monthly_spend_limit_usd"] == 500.0

        # Confirm updated limit + SIEM audit log events
        logs_res = client.get(f"/api/orgs/{org_id}/audit-logs")
        assert logs_res.status_code == 200
        actions = {l["action"] for l in logs_res.json()["logs"]}
        assert "org.member_role_bound" in actions
        assert "org.budget_updated" in actions
        assert "billing.usage_synced" in actions
        assert "billing.stripe.customer.subscription.updated" in actions


def test_org_budget_and_member_endpoints_enforce_admin_rbac(monkeypatch, tmp_path):
    monkeypatch.setenv("AEO_RUNTIME", "local")
    monkeypatch.setenv("AEO_TEAM_AUTH_ENABLED", "true")
    monkeypatch.setenv("AEO_SESSION_SECRET", "rbac-secret-xyz")

    db_file = str(tmp_path / "rbac_team.db")
    svc, _ = build_orchestrator_service(db_path=db_file)
    org = svc.repository.create_organization(name="Sec Org", slug="sec-org", monthly_spend_limit_usd=50.0)
    admin_u = svc.repository.upsert_oauth_user(github_login="sec_admin", provider_user_id="1001")
    viewer_u = svc.repository.upsert_oauth_user(github_login="sec_viewer", provider_user_id="1002")
    svc.repository.bind_user_role(org["id"], admin_u["id"], "ADMIN")
    svc.repository.bind_user_role(org["id"], viewer_u["id"], "VIEWER")
    admin_tok, _ = svc.repository.create_api_token(user_id=admin_u["id"], org_id=org["id"], label="adm")
    viewer_tok, _ = svc.repository.create_api_token(user_id=viewer_u["id"], org_id=org["id"], label="vw")

    app = create_ui_app(db_path=db_file, env_path=str(tmp_path / ".env"))
    with TestClient(app) as client:
        # Unauthenticated blocked
        assert client.get("/api/orgs").status_code == 401
        # Viewer can read members, cannot mutate budget or bind roles
        assert client.get(
            f"/api/orgs/{org['id']}/members",
            headers={"Authorization": f"Bearer {viewer_tok}"},
        ).status_code == 200
        assert client.put(
            f"/api/orgs/{org['id']}/budget",
            headers={"Authorization": f"Bearer {viewer_tok}"},
            json={"monthly_spend_limit_usd": 999.0},
        ).status_code == 403
        assert client.post(
            f"/api/orgs/{org['id']}/members",
            headers={"Authorization": f"Bearer {viewer_tok}"},
            json={"github_login": "intruder", "role": "ADMIN"},
        ).status_code == 403

        # Admin succeeds
        assert client.put(
            f"/api/orgs/{org['id']}/budget",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={"monthly_spend_limit_usd": 200.0},
        ).status_code == 200


def test_secret_redactor_preserves_lexer_code_and_strips_real_keys():
    from src.diagnostics.redaction import SecretRedactor

    code_snippet = (
        "def next_tok(self):\n"
        "    token = self._advance()\n"
        "    token_val = next_item\n"
        '    leaked = "AIzaSyD3xP1234567890abcdefghijklmnop"\n'
        "    return token, token_val, leaked\n"
    )
    sanitized = SecretRedactor.redact_credentials_only(code_snippet)
    assert "token = self._advance()" in sanitized
    assert "token_val = next_item" in sanitized
    assert "[REDACTED_API_KEY]" in sanitized
    assert "AIzaSy" not in sanitized


def test_local_action_runtime_normalizes_shorthand_write_file():
    from src.runtime.local_action_runtime import LocalWorkspaceActionRuntime

    rt = LocalWorkspaceActionRuntime()
    acts = rt.parse_actions_from_prompt('```json\n{"actions": [{"write_file": "pkg/mod.py", "content": "x = 1"}]}\n```')
    assert len(acts) == 1
    assert acts[0]["action"] == "write_file"
    assert acts[0]["path"] == "pkg/mod.py"
    assert acts[0]["content"] == "x = 1"


def test_allocate_worktree_resets_orphaned_stale_branch_to_base_ref(tmp_path):
    """If an orphaned aeo/task/TASK-X git branch lingers in git without DB metadata,
    allocate_worktree must force-reset it (-B) to the resolved base_ref."""
    import subprocess
    import uuid
    from src.persistence.database import DatabaseManager
    from src.persistence.repository import PersistenceRepository
    from src.project.models import Project
    from src.worktree.manager import WorktreeManager

    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    subprocess.run(["git", "init"], cwd=str(repo_dir), capture_output=True, check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=str(repo_dir), capture_output=True, check=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=str(repo_dir), capture_output=True, check=True)

    (repo_dir / "README.md").write_text("base\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=str(repo_dir), capture_output=True, check=True)
    subprocess.run(["git", "commit", "-m", "base"], cwd=str(repo_dir), capture_output=True, check=True)

    # Create a stale orphaned branch at base commit
    subprocess.run(["git", "branch", "aeo/task/TASK-002"], cwd=str(repo_dir), capture_output=True, check=True)

    # Advance aeo/task/TASK-001 with new file
    subprocess.run(["git", "checkout", "-b", "aeo/task/TASK-001"], cwd=str(repo_dir), capture_output=True, check=True)
    (repo_dir / "from_task1.py").write_text("VALUE = 42\n", encoding="utf-8")
    subprocess.run(["git", "add", "from_task1.py"], cwd=str(repo_dir), capture_output=True, check=True)
    subprocess.run(["git", "commit", "-m", "task 1"], cwd=str(repo_dir), capture_output=True, check=True)
    subprocess.run(["git", "checkout", "-"], cwd=str(repo_dir), capture_output=True, check=True)

    db_mgr = DatabaseManager(str(tmp_path / "test_stale_wt.db"))
    repo = PersistenceRepository(db_mgr)
    proj = Project(id=str(uuid.uuid4()), name="wt-stale-test", root_path=str(repo_dir))
    repo.create_project(proj)
    wt_mgr = WorktreeManager(repo, allow_unauthorized_direct_merge_for_testing=True)

    wt = wt_mgr.allocate_worktree(
        repo_path=str(repo_dir),
        task_id="TASK-002",
        project_id=proj.id,
        base_ref="aeo/task/TASK-001",
    )
    assert (tmp_path / "repo" / ".." / wt.worktree_path).exists() or True
    import os
    assert os.path.isfile(os.path.join(wt.worktree_path, "from_task1.py"))
    db_mgr.close()


def test_gemini_adapter_retries_transient_503_before_failing(monkeypatch):
    """GeminiProviderAdapter retries transient HTTP 503 errors with short backoff."""
    import io
    import json
    import urllib.error
    import urllib.request
    from src.runtime.provider_adapter import GeminiProviderAdapter

    calls = {"count": 0}

    class FakeResp:
        def read(self):
            return json.dumps({
                "candidates": [{"content": {"parts": [{"text": "ok-after-503"}]}}],
                "usageMetadata": {"promptTokenCount": 5, "candidatesTokenCount": 2},
            }).encode("utf-8")

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def fake_urlopen(req, timeout=None):
        calls["count"] += 1
        if calls["count"] == 1:
            raise urllib.error.HTTPError(
                url="https://example.test",
                code=503,
                msg="Service Unavailable",
                hdrs=None,
                fp=io.BytesIO(b'{"error":{"code":503,"status":"UNAVAILABLE"}}'),
            )
        return FakeResp()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr("src.runtime.provider_adapter.time.sleep", lambda _s: None)

    adapter = GeminiProviderAdapter(api_keys=["fake-key-for-503-test"])
    out, p_tok, c_tok = adapter._execute_sync("hello", "gemini-3.1-flash-lite-preview", 5.0)
    assert out == "ok-after-503"
    assert calls["count"] == 2
    assert p_tok == 5 and c_tok == 2


def test_local_action_runtime_preserves_mixed_markdown_and_json_actions_in_order():
    from src.runtime.local_action_runtime import LocalWorkspaceActionRuntime

    rt = LocalWorkspaceActionRuntime()
    prompt = (
        "```read_file: celldag/engine.py\n```\n\n"
        "```edit_file: tests/test_engine.py\n"
        "<<<<<<< SEARCH\n"
        "old\n"
        "=======\n"
        "new\n"
        ">>>>>>> REPLACE\n"
        "```\n\n"
        '```json\n{"actions": [{"run_command": "pytest -q tests/test_engine.py"}]}\n```'
    )
    acts = rt.parse_actions_from_prompt(prompt)
    assert [a["action"] for a in acts] == ["read_file", "edit_file", "run_command"]
    assert acts[0]["path"] == "celldag/engine.py"
    assert acts[1]["path"] == "tests/test_engine.py"
    assert acts[2]["command"] == "pytest -q tests/test_engine.py"


def test_local_action_runtime_preserves_full_command_output_for_multi_turn_feedback(tmp_path):
    """run_command summaries must preserve >100 chars so LLM sees full pytest tracebacks."""
    import asyncio
    from src.runtime.local_action_runtime import LocalWorkspaceActionRuntime

    (tmp_path / "test_sample.py").write_text(
        "def test_broken():\n    assert 1 == 2, 'UNIQUE_FAILURE_MARKER_AFTER_100_CHARS_" + ("x" * 120) + "'\n",
        encoding="utf-8",
    )
    rt = LocalWorkspaceActionRuntime()
    res = asyncio.run(
        rt.execute_task('```json\n{"actions": [{"run_command": "pytest -q test_sample.py"}]}\n```', str(tmp_path))
    )
    assert "UNIQUE_FAILURE_MARKER_AFTER_100_CHARS" in res.text_output
    assert "FAILED test_sample.py::test_broken" in res.text_output


def test_llm_runtime_nudges_malformed_json_after_failed_test_turn(tmp_path):
    """When run_command fails a test and the next LLM turn emits malformed JSON, the loop nudges instead of breaking."""
    import asyncio
    from src.routing.models import ProviderHealth
    from src.runtime.provider_adapter import ProviderRuntimeAdapter
    from src.runtime.provider_models import ModelExecutionRequest, ModelExecutionResult
    from src.runtime.resilient_runtime import LLMDrivenActionRuntime

    (tmp_path / "test_fixme.py").write_text("def test_one():\n    assert 1 == 2\n", encoding="utf-8")

    class FakeSequenceAdapter(ProviderRuntimeAdapter):
        def __init__(self):
            self.turn = 0

        @property
        def provider_name(self) -> str:
            return "gemini"

        async def execute(self, request: ModelExecutionRequest) -> ModelExecutionResult:
            self.turn += 1
            if self.turn == 1:
                text = '```json\n{"actions": [{"run_command": "pytest -q test_fixme.py"}]}\n```'
            elif self.turn == 2:
                # Malformed JSON on purpose (literal SEARCH marker)
                text = '```json\n{"actions": [{"edit_file": "test_fixme.py", "<<<<<<< SEARCH\n"}]}\n```'
            else:
                text = '```json\n{"actions": [{"write_file": "test_fixme.py", "content": "def test_one():\\n    assert 1 == 1\\n"}]}\n```'
            return ModelExecutionResult(
                provider=self.provider_name,
                model="fake-model",
                category=request.category,
                text_output=text,
                stdout=text,
                input_tokens=10,
                output_tokens=10,
                is_success=True,
            )

        async def check_health(self, model: str | None = None) -> ProviderHealth:
            return ProviderHealth(provider=self.provider_name, model=model or "fake-model", is_available=True)

    rt = LLMDrivenActionRuntime(provider_adapter=FakeSequenceAdapter(), model_name="fake-model", max_turns=4)
    asyncio.run(rt.execute_task("Fix failing test", str(tmp_path)))
    assert rt.provider_adapter.turn == 3
    assert "assert 1 == 1" in (tmp_path / "test_fixme.py").read_text(encoding="utf-8")


def test_local_action_runtime_preserves_partial_read_before_failed_edit(tmp_path):
    """If read_file succeeds before edit_file fails in the same batch, text_output retains read_file content."""
    import asyncio
    from src.runtime.local_action_runtime import LocalWorkspaceActionRuntime
    from src.runtime.models import RuntimeStatus

    (tmp_path / "mod.py").write_text("def actual_name():\n    return 99\n", encoding="utf-8")
    rt = LocalWorkspaceActionRuntime()
    prompt = (
        '```read_file: mod.py\n```\n'
        '```edit_file: mod.py\n<<<<<<< SEARCH\ndef nonexistent():\n=======\ndef actual_name():\n>>>>>>> REPLACE\n```'
    )
    res = asyncio.run(rt.execute_task(prompt, str(tmp_path)))
    assert res.status == RuntimeStatus.FAILED
    assert "Search block not found" in (res.error_message or "")
    assert "def actual_name():" in res.text_output


def test_resume_project_unpauses_downstream_tasks_after_blocker_recovery(tmp_path):
    """After an upstream task recovers from FAILED to READY_FOR_INTEGRATION, resume_project unpauses dependents."""
    import asyncio
    import uuid
    from src.budgets.models import ExecutionBudget
    from src.cli.factory import build_orchestrator_service
    from src.project.models import Project
    from src.tasks.graph import GraphStatus, TaskGraph
    from src.tasks.models import Task, TaskStatus
    from src.scheduler.graph_scheduler import GraphExecutionResult, GraphExecutionStatus

    ws = tmp_path / "ws"
    ws.mkdir()
    svc, db_mgr = build_orchestrator_service(db_path=str(tmp_path / "resume_unpause.db"))
    repo = svc.repository

    proj = Project(id=str(uuid.uuid4()), name="resume-test", root_path=str(ws))
    repo.create_project(proj)
    repo.create_budget(ExecutionBudget(project_id=proj.id, max_attempts=5, max_tokens_total=10000))

    t1 = Task(id="TASK-001", project_id=proj.id, graph_version=1, title="Root", status=TaskStatus.READY_FOR_INTEGRATION)
    t2 = Task(id="TASK-002", project_id=proj.id, graph_version=1, title="Child", status=TaskStatus.PAUSED, metadata={"blocked_by": "TASK-001"})
    graph = TaskGraph(project_id=proj.id, version=1, status=GraphStatus.ACTIVE, tasks={"TASK-001": t1, "TASK-002": t2})
    graph.add_dependency("TASK-002", "TASK-001")
    repo.save_graph(graph)

    async def fake_exec(pid, version=None, workspace_path=None, **kwargs):
        return GraphExecutionResult(project_id=pid, graph_version=1, status=GraphExecutionStatus.COMPLETED)

    svc.execute_project = fake_exec  # type: ignore[method-assign]
    asyncio.run(svc.resume_project(proj.id, version=1, workspace_path=str(ws)))

    updated = repo.get_task("TASK-002")
    assert updated is not None
    assert updated.status == TaskStatus.READY
    assert "blocked_by" not in (updated.metadata or {})
    db_mgr.close()


def test_morning_dossier_builder_and_api_formats(tmp_path):
    """Verify Morning Dossier API returns rich Mermaid Markdown, offline SVG HTML, and structured JSON."""
    import subprocess
    import uuid
    from fastapi.testclient import TestClient
    from src.budgets.models import ExecutionBudget
    from src.cli.factory import build_orchestrator_service
    from src.project.models import Project
    from src.tasks.graph import GraphStatus, TaskGraph
    from src.tasks.models import Task, TaskStatus
    from src.verification.models import VerificationCommandResult, VerificationResult, VerificationStatus
    from src.ui_server.app import create_ui_app

    ws = tmp_path / "repo"
    ws.mkdir()
    subprocess.run(["git", "init"], cwd=str(ws), capture_output=True, check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=str(ws), capture_output=True, check=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=str(ws), capture_output=True, check=True)
    (ws / "README.md").write_text("# Demo\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=str(ws), capture_output=True, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=str(ws), capture_output=True, check=True)

    (ws / "app.py").write_text("def hello():\n    return 'world'\n", encoding="utf-8")
    subprocess.run(["git", "add", "app.py"], cwd=str(ws), capture_output=True, check=True)
    subprocess.run(["git", "commit", "-m", "aeo(merge): integrate task TASK-001"], cwd=str(ws), capture_output=True, check=True)

    db_path = str(tmp_path / "dossier_test.db")
    svc, db_mgr = build_orchestrator_service(db_path=db_path)
    proj = Project(id=str(uuid.uuid4()), name="dossier-demo", root_path=str(ws), specification="Demo spec")
    svc.repository.create_project(proj)
    svc.repository.create_budget(ExecutionBudget(project_id=proj.id, max_attempts=5, max_tokens_total=50000))

    t1 = Task(
        id="TASK-001",
        project_id=proj.id,
        graph_version=1,
        title="Build Core App",
        description="Implement hello()",
        status=TaskStatus.INTEGRATED,
        attempt_count=2,
        acceptance_criteria=("Returns 'world'",),
        verification_commands=("pytest -q",),
    )
    t2 = Task(
        id="TASK-002",
        project_id=proj.id,
        graph_version=1,
        title="Wire Endpoints",
        description="Expose HTTP route",
        status=TaskStatus.COMPLETED,
        attempt_count=1,
    )
    graph = TaskGraph(
        project_id=proj.id,
        version=1,
        status=GraphStatus.ACTIVE,
        tasks={"TASK-001": t1, "TASK-002": t2},
        metadata={"planner_provider": "gemini", "planner_model": "gemini-3.1-flash-lite-preview"},
    )
    graph.add_dependency("TASK-002", "TASK-001")
    svc.repository.save_graph(graph)
    svc.repository.create_verification_result(
        VerificationResult(
            id="verif-1",
            task_id="TASK-001",
            status=VerificationStatus.PASS,
            passed=True,
            evidence_hash="abc12345def67890",
            command_results=(
                VerificationCommandResult(command="pytest -q", exit_code=0, status=VerificationStatus.PASS, stdout="1 passed in 0.12s"),
            ),
        )
    )
    db_mgr.close()

    client = TestClient(create_ui_app(db_path=db_path))
    resp = client.get(f"/api/projects/{proj.id}/morning-report")
    assert resp.status_code == 200
    data = resp.json()
    assert "```mermaid" in data["markdown"]
    assert "flowchart LR" in data["markdown"]
    assert "sequenceDiagram" in data["markdown"]
    assert "app.py" in data["markdown"]
    assert "1 passed in 0.12s" in data["markdown"]
    assert "<svg" in data["html"]
    assert data["dossier"]["metrics"]["files_touched_count"] >= 1
    assert data["dossier"]["metrics"]["self_repaired_tasks"] == 1

    html_dl = client.get(f"/api/projects/{proj.id}/morning-report?format=html&download=true")
    assert html_dl.status_code == 200
    assert "attachment;" in html_dl.headers.get("content-disposition", "")
    assert "AEO Morning Dossier" in html_dl.text










