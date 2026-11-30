"""Integration tests for the AEO Control-Plane UI FastAPI server, SSE bus, and .env key rotation."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from src.observability.events import OrchestrationEvent, OrchestrationEventType
from src.policies.confinement import get_sanitized_git_env
from src.runtime.custom_models import GLOBAL_MODEL_REGISTRY
from src.ui_server.app import create_ui_app
from src.ui_server.event_bus import OrchestrationEventBus


def _init_git_repo(repo_dir: Path) -> None:
    repo_dir.mkdir(parents=True, exist_ok=True)
    (repo_dir / "README.md").write_text("# Payment Gateway\n\nInitial readme.\n", encoding="utf-8")
    (repo_dir / "src").mkdir(exist_ok=True)
    (repo_dir / "src" / "auth.py").write_text("def verify(token: str) -> dict:\n    return {'ok': True}\n", encoding="utf-8")
    (repo_dir / "tests").mkdir(exist_ok=True)
    (repo_dir / "tests" / "test_auth.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    (repo_dir / ".env").write_text("STRIPE_SECRET=sk-abcdefghijklmnopqrstuvwxyz1234\n", encoding="utf-8")

    env = get_sanitized_git_env()
    subprocess.run(["git", "init", "-b", "master"], cwd=repo_dir, env=env, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "aeo@test.local"], cwd=repo_dir, env=env, check=True)
    subprocess.run(["git", "config", "user.name", "AEO Test"], cwd=repo_dir, env=env, check=True)
    subprocess.run(["git", "add", "README.md", "src/auth.py", "tests/test_auth.py"], cwd=repo_dir, env=env, check=True)
    subprocess.run(["git", "commit", "-m", "initial commit"], cwd=repo_dir, env=env, check=True, capture_output=True)


def test_ui_server_end_to_end_project_plan_docs_routing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo_dir = tmp_path / "sample_repo"
    _init_git_repo(repo_dir)
    db_file = tmp_path / "aeo_ui_test.db"
    env_file = tmp_path / ".env"
    models_cfg = tmp_path / "models.json"
    env_file.write_text("# AEO local config\nAEO_RUNTIME=local\nGEMINI_API_KEYS=AIzaSyTestSecretKeyOne1234567890,AIzaSyTestSecretKeyTwo9876543210\n", encoding="utf-8")

    monkeypatch.setenv("AEO_MODELS_CONFIG", str(models_cfg))
    monkeypatch.setenv("AEO_RUNTIME", "local")
    monkeypatch.setenv("GEMINI_API_KEYS", "AIzaSyTestSecretKeyOne1234567890,AIzaSyTestSecretKeyTwo9876543210")

    app = create_ui_app(db_path=str(db_file), env_path=str(env_file))
    client = TestClient(app)

    # 1. Health & Masked .env verification (must NEVER return raw API keys!)
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["ok"] is True

    env_resp = client.get("/api/settings/env")
    assert env_resp.status_code == 200
    raw_env_json = env_resp.text
    assert "AIzaSyTestSecretKeyOne" not in raw_env_json
    assert "AIzaSyTestSecretKeyTwo" not in raw_env_json
    gemini_entry = next(e for e in env_resp.json()["entries"] if e["key"] == "GEMINI_API_KEYS")
    assert gemini_entry["is_set"] is True
    assert gemini_entry["key_count"] == 2
    assert len(gemini_entry["key_pool_masked"]) == 2
    assert gemini_entry["key_pool_masked"][0].endswith("7890")

    # 2. Rotate keys & update .env atomically while preserving comment lines
    put_env = client.put(
        "/api/settings/env",
        json={
            "updates": [
                {"key": "GEMINI_API_KEYS", "add_keys": ["AIzaSyRotatedThirdKeyABCDE5555"]},
                {"key": "AEO_INTEGRATION_POLICY", "value": "DIRECT_MERGE"},
            ]
        },
    )
    assert put_env.status_code == 200
    assert "AIzaSyRotatedThirdKey" not in put_env.text
    updated_pool = next(e for e in put_env.json()["status"]["entries"] if e["key"] == "GEMINI_API_KEYS")
    assert updated_pool["key_count"] == 3
    assert "# AEO local config" in env_file.read_text(encoding="utf-8")
    assert os.environ.get("AEO_INTEGRATION_POLICY") == "DIRECT_MERGE"
    assert GLOBAL_MODEL_REGISTRY.get_endpoint("gemini").key_count() == 3

    # 3. Update models.json endpoint while preserving keys when new_api_keys is empty
    put_models = client.put(
        "/api/settings/models",
        json={
            "endpoints": [
                {
                    "name": "vllm_local",
                    "provider": "openai_compatible",
                    "model_id": "qwen2.5-coder-32b",
                    "base_url": "http://127.0.0.1:8000/v1",
                    "new_api_keys": ["sk-localtestsecret1234567890abc"],
                    "temperature": 0.1,
                    "max_tokens": 8192,
                }
            ]
        },
    )
    assert put_models.status_code == 200
    assert "sk-localtestsecret" not in put_models.text
    assert models_cfg.exists()
    assert json.loads(models_cfg.read_text(encoding="utf-8"))["endpoints"]["vllm_local"]["model_id"] == "qwen2.5-coder-32b"

    # 4. Create Project + Inspect Repo
    create_resp = client.post(
        "/api/projects",
        json={
            "name": "payment-gateway",
            "root_path": str(repo_dir),
            "specification": "Implement RS256 JWT verification middleware and pytest tests.",
            "target_branch": "master",
            "integration_policy": "MANUAL_REVIEW",
        },
    )
    assert create_resp.status_code == 201
    proj_id = create_resp.json()["project"]["project_id"]

    list_resp = client.get("/api/projects")
    assert list_resp.status_code == 200
    assert any(p["project_id"] == proj_id for p in list_resp.json()["projects"])

    inspect_resp = client.post(f"/api/projects/{proj_id}/inspect")
    assert inspect_resp.status_code == 200
    insp = inspect_resp.json()
    assert insp["exists"] is True
    assert insp["observed_facts"]["is_git_repository"] is True
    # Workspace .env must never show up in scanned files
    assert all(not f.endswith(".env") for f in insp["files"])

    # 5. Generate Plan + Hash-Guarded Approval Gate
    plan_resp = client.post(f"/api/projects/{proj_id}/plan")
    assert plan_resp.status_code == 200
    plan_data = plan_resp.json()
    expected_hash = plan_data["review"]["content_hash"]
    assert plan_data["graph"]["metrics"]["tasks_count"] >= 1

    # Wrong hash must fail closed (400)
    bad_approve = client.post(
        f"/api/projects/{proj_id}/plan/approve",
        json={"expected_content_hash": "sha256:badhash", "notes": "Approve"},
    )
    assert bad_approve.status_code == 400

    # Valid hash succeeds
    good_approve = client.post(
        f"/api/projects/{proj_id}/plan/approve",
        json={"expected_content_hash": expected_hash, "notes": "Approved for isolated worktree execution."},
    )
    assert good_approve.status_code == 200
    assert good_approve.json()["graph"]["status"] == "APPROVED"

    # 6. DynamicModelRouter Dry-Run & Economics Budget Mutation
    dry_run = client.post(
        "/api/models/dry-run",
        json={
            "task_title": "Implement database migration for JWT revocation",
            "task_description": "Add PostgreSQL schema index migration and verification tests.",
            "project_id": proj_id,
        },
    )
    assert dry_run.status_code == 200
    dr_json = dry_run.json()
    assert len(dr_json["candidate_scores"]) >= 1
    assert dr_json["selected_provider"]

    budget_mut = client.post(
        f"/api/projects/{proj_id}/budget",
        json={"new_max_spend_usd": 25.0, "reason": "Allow full integration test pass"},
    )
    assert budget_mut.status_code == 200
    assert budget_mut.json()["economics"]["budget_limit_usd"] == 25.0

    # 7. Docs Audit & Morning Report & Failures & Policies
    doc_audit = client.post(f"/api/projects/{proj_id}/docs/audit", json={"execute_snippets": False})
    assert doc_audit.status_code == 200
    assert "release_gate" in doc_audit.json()

    morning = client.get(f"/api/projects/{proj_id}/morning-report")
    assert morning.status_code == 200
    assert "AEO" in morning.json()["markdown"]

    failures = client.get(f"/api/projects/{proj_id}/failures")
    assert failures.status_code == 200
    assert failures.json()["failures"] == []

    policies = client.get("/api/policies")
    assert policies.status_code == 200
    assert "active_policy" in policies.json()


def test_event_bus_redacts_secrets() -> None:
    bus = OrchestrationEventBus()
    stored = bus.publish(
        OrchestrationEvent(
            event_type=OrchestrationEventType.RUNTIME_EVENT,
            task_id="TASK-001",
            payload={
                "project_id": "PRJ-123",
                "output": "Connected to postgres://admin:SuperSecretPass99@db.host:5432/aeo with AIzaSySuperSecretKey12345678901234",
                "signature_line": "def verify_jwt(token: str, key: str) -> dict:",
            },
        )
    )
    out = stored.payload["output"]
    assert "SuperSecretPass99" not in out
    assert "AIzaSySuperSecretKey" not in out
    assert "[REDACTED" in out
    assert stored.payload["signature_line"] == "def verify_jwt(token: str, key: str) -> dict:"


def test_remote_binding_requires_auth_token(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="auth_token"):
        create_ui_app(db_path=str(tmp_path / "x.db"), allow_remote=True, auth_token="")

    app = create_ui_app(db_path=str(tmp_path / "x.db"), allow_remote=True, auth_token="top-secret-token")
    client = TestClient(app)
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/projects").status_code == 401
    assert client.get("/api/projects", headers={"Authorization": "Bearer top-secret-token"}).status_code == 200


def test_plan1_settings_health_and_github_endpoints(tmp_path: Path) -> None:
    db_file = tmp_path / "plan1_ui.db"
    env_file = tmp_path / ".env"
    repo_dir = tmp_path / "sample_repo"
    repo_dir.mkdir()

    app = create_ui_app(
        db_path=str(db_file),
        env_path=str(env_file),
    )
    client = TestClient(app)

    health = client.get("/api/health").json()
    assert "docker_sandbox" in health
    assert "distributed_gate" in health
    assert health["distributed_gate"]["enabled"] is False

    gh = client.get("/api/github/status")
    assert gh.status_code == 200
    assert "gh_installed" in gh.json()

    created = client.post(
        "/api/projects",
        json={
            "name": "plan1-ui-proj",
            "root_path": str(repo_dir),
            "specification": "Add healthz endpoint cleanly.",
            "target_branch": "master",
            "integration_policy": "MANUAL_REVIEW",
            "execution_strategy": "adaptive",
            "execution_sandbox": "worktree_local",
        },
    )
    assert created.status_code == 201
    pid = created.json()["project"]["project_id"]
    assert created.json()["project"]["metadata"]["execution_strategy"] == "adaptive"

    upd = client.put(
        f"/api/projects/{pid}/settings",
        json={
            "execution_strategy": "squad",
            "execution_sandbox": "auto",
            "integration_policy": "DIRECT_MERGE",
            "repo_memory_enabled": True,
        },
    )
    assert upd.status_code == 200
    meta = upd.json()["project"]["metadata"]
    assert meta["execution_strategy"] == "squad"
    assert meta["execution_sandbox"] == "auto"
    assert meta["integration_policy"] == "DIRECT_MERGE"
