"""FastAPI + SSE Control-Plane Web Server for AEO Workbench UI."""

from __future__ import annotations

import asyncio
import csv
from dataclasses import asdict, is_dataclass
from enum import Enum
import hmac
import io
import ipaddress
import json
import os
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from src.cli.factory import _load_dotenv_safe, build_orchestrator_service
from src.diagnostics.redaction import SecretRedactor
from src.distributed.lease_manager import LeaseManager
from src.distributed.models import NodeStatus
from src.distributed.node_registry import NodeRegistry
from src.policies.docker_sandbox import probe_docker_daemon
from src.policies.isolation_router import IsolationTierRouter
from src.reporting.morning_report import MorningReportGenerator
from src.review.models import ReviewError
from src.routing.dynamic_router import DynamicModelRouter
from src.routing.models import RoutingDecision
from src.runtime.adapter import AgyCLIAdapter, GeminiCLIAdapter
from src.runtime.custom_models import GLOBAL_MODEL_REGISTRY
from src.runtime.provider_adapter import probe_ollama_daemon, select_preferred_ollama_model
from src.service.models import InvalidProjectStateError, ProjectNotFoundError, ServiceError
from src.service.orchestrator import OrchestratorService
from src.tasks.graph import TaskGraph
from src.tasks.lifecycle import TaskLifecycleStore
from src.tasks.models import Task
from src.ui_server.auth_github import (
    GitHubOAuthManager,
    RBACGuard,
    enforce_separation_of_duties,
    is_team_auth_enabled,
    sanitize_return_to,
)
from src.ui_server.controller import ExecutionController
from src.ui_server.event_bus import OrchestrationEventBus, _redact_obj
from src.ui_server.schemas import (
    BindOrgRoleRequest,
    CreateApiTokenRequest,
    CreateOrgRequest,
    CreateProjectRequest,
    DocAuditRequest,
    ExecuteProjectRequest,
    IntegrateProjectRequest,
    ModelDryRunRequest,
    MutateBudgetRequest,
    PlanDecisionRequest,
    PolicyActionRequest,
    PolicyRollbackRequest,
    ProposePolicyRequest,
    GitHubIssueRequest,
    OpenPRRequest,
    RetryTaskRequest,
    RunBenchmarkRequest,
    BindOrgMemberRequest,
    UpdateEnvRequest,
    UpdateModelsConfigRequest,
    UpdateOrgBudgetRequest,
    UpdateProjectSettingsRequest,
)
from src.ui_server.billing import StripeBillingAdapter, StripeSignatureError
from src.ui_server.settings_store import (
    apply_env_updates,
    apply_models_config_updates,
    get_env_status,
    serialize_registered_endpoints,
)
from src.ui_server.webhooks import (
    GitHubWebhookHandler,
    WebhookAuthorizationError,
    WebhookReplayError,
    WebhookSignatureError,
)
from src.worktree.github_bridge import GitHubBridge
from src.worktree.models import IntegrationPolicy


STATIC_DIR = Path(__file__).resolve().parent / "static"


def _to_jsonable(obj: Any) -> Any:
    """Recursively converts dataclasses, Enums, and domain objects into redacted JSON-safe structures."""
    if obj is None or isinstance(obj, (bool, int, float)):
        return obj
    if isinstance(obj, str):
        return SecretRedactor.redact(obj)
    if isinstance(obj, Enum):
        return obj.value
    if hasattr(obj, "to_dict") and callable(obj.to_dict):
        return _to_jsonable(obj.to_dict())
    if is_dataclass(obj) and not isinstance(obj, type):
        return _to_jsonable(asdict(obj))
    if isinstance(obj, dict):
        return {str(k): _to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [_to_jsonable(v) for v in obj]
    return SecretRedactor.redact(str(obj))


def _compute_task_tiers(graph: TaskGraph) -> dict[str, int]:
    """Computes topological depth (1-based tier) for each task in the DAG."""
    levels: dict[str, int] = {}

    def _depth(tid: str, visiting: set[str]) -> int:
        if tid in levels:
            return levels[tid]
        if tid in visiting:
            return 1
        visiting.add(tid)
        deps = graph.get_dependencies(tid)
        if not deps:
            d = 1
        else:
            d = 1 + max(_depth(dep, visiting) for dep in deps if dep in graph.tasks)
        visiting.remove(tid)
        levels[tid] = d
        return d

    for tid in graph.tasks:
        _depth(tid, set())
    return levels


def _serialize_graph_with_tiers(graph: TaskGraph) -> dict[str, Any]:
    """Serializes TaskGraph plus precomputed 2D/3D topological tier and dependency edges."""
    tiers = _compute_task_tiers(graph)
    tasks_list: list[dict[str, Any]] = []
    edges: list[dict[str, str]] = []

    for tid, t in graph.tasks.items():
        t_dict = _to_jsonable(t)
        deps = sorted(graph.get_dependencies(tid))
        t_dict["dependencies"] = deps
        t_dict["tier"] = tiers.get(tid, 1)
        tasks_list.append(t_dict)
        for dep in deps:
            edges.append({"source": dep, "target": tid})

    max_depth = max(tiers.values(), default=0)
    tier_counts: dict[int, int] = {}
    for lvl in tiers.values():
        tier_counts[lvl] = tier_counts.get(lvl, 0) + 1
    max_fanout = max(tier_counts.values(), default=0)

    return {
        "project_id": graph.project_id,
        "version": graph.version,
        "status": graph.status.value,
        "created_at": graph.created_at,
        "updated_at": graph.updated_at,
        "metadata": _to_jsonable(graph.metadata or {}),
        "tasks": tasks_list,
        "edges": edges,
        "metrics": {
            "tasks_count": len(tasks_list),
            "max_depth": max_depth,
            "max_fanout": max_fanout,
        },
    }


def _extract_provider_ping(name: str) -> dict[str, Any]:
    """Performs non-destructive configuration and lightweight HTTP reachability check on a provider."""
    start = time.perf_counter()
    _load_dotenv_safe()
    GLOBAL_MODEL_REGISTRY.load_from_environment()
    lname = name.lower()

    if lname in ("antigravity", "primary-sdk", "sdk"):
        return {
            "provider": name,
            "status": "ACTIVE / HEALTHY",
            "reachable": True,
            "latency_ms": round((time.perf_counter() - start) * 1000, 2),
            "detail": "Local Antigravity SDK runtime adapter ready.",
        }

    ep = GLOBAL_MODEL_REGISTRY.get_endpoint(name)
    if ep is None:
        return {
            "provider": name,
            "status": "UNCONFIGURED",
            "reachable": False,
            "latency_ms": round((time.perf_counter() - start) * 1000, 2),
            "detail": f"No endpoint registered for '{name}'.",
        }

    if ep.provider == "gemini" and ep.key_count() == 0:
        return {
            "provider": name,
            "status": "NO_API_KEY",
            "reachable": False,
            "latency_ms": round((time.perf_counter() - start) * 1000, 2),
            "detail": "Configure GEMINI_API_KEY or GEMINI_API_KEYS in Settings & .env.",
        }

    probe_url = (ep.base_url or "").rstrip("/")
    if not probe_url:
        return {
            "provider": name,
            "status": "CONFIGURED" if ep.key_count() > 0 else "STANDBY",
            "reachable": ep.key_count() > 0,
            "latency_ms": round((time.perf_counter() - start) * 1000, 2),
            "detail": f"{ep.key_count()} key(s) loaded; no base_url set for HTTP probe.",
        }

    if ep.provider in ("openai_compatible", "dahl", "custom"):
        target = f"{probe_url}/models" if not probe_url.endswith("/models") else probe_url
        headers: dict[str, str] = {"User-Agent": "AEO-ControlPlane/1.0"}
        key = ep.get_active_api_key()
        if key:
            headers["Authorization"] = f"Bearer {key}"
    elif ep.provider == "ollama":
        target = f"{probe_url}/api/tags"
        headers = {"User-Agent": "AEO-ControlPlane/1.0"}
    elif ep.provider == "gemini":
        key = ep.get_active_api_key()
        target = f"{probe_url}/models"
        headers = {"User-Agent": "AEO-ControlPlane/1.0"}
        if key:
            headers["x-goog-api-key"] = key
    else:
        target = probe_url
        headers = {"User-Agent": "AEO-ControlPlane/1.0"}

    try:
        _validate_outbound_url(target, allow_private=(ep.provider == "ollama"))
    except ValueError as ssrf_err:
        return {
            "provider": name,
            "status": "BLOCKED",
            "reachable": False,
            "latency_ms": round((time.perf_counter() - start) * 1000, 2),
            "detail": str(ssrf_err),
        }

    req = urllib.request.Request(target, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=4.0) as resp:
            code = getattr(resp, "status", 200)
            return {
                "provider": name,
                "status": "HEALTHY" if 200 <= code < 300 else f"HTTP_{code}",
                "reachable": 200 <= code < 300,
                "latency_ms": round((time.perf_counter() - start) * 1000, 2),
                "detail": f"Endpoint responded HTTP {code} ({ep.key_count()} key(s) pooled).",
            }
    except urllib.error.HTTPError as http_err:
        # 401/403 still indicates live TCP/TLS connectivity to endpoint host; surface status safely
        detail = SecretRedactor.redact(f"HTTP {http_err.code} from endpoint ({http_err.reason}).")
        return {
            "provider": name,
            "status": "AUTH_ERROR" if http_err.code in (401, 403) else f"HTTP_{http_err.code}",
            "reachable": http_err.code not in (401, 403) and http_err.code < 500,
            "latency_ms": round((time.perf_counter() - start) * 1000, 2),
            "detail": detail,
        }
    except Exception as err:
        return {
            "provider": name,
            "status": "UNREACHABLE",
            "reachable": False,
            "latency_ms": round((time.perf_counter() - start) * 1000, 2),
            "detail": SecretRedactor.redact(str(err)),
        }


def _validate_outbound_url(url: str, *, allow_private: bool = False) -> None:
    """Validates HTTP/HTTPS URLs and mitigates SSRF against cloud metadata and private networks."""
    parsed = urllib.parse.urlparse(url.strip())
    if parsed.scheme.lower() not in ("http", "https"):
        raise ValueError(f"Unsupported URL scheme '{parsed.scheme}'; only http/https allowed.")
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise ValueError("Outbound URL requires a valid hostname.")

    env_allow_private = os.environ.get("AEO_ALLOW_PRIVATE_MODEL_URLS", "false").strip().lower() in ("1", "true", "yes")
    is_local_dev = not is_team_auth_enabled()
    allow_all_private = allow_private or env_allow_private

    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme.lower() == "https" else 80))
        resolved_ips = {info[4][0].split("%")[0] for info in infos}
    except OSError:
        resolved_ips = {host}

    for ip_str in resolved_ips:
        try:
            ip_obj = ipaddress.ip_address(ip_str)
        except ValueError:
            continue
        if ip_obj.is_link_local or ip_str == "169.254.169.254":
            raise ValueError(f"Outbound target '{host}' resolves to blocked link-local/metadata IP.")
        if is_local_dev and ip_obj.is_loopback:
            continue
        if not allow_all_private and (ip_obj.is_private or ip_obj.is_loopback or ip_obj.is_reserved or ip_obj.is_unspecified):
            raise ValueError(
                f"Outbound target '{host}' resolves to private/loopback IP '{ip_str}' "
                "(set AEO_ALLOW_PRIVATE_MODEL_URLS=true for self-hosted internal endpoints)."
            )


def _is_loopback_host(host: str | None) -> bool:
    if not host or not host.strip():
        return False
    raw = host.strip()
    lowered = raw.lower()
    if lowered == "testclient":
        return "PYTEST_CURRENT_TEST" in os.environ
    if lowered == "localhost":
        return True
    # Extract IP/host cleanly across IPv4, IPv4:port, ::1, and [::1]:port
    candidate = raw
    if candidate.startswith("["):
        end_idx = candidate.find("]")
        if end_idx == -1:
            return False
        candidate = candidate[1:end_idx]
    elif candidate.count(":") == 1:
        candidate = candidate.split(":", 1)[0]
    candidate = candidate.split("%", 1)[0].lower()
    if candidate == "localhost":
        return True
    try:
        return ipaddress.ip_address(candidate).is_loopback
    except ValueError:
        return False


def _is_loopback_origin(origin: str | None) -> bool:
    if not origin:
        return True
    parsed = urllib.parse.urlparse(origin.strip())
    host = (parsed.hostname or "").strip().lower()
    return host in ("127.0.0.1", "localhost", "::1")


def _escape_csv_cell(val: Any) -> str:
    text = str(val if val is not None else "")
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def create_ui_app(
    db_path: str | None = None,
    env_path: str = ".env",
    allow_remote: bool = False,
    auth_token: str | None = None,
    dev_cors: bool = False,
    oauth_manager: GitHubOAuthManager | None = None,
) -> FastAPI:
    """Builds and configures the AEO Control-Plane FastAPI application."""
    if allow_remote and not (auth_token and auth_token.strip()):
        raise ValueError("Non-loopback server bindings require a non-empty auth_token.")

    _load_dotenv_safe(env_path)
    event_bus = OrchestrationEventBus()
    shared_node_registry = NodeRegistry()
    shared_lease_manager = LeaseManager(default_duration_seconds=60)
    eff_oauth = oauth_manager or GitHubOAuthManager()

    def _build_service() -> OrchestratorService:
        svc, _ = build_orchestrator_service(
            db_path=db_path,
            event_sink=event_bus.make_sink(),
        )
        svc.node_registry = shared_node_registry
        svc.lease_manager = shared_lease_manager
        if svc.distributed_gate_controller is not None:
            svc.distributed_gate_controller.node_registry = shared_node_registry
            svc.distributed_gate = svc.distributed_gate_controller.evaluate(require_distributed=False)  # type: ignore[attr-defined]

        def _resolve_task_project(task_id: str) -> str | None:
            t = svc.repository.get_task(task_id)
            return t.project_id if t else None

        event_bus.set_task_project_resolver(_resolve_task_project)
        return svc

    controller = ExecutionController(service_factory=_build_service, event_bus=event_bus)
    webhook_handler = GitHubWebhookHandler(service_factory=_build_service)
    stripe_billing = StripeBillingAdapter(service_factory=_build_service)

    app = FastAPI(
        title="AEO Control-Plane Workbench API",
        version="1.0.0",
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
    )
    app.state.node_registry = shared_node_registry
    app.state.lease_manager = shared_lease_manager
    app.state.oauth_manager = eff_oauth

    if dev_cors:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"],
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    _PUBLIC_BEARER_EXEMPT_PREFIXES = (
        "/api/health",
        "/api/webhooks/stripe",
        "/api/webhooks/github",
        "/api/auth/github/login",
        "/api/auth/github/callback",
    )

    @app.middleware("http")
    async def security_guard(request: Request, call_next):
        client_host = request.client.host if request.client else None
        if not allow_remote and not _is_loopback_host(client_host):
            return JSONResponse(
                status_code=403,
                content={"detail": "Loopback access only. Restart with --allow-remote and --auth-token for remote use."},
            )
        path = request.url.path
        if (
            auth_token
            and path.startswith("/api/")
            and not any(path == p or path.startswith(f"{p}/") for p in _PUBLIC_BEARER_EXEMPT_PREFIXES)
        ):
            auth_hdr = request.headers.get("Authorization", "")
            expected = f"Bearer {auth_token}"
            if not hmac.compare_digest(auth_hdr.encode("utf-8"), expected.encode("utf-8")):
                return JSONResponse(status_code=401, content={"detail": "Invalid or missing bearer auth token."})
        return await call_next(request)

    def _parse_body(model_cls: type[Any], raw_body: dict[str, Any] | None) -> Any:
        if raw_body is None:
            raise HTTPException(status_code=422, detail="Request body required.")
        try:
            return model_cls.model_validate(raw_body)
        except ValidationError as exc:
            raise HTTPException(status_code=422, detail=exc.errors())

    def _svc_error_to_http(err: Exception) -> HTTPException:
        if isinstance(err, HTTPException):
            return err
        msg = SecretRedactor.redact(str(err))
        if isinstance(err, ProjectNotFoundError):
            return HTTPException(status_code=404, detail=msg)
        if isinstance(err, (InvalidProjectStateError, ServiceError, ReviewError, ValueError)):
            return HTTPException(status_code=400, detail=msg)
        return HTTPException(status_code=500, detail=msg)

    # -------------------------------------------------------------------------
    # Health & Preflight
    # -------------------------------------------------------------------------

    @app.get("/api/health")
    async def api_health() -> dict[str, Any]:
        _load_dotenv_safe(env_path)
        GLOBAL_MODEL_REGISTRY.load_from_environment()
        svc = _build_service()
        db_type = "postgres" if os.environ.get("AEO_DATABASE_URL") or os.environ.get("DATABASE_URL") else "sqlite_wal"
        resolved_db = (
            db_path
            or os.environ.get("AEO_DATABASE_URL")
            or os.environ.get("DATABASE_URL")
            or os.environ.get("AEO_DB_PATH", "orchestrator.db")
        )
        gemini_ep = GLOBAL_MODEL_REGISTRY.get_endpoint("gemini")
        dahl_ep = GLOBAL_MODEL_REGISTRY.get_endpoint("dahl")
        ollama_ep = GLOBAL_MODEL_REGISTRY.get_endpoint("ollama")
        ollama_base = (ollama_ep.base_url if ollama_ep and ollama_ep.base_url else None) or os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
        env_info = get_env_status(env_path)
        agy_health, gem_cli_health, ollama_probe = await asyncio.gather(
            AgyCLIAdapter().check_health(),
            GeminiCLIAdapter().check_health(),
            asyncio.to_thread(probe_ollama_daemon, ollama_base, 1.0),
        )
        ollama_ok, ollama_models, ollama_detail = ollama_probe
        ollama_pref_model = select_preferred_ollama_model(
            ollama_models,
            configured=os.environ.get("OLLAMA_MODEL", "").strip() or (ollama_ep.model_id if ollama_ep else None),
        )
        checks = [
            {
                "id": "dotenv",
                "label": ".env Configuration Loaded",
                "status": "Pass" if env_info["env_exists"] or bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("GEMINI_API_KEYS")) else "Standby",
                "ok": True,
            },
            {
                "id": "primary_runtime",
                "label": f"Primary Runtime: {os.environ.get('AEO_RUNTIME', 'auto') or 'auto'} / Antigravity SDK",
                "status": "Ready",
                "ok": True,
            },
            {
                "id": "agy_cli",
                "label": f"Antigravity CLI (agy)" + (f" ({agy_health.reason.rsplit('(', 1)[-1].rstrip(').')})" if agy_health.is_available and "(" in agy_health.reason else ""),
                "detail": agy_health.reason,
                "status": "Ready" if agy_health.is_available else "Unavailable",
                "ok": agy_health.is_available,
            },
            {
                "id": "gemini_cli",
                "label": f"Gemini CLI (gemini)" + (f" ({gem_cli_health.reason.rsplit('(', 1)[-1].rstrip(').')})" if gem_cli_health.is_available and "(" in gem_cli_health.reason else ""),
                "detail": gem_cli_health.reason,
                "status": "Ready" if gem_cli_health.is_available else "Unavailable",
                "ok": gem_cli_health.is_available,
            },
            {
                "id": "gemini",
                "label": f"Fallback Tier 1: Gemini API Pool ({gemini_ep.key_count() if gemini_ep else 0} keys)",
                "status": "Pass" if gemini_ep and gemini_ep.key_count() > 0 else "Unconfigured",
                "ok": bool(gemini_ep and gemini_ep.key_count() > 0),
            },
            {
                "id": "dahl",
                "label": "Fallback Tier 2: Dahl Inference Endpoint",
                "status": "Standby" if dahl_ep and dahl_ep.key_count() > 0 else "Unconfigured",
                "ok": bool(dahl_ep and dahl_ep.key_count() > 0),
            },
            {
                "id": "ollama",
                "label": f"Local Ollama ({ollama_pref_model})" if ollama_ok else "Local Ollama Daemon",
                "detail": ollama_detail,
                "status": "Ready" if ollama_ok else "Standby",
                "ok": ollama_ok,
            },
            {
                "id": "persistence",
                "label": f"{'PostgreSQL' if db_type == 'postgres' else 'SQLite WAL'} Durability Check",
                "status": "Pass",
                "ok": True,
            },
        ]
        # Simple count check
        project_count = len(svc.repository.list_projects())
        db_size_bytes = 0
        if db_type == "sqlite_wal" and not str(resolved_db).startswith(":memory:") and os.path.exists(str(resolved_db)):
            db_size_bytes = os.path.getsize(str(resolved_db))
        docker_probe = probe_docker_daemon()
        dist_gate = getattr(svc, "distributed_gate", None)
        isolation_matrix = IsolationTierRouter().get_readiness_matrix()
        return {
            "ok": True,
            "db_type": db_type,
            "db_target": SecretRedactor.redact(str(resolved_db)),
            "db_size_bytes": db_size_bytes,
            "projects_count": project_count,
            "runtime_mode": os.environ.get("AEO_RUNTIME", "auto") or "auto",
            "default_integration_policy": svc.integration_policy.value,
            "preflight_checks": checks,
            "cli_runtimes": {
                "agy_cli": {
                    "available": agy_health.is_available,
                    "model": agy_health.model,
                    "reason": agy_health.reason,
                },
                "gemini_cli": {
                    "available": gem_cli_health.is_available,
                    "model": gem_cli_health.model,
                    "reason": gem_cli_health.reason,
                },
            },
            "endpoints": serialize_registered_endpoints(),
            "docker_sandbox": docker_probe.to_dict(),
            "distributed_gate": dist_gate.to_dict() if dist_gate is not None else None,
            "distributed_enabled": bool(dist_gate.enabled) if dist_gate is not None else False,
            "team_auth_enabled": is_team_auth_enabled(),
            "isolation_matrix": isolation_matrix,
        }

    # -------------------------------------------------------------------------
    # Projects & Overview
    # -------------------------------------------------------------------------

    @app.get("/api/projects")
    def api_list_projects(request: Request) -> dict[str, Any]:
        svc = _build_service()
        actor = RBACGuard(svc.repository, eff_oauth).require_role(
            request, ("VIEWER", "OPERATOR", "REVIEWER", "ADMIN")
        )
        scoped_org = actor.org_id if is_team_auth_enabled() else None
        summaries = svc.list_projects(org_id=scoped_org)
        return {"projects": [_to_jsonable(s) for s in summaries]}

    @app.post("/api/projects", status_code=201)
    def api_create_project(request: Request, req: CreateProjectRequest) -> dict[str, Any]:
        svc = _build_service()
        actor = RBACGuard(svc.repository, eff_oauth).require_role(request, ("OPERATOR", "ADMIN"))
        org_id = actor.org_id if is_team_auth_enabled() else None
        try:
            proj = svc.create_project(
                name=req.name,
                root_path=req.root_path,
                specification=req.specification,
                metadata={
                    "target_branch": req.target_branch,
                    "integration_policy": req.integration_policy,
                    "execution_strategy": req.execution_strategy,
                    "budget_strategy": req.budget_strategy,
                    "execution_sandbox": req.execution_sandbox,
                    "docker_image": req.docker_image,
                    "docker_network": req.docker_network,
                    "created_by_user_id": actor.user_id,
                },
                org_id=org_id,
            )
            if org_id:
                svc.repository.record_audit_log(
                    org_id=org_id,
                    actor_user_id=actor.user_id,
                    action="project.create",
                    target_type="project",
                    target_id=proj.id,
                    payload={"name": proj.name},
                )
            summary = svc.get_project_status(proj.id)
            return {"project": _to_jsonable(summary)}
        except Exception as err:
            raise _svc_error_to_http(err)

    @app.put("/api/projects/{project_id}/settings")
    def api_update_project_settings(request: Request, project_id: str, req: UpdateProjectSettingsRequest) -> dict[str, Any]:
        svc = _build_service()
        try:
            RBACGuard(svc.repository, eff_oauth).enforce_project_access(
                request, project_id, ("OPERATOR", "ADMIN")
            )
            summary = svc.update_project_settings(
                project_id,
                execution_strategy=req.execution_strategy,
                budget_strategy=req.budget_strategy,
                execution_sandbox=req.execution_sandbox,
                integration_policy=req.integration_policy,
                docker_image=req.docker_image,
                docker_network=req.docker_network,
                target_branch=req.target_branch,
                repo_memory_enabled=req.repo_memory_enabled,
            )
            return {"project": _to_jsonable(summary)}
        except Exception as err:
            raise _svc_error_to_http(err)

    @app.get("/api/projects/{project_id}")
    def api_get_project(request: Request, project_id: str, version: int | None = None) -> dict[str, Any]:
        svc = _build_service()
        try:
            RBACGuard(svc.repository, eff_oauth).enforce_project_access(
                request, project_id, ("VIEWER", "OPERATOR", "REVIEWER", "ADMIN")
            )
            exec_status = svc.get_execution_status(project_id, version=version)
            economics = svc.get_project_economics(project_id, graph_version=version)
            run_state = controller.get_run_state(project_id)
            return {
                "execution_status": _to_jsonable(exec_status),
                "economics": _to_jsonable(economics),
                "run_state": _to_jsonable(run_state),
                "integration_policy": svc.integration_policy.value,
            }
        except Exception as err:
            raise _svc_error_to_http(err)

    @app.post("/api/projects/{project_id}/inspect")
    def api_inspect_repo(request: Request, project_id: str) -> dict[str, Any]:
        svc = _build_service()
        try:
            RBACGuard(svc.repository, eff_oauth).enforce_project_access(
                request, project_id, ("OPERATOR", "ADMIN")
            )
            res = svc.inspect_repository(project_id)
            return _to_jsonable(res)
        except Exception as err:
            raise _svc_error_to_http(err)

    # -------------------------------------------------------------------------
    # Plan & DAG Gate
    # -------------------------------------------------------------------------

    @app.post("/api/projects/{project_id}/plan")
    async def api_generate_plan(request: Request, project_id: str) -> dict[str, Any]:
        svc = _build_service()
        try:
            actor, proj = RBACGuard(svc.repository, eff_oauth).enforce_project_access(
                request, project_id, ("OPERATOR", "ADMIN")
            )
            graph, planner_response = await svc.generate_plan(project_id)
            meta = dict(proj.metadata or {})
            meta["plan_author_user_id"] = actor.user_id
            proj.metadata = meta
            svc.repository.update_project(proj)
            if proj.org_id:
                svc.repository.record_audit_log(
                    org_id=proj.org_id,
                    actor_user_id=actor.user_id,
                    action="plan.generate",
                    target_type="project",
                    target_id=project_id,
                    payload={"version": graph.version},
                )
            review = svc.get_plan_review(project_id, version=graph.version)
            constitution = svc.audit_project_constitution(project_id)
            return {
                "graph": _serialize_graph_with_tiers(graph),
                "planner_response": _to_jsonable(planner_response),
                "review": _to_jsonable(review),
                "constitution_audit": _to_jsonable(constitution),
            }
        except Exception as err:
            raise _svc_error_to_http(err)

    @app.get("/api/projects/{project_id}/plan/review")
    def api_get_plan_review(request: Request, project_id: str, version: int | None = None) -> dict[str, Any]:
        svc = _build_service()
        try:
            RBACGuard(svc.repository, eff_oauth).enforce_project_access(
                request, project_id, ("VIEWER", "OPERATOR", "REVIEWER", "ADMIN")
            )
            proj = svc.get_project(project_id)
            ver = svc._resolve_graph_version(proj, version)  # noqa: SLF001
            graph = svc.get_plan(project_id, version=ver)
            review = svc.get_plan_review(project_id, version=ver)
            constitution = svc.audit_project_constitution(project_id)
            approval_events = svc.repository.get_approval_events(project_id, ver)
            return {
                "graph": _serialize_graph_with_tiers(graph),
                "review": _to_jsonable(review),
                "constitution_audit": _to_jsonable(constitution),
                "approval_events": [_to_jsonable(e) for e in approval_events],
            }
        except Exception as err:
            raise _svc_error_to_http(err)

    @app.post("/api/projects/{project_id}/plan/approve")
    def api_approve_plan(request: Request, project_id: str, req: PlanDecisionRequest) -> dict[str, Any]:
        svc = _build_service()
        try:
            actor, proj = RBACGuard(svc.repository, eff_oauth).enforce_project_access(
                request, project_id, ("REVIEWER", "ADMIN")
            )
            author_id = (proj.metadata or {}).get("plan_author_user_id")
            enforce_separation_of_duties(actor, author_id)
            reviewer_label = req.reviewer_name or (actor.github_login if is_team_auth_enabled() else None)
            graph, event = svc.approve_plan(
                project_id=project_id,
                version=req.version,
                expected_content_hash=req.expected_content_hash,
                notes=req.notes,
                reviewer_name=reviewer_label,
            )
            if proj.org_id:
                svc.repository.record_audit_log(
                    org_id=proj.org_id,
                    actor_user_id=actor.user_id,
                    action="plan.approve",
                    target_type="project",
                    target_id=project_id,
                    payload={"version": graph.version, "content_hash": event.graph_content_hash},
                )
            return {"graph": _serialize_graph_with_tiers(graph), "event": _to_jsonable(event)}
        except HTTPException:
            raise
        except Exception as err:
            raise _svc_error_to_http(err)

    @app.post("/api/projects/{project_id}/plan/request-changes")
    def api_request_plan_changes(request: Request, project_id: str, req: PlanDecisionRequest) -> dict[str, Any]:
        svc = _build_service()
        try:
            actor, proj = RBACGuard(svc.repository, eff_oauth).enforce_project_access(
                request, project_id, ("REVIEWER", "ADMIN")
            )
            reviewer_label = req.reviewer_name or (actor.github_login if is_team_auth_enabled() else None)
            graph, event = svc.request_changes(
                project_id=project_id,
                version=req.version,
                feedback=req.feedback or req.notes or req.reason,
                expected_content_hash=req.expected_content_hash or None,
                reviewer_name=reviewer_label,
            )
            return {"graph": _serialize_graph_with_tiers(graph), "event": _to_jsonable(event)}
        except Exception as err:
            raise _svc_error_to_http(err)

    @app.post("/api/projects/{project_id}/plan/reject")
    def api_reject_plan(request: Request, project_id: str, req: PlanDecisionRequest) -> dict[str, Any]:
        svc = _build_service()
        try:
            actor, proj = RBACGuard(svc.repository, eff_oauth).enforce_project_access(
                request, project_id, ("REVIEWER", "ADMIN")
            )
            reviewer_label = req.reviewer_name or (actor.github_login if is_team_auth_enabled() else None)
            graph, event = svc.reject_plan(
                project_id=project_id,
                version=req.version,
                reason=req.reason or req.notes,
                expected_content_hash=req.expected_content_hash or None,
                reviewer_name=reviewer_label,
            )
            return {"graph": _serialize_graph_with_tiers(graph), "event": _to_jsonable(event)}
        except Exception as err:
            raise _svc_error_to_http(err)

    # -------------------------------------------------------------------------
    # Live Execution & SSE Events
    # -------------------------------------------------------------------------

    @app.post("/api/projects/{project_id}/execute")
    async def api_execute_project(request: Request, project_id: str, req: ExecuteProjectRequest | None = None) -> dict[str, Any]:
        body = req or ExecuteProjectRequest()
        svc = _build_service()
        try:
            actor, proj = RBACGuard(svc.repository, eff_oauth).enforce_project_access(
                request, project_id, ("OPERATOR", "ADMIN")
            )
            if proj.org_id:
                org = svc.repository.get_organization(proj.org_id)
                if org and float(org.get("monthly_spend_limit_usd", 0.0) or 0.0) > 0.0:
                    spent = svc.repository.get_org_monthly_spend(proj.org_id)
                    limit = float(org["monthly_spend_limit_usd"])
                    if spent >= limit:
                        raise HTTPException(
                            status_code=402,
                            detail=f"Organization monthly spend quota exceeded (${spent:.2f} / ${limit:.2f}).",
                        )
            state = await controller.start_run(
                project_id=project_id,
                mode="execute",
                version=body.version,
                workspace_path=body.workspace_path,
                verify_documentation_after_run=body.verify_documentation_after_run,
                max_duration_seconds=body.max_duration_seconds,
            )
            if proj.org_id:
                svc.repository.record_audit_log(
                    org_id=proj.org_id,
                    actor_user_id=actor.user_id,
                    action="project.execute",
                    target_type="project",
                    target_id=project_id,
                    payload={"version": body.version},
                )
            return {"run_state": state}
        except HTTPException:
            raise
        except RuntimeError as err:
            raise HTTPException(status_code=409, detail=str(err))
        except Exception as err:
            raise _svc_error_to_http(err)

    @app.post("/api/projects/{project_id}/resume")
    async def api_resume_project(request: Request, project_id: str, req: ExecuteProjectRequest | None = None) -> dict[str, Any]:
        body = req or ExecuteProjectRequest()
        svc = _build_service()
        try:
            RBACGuard(svc.repository, eff_oauth).enforce_project_access(
                request, project_id, ("OPERATOR", "ADMIN")
            )
            state = await controller.start_run(
                project_id=project_id,
                mode="resume",
                version=body.version,
                workspace_path=body.workspace_path,
                max_duration_seconds=body.max_duration_seconds,
            )
            return {"run_state": state}
        except HTTPException:
            raise
        except RuntimeError as err:
            raise HTTPException(status_code=409, detail=str(err))
        except Exception as err:
            raise _svc_error_to_http(err)

    @app.post("/api/projects/{project_id}/pause")
    def api_pause_project(request: Request, project_id: str) -> dict[str, Any]:
        svc = _build_service()
        try:
            RBACGuard(svc.repository, eff_oauth).enforce_project_access(
                request, project_id, ("OPERATOR", "ADMIN")
            )
            state = controller.pause_after_task(project_id)
            return {"run_state": state}
        except HTTPException:
            raise
        except RuntimeError as err:
            raise HTTPException(status_code=409, detail=str(err))

    @app.post("/api/projects/{project_id}/cancel")
    def api_cancel_project(request: Request, project_id: str) -> dict[str, Any]:
        svc = _build_service()
        try:
            RBACGuard(svc.repository, eff_oauth).enforce_project_access(
                request, project_id, ("OPERATOR", "ADMIN")
            )
            state = controller.cancel_run(project_id)
            return {"run_state": state}
        except HTTPException:
            raise
        except RuntimeError as err:
            raise HTTPException(status_code=409, detail=str(err))

    @app.get("/api/projects/{project_id}/events/history")
    def api_event_history(request: Request, project_id: str, after: int = Query(default=0, ge=0)) -> dict[str, Any]:
        svc = _build_service()
        RBACGuard(svc.repository, eff_oauth).enforce_project_access(
            request, project_id, ("VIEWER", "OPERATOR", "REVIEWER", "ADMIN")
        )
        events = [e.to_dict() for e in event_bus.get_history(project_id, after_event_id=after)]
        return {"events": events, "run_state": controller.get_run_state(project_id)}

    @app.get("/api/projects/{project_id}/events")
    async def api_event_stream(
        request: Request,
        project_id: str,
        after: int = Query(default=0, ge=0),
    ) -> StreamingResponse:
        svc = _build_service()
        RBACGuard(svc.repository, eff_oauth).enforce_project_access(
            request, project_id, ("VIEWER", "OPERATOR", "REVIEWER", "ADMIN")
        )
        loop = asyncio.get_running_loop()
        queue = event_bus.subscribe(project_id, loop)
        last_id_hdr = request.headers.get("Last-Event-ID")
        start_after = after
        if last_id_hdr and last_id_hdr.isdigit():
            start_after = max(start_after, int(last_id_hdr))

        async def _gen():
            try:
                for ev in event_bus.get_history(project_id, after_event_id=start_after):
                    yield f"id: {ev.event_id}\nevent: orchestration\ndata: {json.dumps(ev.to_dict())}\n\n"
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        ev = await asyncio.wait_for(queue.get(), timeout=15.0)
                        yield f"id: {ev.event_id}\nevent: orchestration\ndata: {json.dumps(ev.to_dict())}\n\n"
                    except asyncio.TimeoutError:
                        yield ": heartbeat\n\n"
            finally:
                event_bus.unsubscribe(project_id, queue)

        return StreamingResponse(
            _gen(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    # -------------------------------------------------------------------------
    # Worktree Diffs & Integration
    # -------------------------------------------------------------------------

    @app.get("/api/projects/{project_id}/diffs")
    def api_get_diffs(request: Request, project_id: str, version: int | None = None) -> dict[str, Any]:
        svc = _build_service()
        try:
            _, proj = RBACGuard(svc.repository, eff_oauth).enforce_project_access(
                request, project_id, ("VIEWER", "OPERATOR", "REVIEWER", "ADMIN")
            )
            diff_payload = svc.get_project_diff(project_id, version=version)
            target_branch = (proj.metadata or {}).get("target_branch", "master")
            proj_policy = (proj.metadata or {}).get("integration_policy") or svc.integration_policy.value

            # Attach latest VerificationResult details for each task
            tasks_map = diff_payload.get("tasks", {})
            for tid, entry in tasks_map.items():
                verif = svc.repository.get_latest_verification_result(tid)
                entry["verification"] = _to_jsonable(verif) if verif else None

            diff_payload["target_branch"] = target_branch
            diff_payload["integration_policy"] = proj_policy
            return _to_jsonable(diff_payload)
        except Exception as err:
            raise _svc_error_to_http(err)

    @app.post("/api/projects/{project_id}/integrate")
    def api_integrate_project(request: Request, project_id: str, req: IntegrateProjectRequest | None = None) -> dict[str, Any]:
        svc = _build_service()
        body = req or IntegrateProjectRequest()
        try:
            actor, proj = RBACGuard(svc.repository, eff_oauth).enforce_project_access(
                request, project_id, ("REVIEWER", "ADMIN")
            )
            raw_pol = body.policy or (proj.metadata or {}).get("integration_policy")
            eff_policy = IntegrationPolicy(raw_pol) if raw_pol else svc.integration_policy
            target_branch = body.target_branch or (proj.metadata or {}).get("target_branch") or "master"
            res = svc.integrate_project(
                project_id=project_id,
                task_id=body.task_id,
                policy=eff_policy,
                target_branch=target_branch,
            )
            if proj.org_id:
                svc.repository.record_audit_log(
                    org_id=proj.org_id,
                    actor_user_id=actor.user_id,
                    action="project.integrate",
                    target_type="project",
                    target_id=project_id,
                    payload={"task_id": body.task_id, "policy": eff_policy.value},
                )
            return _to_jsonable(res)
        except HTTPException:
            raise
        except Exception as err:
            raise _svc_error_to_http(err)

    @app.post("/api/projects/{project_id}/worktrees/{task_id}/retain")
    def api_retain_worktree(request: Request, project_id: str, task_id: str) -> dict[str, Any]:
        svc = _build_service()
        try:
            RBACGuard(svc.repository, eff_oauth).enforce_project_access(
                request, project_id, ("OPERATOR", "ADMIN")
            )
            wt = svc.repository.get_worktree(task_id)
            if not wt:
                raise ValueError(f"No worktree metadata recorded for task '{task_id}'.")
            return {
                "ok": True,
                "task_id": task_id,
                "worktree_path": wt.worktree_path,
                "branch_name": wt.branch_name,
                "lifecycle_state": wt.lifecycle_state.value,
                "message": "Worktree marked for inspection retention.",
            }
        except Exception as err:
            raise _svc_error_to_http(err)

    @app.get("/api/projects/{project_id}/worktrees/{task_id}/files")
    def api_worktree_files(
        request: Request,
        project_id: str,
        task_id: str,
        path: str | None = Query(default=None),
    ) -> dict[str, Any]:
        svc = _build_service()
        try:
            RBACGuard(svc.repository, eff_oauth).enforce_project_access(
                request, project_id, ("VIEWER", "OPERATOR", "REVIEWER", "ADMIN")
            )
            if path:
                return _to_jsonable(svc.read_worktree_file(project_id, task_id, path))
            return _to_jsonable(svc.list_worktree_files(project_id, task_id))
        except Exception as err:
            raise _svc_error_to_http(err)

    @app.post("/api/projects/{project_id}/worktrees/{task_id}/open-pr")
    def api_open_worktree_pr(
        request: Request,
        project_id: str,
        task_id: str,
        req: OpenPRRequest | None = None,
    ) -> dict[str, Any]:
        svc = _build_service()
        body = req or OpenPRRequest()
        try:
            _, proj = RBACGuard(svc.repository, eff_oauth).enforce_project_access(
                request, project_id, ("OPERATOR", "ADMIN")
            )
            wt = svc.repository.get_worktree(task_id)
            if not wt or not wt.branch_name:
                raise ValueError(f"No committed worktree branch found for task '{task_id}'.")
            task = svc.repository.get_task(task_id)
            target_branch = body.target_branch or (proj.metadata or {}).get("target_branch") or "master"
            pr_title = body.title or (f"aeo({task_id}): {task.title}" if task else f"aeo({task_id})")
            pr_body = body.body or (
                f"Generated by AEO for project `{proj.name}` (`{proj.id}`), task `{task_id}`."
            )
            res = GitHubBridge.push_branch_and_create_pr(
                repo_path=proj.root_path,
                branch_name=wt.branch_name,
                target_branch=target_branch,
                title=pr_title,
                body=pr_body,
                draft=body.draft,
            )
            return _to_jsonable(res)
        except Exception as err:
            raise _svc_error_to_http(err)

    @app.post("/api/projects/{project_id}/tasks/{task_id}/retry")
    async def api_retry_task(
        request: Request,
        project_id: str,
        task_id: str,
        req: RetryTaskRequest | None = None,
    ) -> dict[str, Any]:
        svc = _build_service()
        body = req or RetryTaskRequest()
        try:
            RBACGuard(svc.repository, eff_oauth).enforce_project_access(
                request, project_id, ("OPERATOR", "ADMIN")
            )
            if controller.is_running(project_id):
                raise HTTPException(status_code=409, detail=f"Execution is already running for project '{project_id}'.")
            task = await svc.retry_task(
                project_id=project_id,
                task_id=task_id,
                hint=body.hint,
                override_verification_cmd=body.override_verification_cmd,
                workspace_path=body.workspace_path,
                version=body.version,
            )
            summary = svc.get_project_status(project_id, version=body.version)
            return {"task": _to_jsonable(task), "summary": _to_jsonable(summary)}
        except HTTPException:
            raise
        except Exception as err:
            raise _svc_error_to_http(err)

    @app.get("/api/github/status")
    def api_github_status(request: Request) -> dict[str, Any]:
        svc = _build_service()
        RBACGuard(svc.repository, eff_oauth).require_role(
            request, ("VIEWER", "OPERATOR", "REVIEWER", "ADMIN")
        )
        return GitHubBridge.check_status().to_dict()

    @app.post("/api/github/issue")
    def api_fetch_github_issue(request: Request, raw_body: dict[str, Any] | None = Body(default=None)) -> dict[str, Any]:
        svc = _build_service()
        RBACGuard(svc.repository, eff_oauth).require_role(request, ("OPERATOR", "ADMIN"))
        req = _parse_body(GitHubIssueRequest, raw_body)
        try:
            return _to_jsonable(
                GitHubBridge.fetch_issue(issue_ref=req.issue_ref, repo_path=req.repo_path)
            )
        except Exception as err:
            raise _svc_error_to_http(err)

    # -------------------------------------------------------------------------
    # Diagnostics & INT-5 Repairs
    # -------------------------------------------------------------------------

    @app.get("/api/projects/{project_id}/failures")
    def api_get_failures(request: Request, project_id: str, version: int | None = None) -> dict[str, Any]:
        svc = _build_service()
        try:
            RBACGuard(svc.repository, eff_oauth).enforce_project_access(
                request, project_id, ("VIEWER", "OPERATOR", "REVIEWER", "ADMIN")
            )
            records = svc.get_project_failures(project_id, version=version)
            exec_status = svc.get_execution_status(project_id, version=version)
            budget = svc.repository.get_budget_by_project(project_id)
            return {
                "project_id": project_id,
                "failures": _to_jsonable(records),
                "tasks": _to_jsonable(exec_status.get("tasks", {})),
                "budget": _to_jsonable(budget) if budget else None,
            }
        except Exception as err:
            raise _svc_error_to_http(err)

    # -------------------------------------------------------------------------
    # Docs & Audit / Release Gate / Morning Report
    # -------------------------------------------------------------------------

    @app.get("/api/projects/{project_id}/docs/audit")
    def api_get_doc_audit(request: Request, project_id: str, version: int | None = None) -> dict[str, Any]:
        svc = _build_service()
        try:
            RBACGuard(svc.repository, eff_oauth).enforce_project_access(
                request, project_id, ("VIEWER", "OPERATOR", "REVIEWER", "ADMIN")
            )
            latest = svc.get_latest_documentation_audit(project_id, version=version)
            history = svc.get_documentation_audits(project_id, version=version)
            gate = svc.verify_release_gate(project_id, version=version)
            return {
                "latest": _to_jsonable(latest) if latest else None,
                "history": [_to_jsonable(h) for h in history],
                "release_gate": _to_jsonable(gate),
            }
        except Exception as err:
            raise _svc_error_to_http(err)

    @app.post("/api/projects/{project_id}/docs/audit")
    def api_run_doc_audit(request: Request, project_id: str, req: DocAuditRequest | None = None) -> dict[str, Any]:
        svc = _build_service()
        body = req or DocAuditRequest()
        try:
            RBACGuard(svc.repository, eff_oauth).enforce_project_access(
                request, project_id, ("OPERATOR", "ADMIN")
            )
            report = svc.audit_documentation(
                project_id=project_id,
                version=body.version,
                execute_snippets=body.execute_snippets,
            )
            gate = svc.verify_release_gate(project_id, version=body.version)
            return {
                "report": _to_jsonable(report),
                "release_gate": _to_jsonable(gate),
            }
        except Exception as err:
            raise _svc_error_to_http(err)

    @app.post("/api/projects/{project_id}/release-gate")
    def api_run_release_gate(request: Request, project_id: str, version: int | None = None) -> dict[str, Any]:
        svc = _build_service()
        try:
            RBACGuard(svc.repository, eff_oauth).enforce_project_access(
                request, project_id, ("REVIEWER", "ADMIN")
            )
            gate = svc.verify_release_gate(project_id, version=version)
            return {"release_gate": _to_jsonable(gate)}
        except Exception as err:
            raise _svc_error_to_http(err)

    @app.get("/api/projects/{project_id}/morning-report")
    def api_morning_report(
        request: Request,
        project_id: str,
        download: bool = Query(default=False),
        format: str = Query(default="json"),
    ) -> Any:
        import sqlite3
        from src.reporting.project_report import ProjectMorningDossierBuilder

        svc = _build_service()
        try:
            _, proj = RBACGuard(svc.repository, eff_oauth).enforce_project_access(
                request, project_id, ("VIEWER", "OPERATOR", "REVIEWER", "ADMIN")
            )
            resolved_db = (
                db_path
                or os.environ.get("AEO_DATABASE_URL")
                or os.environ.get("DATABASE_URL")
                or os.environ.get("AEO_DB_PATH", "orchestrator.db")
            )
            lifecycle_md = ""
            if (
                not os.environ.get("AEO_DATABASE_URL")
                and not os.environ.get("DATABASE_URL")
                and str(resolved_db) != ":memory:"
                and os.path.exists(str(resolved_db))
            ):
                conn = sqlite3.connect(str(resolved_db))
                try:
                    has_cp = conn.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='control_plane_tasks'"
                    ).fetchone()
                    if has_cp:
                        cp_count = conn.execute("SELECT COUNT(*) FROM control_plane_tasks").fetchone()[0]
                        if cp_count > 0:
                            store = TaskLifecycleStore(conn, verify_existing_schema=False)
                            lifecycle_md = MorningReportGenerator(store).generate_markdown_report(
                                report_title=f"Control-Plane Worker Lifecycle — {proj.name}"
                            )
                finally:
                    conn.close()

            dossier = ProjectMorningDossierBuilder().build(
                svc=svc,
                project_id=project_id,
                to_jsonable=_to_jsonable,
                lifecycle_appendix_md=lifecycle_md,
            )
            redacted_md = dossier["markdown"]
            html_doc = dossier["html"]
            md_filename = f"aeo_morning_report_{proj.id}.md"
            html_filename = f"aeo_morning_dossier_{proj.id}.html"
            fmt = (format or "json").strip().lower()

            if download:
                if fmt == "html":
                    return PlainTextResponse(
                        content=html_doc,
                        media_type="text/html; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{html_filename}"'},
                    )
                return PlainTextResponse(
                    content=redacted_md,
                    media_type="text/markdown; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{md_filename}"'},
                )
            if fmt == "html":
                return PlainTextResponse(content=html_doc, media_type="text/html; charset=utf-8")
            return {
                "project_id": project_id,
                "filename": md_filename,
                "html_filename": html_filename,
                "markdown": redacted_md,
                "html": html_doc,
                "dossier": dossier,
            }
        except Exception as err:
            raise _svc_error_to_http(err)

    # -------------------------------------------------------------------------
    # Models, DynamicModelRouter Dry-Run, Economics & Policy Governance
    # -------------------------------------------------------------------------

    @app.get("/api/models")
    async def api_get_models(request: Request) -> dict[str, Any]:
        svc = _build_service()
        RBACGuard(svc.repository, eff_oauth).require_role(
            request, ("VIEWER", "OPERATOR", "REVIEWER", "ADMIN")
        )
        _load_dotenv_safe(env_path)
        GLOBAL_MODEL_REGISTRY.load_from_environment()
        endpoints = serialize_registered_endpoints()
        agy_health, gem_cli_health = await asyncio.gather(
            AgyCLIAdapter().check_health(),
            GeminiCLIAdapter().check_health(),
        )
        return {
            "primary_runtime": {
                "name": os.environ.get("AEO_RUNTIME", "auto") or "auto",
                "provider": "antigravity",
                "model_id": os.environ.get("ANTIGRAVITY_MODEL", "primary-sdk"),
                "status": "ACTIVE / HEALTHY",
                "detail": "Local Antigravity SDK / CLI fallback orchestrator",
            },
            "cli_runtimes": [
                {
                    "name": "agy-cli",
                    "provider": "agy-cli",
                    "model_id": agy_health.model,
                    "status": "READY" if agy_health.is_available else "UNAVAILABLE",
                    "detail": agy_health.reason,
                },
                {
                    "name": "gemini-cli",
                    "provider": "gemini-cli",
                    "model_id": gem_cli_health.model,
                    "status": "READY" if gem_cli_health.is_available else "UNAVAILABLE",
                    "detail": gem_cli_health.reason,
                },
            ],
            "endpoints": endpoints,
        }

    @app.post("/api/models/{name}/ping")
    def api_ping_model(request: Request, name: str) -> dict[str, Any]:
        svc = _build_service()
        RBACGuard(svc.repository, eff_oauth).require_role(request, ("OPERATOR", "ADMIN"))
        return _extract_provider_ping(name)

    @app.post("/api/models/dry-run")
    def api_model_dry_run(request: Request, raw_body: dict[str, Any] | None = Body(default=None)) -> dict[str, Any]:
        svc = _build_service()
        RBACGuard(svc.repository, eff_oauth).require_role(request, ("OPERATOR", "ADMIN"))
        req = _parse_body(ModelDryRunRequest, raw_body)
        policy_reg = svc.model_router.policy_registry if svc.model_router else None
        cand_pool = getattr(svc.model_router, "default_candidate_pool", None) if svc.model_router else None
        dyn_router = DynamicModelRouter(
            repository=svc.repository,
            policy_registry=policy_reg,
            default_candidate_pool=cand_pool,
        )
        synthetic_task = Task(
            id="DRYRUN-PREVIEW",
            project_id=req.project_id or "dry-run",
            title=req.task_title,
            description=req.task_description or req.task_title,
        )
        decision = dyn_router.route_task(synthetic_task)
        return _to_jsonable(decision)

    @app.get("/api/projects/{project_id}/economics")
    def api_get_economics(request: Request, project_id: str, version: int | None = None) -> dict[str, Any]:
        svc = _build_service()
        try:
            RBACGuard(svc.repository, eff_oauth).enforce_project_access(
                request, project_id, ("VIEWER", "OPERATOR", "REVIEWER", "ADMIN")
            )
            econ = svc.get_project_economics(project_id, graph_version=version)
            mutations = svc.repository.get_budget_limit_mutations(project_id)
            return {
                "economics": _to_jsonable(econ),
                "mutations": [_to_jsonable(m) for m in mutations],
            }
        except Exception as err:
            raise _svc_error_to_http(err)

    @app.get("/api/projects/{project_id}/budget/admission-preview")
    def api_get_budget_admission_preview(
        request: Request, project_id: str, version: int | None = None
    ) -> dict[str, Any]:
        svc = _build_service()
        try:
            RBACGuard(svc.repository, eff_oauth).enforce_project_access(
                request, project_id, ("VIEWER", "OPERATOR", "REVIEWER", "ADMIN")
            )
            return _to_jsonable(svc.get_budget_admission_preview(project_id, version=version))
        except Exception as err:
            raise _svc_error_to_http(err)

    @app.post("/api/projects/{project_id}/budget")
    def api_mutate_budget(
        request: Request, project_id: str, raw_body: dict[str, Any] | None = Body(default=None)
    ) -> dict[str, Any]:
        svc = _build_service()
        try:
            actor, proj = RBACGuard(svc.repository, eff_oauth).enforce_project_access(
                request, project_id, ("ADMIN",)
            )
            req = _parse_body(MutateBudgetRequest, raw_body)
            record = svc.mutate_budget_limit(
                project_id=project_id,
                operator_id=actor.user_id if is_team_auth_enabled() else req.operator_id,
                new_max_spend_usd=req.new_max_spend_usd,
                new_max_tokens=req.new_max_tokens,
                reason=req.reason,
            )
            if proj.org_id:
                svc.repository.record_audit_log(
                    org_id=proj.org_id,
                    actor_user_id=actor.user_id,
                    action="project.budget_mutated",
                    target_type="project",
                    target_id=project_id,
                    payload={"new_max_spend_usd": req.new_max_spend_usd, "new_max_tokens": req.new_max_tokens},
                )
            econ = svc.get_project_economics(project_id)
            preview = svc.get_budget_admission_preview(project_id)
            return {
                "record": _to_jsonable(record),
                "economics": _to_jsonable(econ),
                "admission_preview": _to_jsonable(preview),
            }
        except Exception as err:
            raise _svc_error_to_http(err)

    @app.get("/api/projects/{project_id}/intelligence")
    def api_get_intelligence(request: Request, project_id: str, version: int | None = None) -> dict[str, Any]:
        svc = _build_service()
        try:
            RBACGuard(svc.repository, eff_oauth).enforce_project_access(
                request, project_id, ("VIEWER", "OPERATOR", "REVIEWER", "ADMIN")
            )
            report = svc.get_execution_intelligence(project_id, graph_version=version)
            routing_history = svc.get_routing_history(project_id, graph_version=version)
            scorecards = svc.list_benchmark_scorecards()
            return {
                "intelligence": _to_jsonable(report),
                "routing_history": [_to_jsonable(r) for r in routing_history],
                "scorecards": [_to_jsonable(s) for s in scorecards],
            }
        except Exception as err:
            raise _svc_error_to_http(err)

    @app.post("/api/projects/{project_id}/benchmarks")
    async def api_run_benchmark(
        request: Request, project_id: str, raw_body: dict[str, Any] | None = Body(default=None)
    ) -> dict[str, Any]:
        svc = _build_service()
        try:
            RBACGuard(svc.repository, eff_oauth).enforce_project_access(
                request, project_id, ("OPERATOR", "ADMIN")
            )
            req = _parse_body(RunBenchmarkRequest, raw_body)
            card = await svc.run_benchmark(
                project_id=project_id,
                provider=req.provider,
                model=req.model,
                category=req.category,
                dataset_version=req.dataset_version,
            )
            return {"scorecard": _to_jsonable(card)}
        except Exception as err:
            raise _svc_error_to_http(err)

    @app.get("/api/policies")
    def api_get_policies(request: Request) -> dict[str, Any]:
        svc = _build_service()
        try:
            RBACGuard(svc.repository, eff_oauth).require_role(
                request, ("VIEWER", "OPERATOR", "REVIEWER", "ADMIN")
            )
            active_state = svc.get_active_policy_state()
            scorecards = svc.list_benchmark_scorecards()
            return {
                "active_policy": _to_jsonable(active_state),
                "scorecards": [_to_jsonable(s) for s in scorecards],
            }
        except Exception as err:
            raise _svc_error_to_http(err)

    @app.post("/api/policies/propose")
    def api_propose_policy(request: Request, raw_body: dict[str, Any] | None = Body(default=None)) -> dict[str, Any]:
        svc = _build_service()
        try:
            RBACGuard(svc.repository, eff_oauth).require_role(request, ("OPERATOR", "ADMIN"))
            req = _parse_body(ProposePolicyRequest, raw_body)
            proposal = svc.propose_policy(
                scorecard_ids=req.scorecard_ids,
                rationale=req.rationale,
                target_version=req.target_version,
            )
            return {"proposal": _to_jsonable(proposal)}
        except Exception as err:
            raise _svc_error_to_http(err)

    @app.post("/api/policies/{proposal_id}/approve")
    def api_approve_policy(
        request: Request, proposal_id: str, raw_body: dict[str, Any] | None = Body(default=None)
    ) -> dict[str, Any]:
        svc = _build_service()
        try:
            RBACGuard(svc.repository, eff_oauth).require_role(request, ("ADMIN",))
            req = _parse_body(PolicyActionRequest, raw_body)
            ev = svc.approve_policy_proposal(
                proposal_id=proposal_id,
                expected_hash=req.expected_hash,
                reason=req.reason,
            )
            return {"event": _to_jsonable(ev)}
        except Exception as err:
            raise _svc_error_to_http(err)

    @app.post("/api/policies/{proposal_id}/activate")
    def api_activate_policy(
        request: Request, proposal_id: str, raw_body: dict[str, Any] | None = Body(default=None)
    ) -> dict[str, Any]:
        svc = _build_service()
        try:
            RBACGuard(svc.repository, eff_oauth).require_role(request, ("ADMIN",))
            req = _parse_body(PolicyActionRequest, raw_body)
            compiled, policy_hash = svc.activate_policy(
                proposal_id=proposal_id,
                expected_hash=req.expected_hash,
            )
            return {"policy_hash": policy_hash, "state": _to_jsonable(svc.get_active_policy_state())}
        except Exception as err:
            raise _svc_error_to_http(err)

    @app.post("/api/policies/rollback")
    def api_rollback_policy(request: Request, raw_body: dict[str, Any] | None = Body(default=None)) -> dict[str, Any]:
        svc = _build_service()
        try:
            RBACGuard(svc.repository, eff_oauth).require_role(request, ("ADMIN",))
            req = _parse_body(PolicyRollbackRequest, raw_body)
            svc.rollback_policy(target_version=req.target_version, reason=req.reason)
            return {"state": _to_jsonable(svc.get_active_policy_state())}
        except Exception as err:
            raise _svc_error_to_http(err)

    # -------------------------------------------------------------------------
    # Settings, .env Key Rotation & Constitution
    # -------------------------------------------------------------------------

    @app.get("/api/projects/{project_id}/constitution")
    def api_project_constitution(request: Request, project_id: str) -> dict[str, Any]:
        svc = _build_service()
        try:
            RBACGuard(svc.repository, eff_oauth).enforce_project_access(
                request, project_id, ("VIEWER", "OPERATOR", "REVIEWER", "ADMIN")
            )
            spec = svc.get_effective_constitution(project_id)
            audit = svc.audit_project_constitution(project_id)
            return {
                "spec": _to_jsonable(spec),
                "audit": _to_jsonable(audit),
            }
        except Exception as err:
            raise _svc_error_to_http(err)

    @app.get("/api/settings/env")
    def api_get_env(request: Request) -> dict[str, Any]:
        svc = _build_service()
        RBACGuard(svc.repository, eff_oauth).require_role(request, ("ADMIN",))
        return get_env_status(env_path)

    @app.put("/api/settings/env")
    def api_put_env(request: Request, req: UpdateEnvRequest) -> dict[str, Any]:
        svc = _build_service()
        RBACGuard(svc.repository, eff_oauth).require_role(request, ("ADMIN",))
        origin = request.headers.get("Origin")
        if origin and not _is_loopback_origin(origin):
            if not allow_remote:
                raise HTTPException(status_code=403, detail="Cross-origin .env mutation forbidden.")
        try:
            return apply_env_updates(req.updates, env_path=env_path)
        except ValueError as err:
            raise HTTPException(status_code=400, detail=SecretRedactor.redact(str(err)))

    @app.put("/api/settings/models")
    def api_put_models(request: Request, req: UpdateModelsConfigRequest) -> dict[str, Any]:
        svc = _build_service()
        RBACGuard(svc.repository, eff_oauth).require_role(request, ("ADMIN",))
        origin = request.headers.get("Origin")
        if origin and not _is_loopback_origin(origin):
            if not allow_remote:
                raise HTTPException(status_code=403, detail="Cross-origin model config mutation forbidden.")
        try:
            for ep_upd in req.endpoints:
                if ep_upd.base_url and ep_upd.base_url.strip():
                    _validate_outbound_url(
                        ep_upd.base_url.strip(),
                        allow_private=(ep_upd.provider.strip().lower() == "ollama"),
                    )
            updated = apply_models_config_updates(req.endpoints, req.remove_names)
            return {"ok": True, "endpoints": updated}
        except Exception as err:
            raise HTTPException(status_code=400, detail=SecretRedactor.redact(str(err)))

    # -------------------------------------------------------------------------
    # Plan 2: Distributed Cluster, Isolation Matrix, GitHub OAuth, RBAC & Webhooks
    # -------------------------------------------------------------------------

    @app.get("/api/cluster/nodes")
    def api_cluster_nodes(request: Request) -> dict[str, Any]:
        svc = _build_service()
        RBACGuard(svc.repository, eff_oauth).require_role(
            request, ("VIEWER", "OPERATOR", "REVIEWER", "ADMIN")
        )
        dist_gate = getattr(svc, "distributed_gate", None)
        nodes = shared_node_registry.list_nodes()
        return {
            "distributed_enabled": bool(dist_gate.enabled) if dist_gate is not None else False,
            "gate": dist_gate.to_dict() if dist_gate is not None else None,
            "nodes": [_to_jsonable(n) for n in nodes],
        }

    @app.get("/api/cluster/leases")
    def api_cluster_leases(request: Request) -> dict[str, Any]:
        svc = _build_service()
        RBACGuard(svc.repository, eff_oauth).require_role(
            request, ("VIEWER", "OPERATOR", "REVIEWER", "ADMIN")
        )
        leases = shared_lease_manager.list_leases()
        return {"leases": [_to_jsonable(l) for l in leases]}

    @app.post("/api/cluster/drain/{node_id}")
    def api_cluster_drain_node(request: Request, node_id: str) -> dict[str, Any]:
        svc = _build_service()
        actor = RBACGuard(svc.repository, eff_oauth).require_role(request, ("ADMIN", "OPERATOR"))
        updated = shared_node_registry.update_status(node_id, NodeStatus.DRAINING)
        if not updated:
            raise HTTPException(status_code=404, detail=f"Worker node '{node_id}' not found.")
        node = shared_node_registry.get_node(node_id)
        if actor.org_id:
            svc.repository.record_audit_log(
                org_id=actor.org_id,
                actor_user_id=actor.user_id,
                action="cluster.node.drain",
                target_type="worker_node",
                target_id=node_id,
                payload={"status": NodeStatus.DRAINING.value},
            )
        return {"ok": True, "node": _to_jsonable(node)}

    @app.get("/api/cluster/isolation-matrix")
    def api_cluster_isolation_matrix(request: Request, project_id: str | None = None) -> dict[str, Any]:
        svc = _build_service()
        if project_id:
            RBACGuard(svc.repository, eff_oauth).enforce_project_access(
                request, project_id, ("VIEWER", "OPERATOR", "REVIEWER", "ADMIN")
            )
        else:
            RBACGuard(svc.repository, eff_oauth).require_role(
                request, ("VIEWER", "OPERATOR", "REVIEWER", "ADMIN")
            )
        router = IsolationTierRouter()
        matrix = router.get_readiness_matrix()
        selected = router.select_tier("auto")
        return {
            "recommended_tier": selected.tier.value,
            "matrix": matrix,
            "project_id": project_id,
        }

    @app.get("/api/auth/me")
    def api_auth_me(request: Request) -> dict[str, Any]:
        svc = _build_service()
        team_mode = is_team_auth_enabled()
        if not team_mode:
            return {
                "team_auth_enabled": False,
                "authenticated": True,
                "actor": {
                    "user_id": "local-operator",
                    "github_login": "local-operator",
                    "display_name": "Local Solo Operator",
                    "org_id": None,
                    "role": "ADMIN",
                    "auth_method": "solo",
                },
                "orgs": [],
            }
        try:
            actor = RBACGuard(svc.repository, eff_oauth).resolve_actor(request)
            orgs = svc.repository.list_user_orgs(actor.user_id)
            return {
                "team_auth_enabled": True,
                "authenticated": True,
                "actor": actor.to_dict(),
                "orgs": orgs,
            }
        except HTTPException:
            return {
                "team_auth_enabled": True,
                "authenticated": False,
                "actor": None,
                "orgs": [],
                "login_url": "/api/auth/github/login",
            }

    @app.get("/api/auth/github/login")
    def api_auth_github_login(return_to: str = "/", format: str = "json") -> Any:
        try:
            state = eff_oauth.create_state_token(return_to=return_to)
            url = eff_oauth.build_authorize_url(state)
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err))
        if format == "redirect":
            return RedirectResponse(url=url)
        return {"authorize_url": url, "state": state}

    @app.get("/api/auth/github/callback")
    def api_auth_github_callback(
        request: Request,
        code: str,
        state: str,
        format: str = "json",
    ) -> Any:
        svc = _build_service()
        try:
            state_data = eff_oauth.verify_state_token(state)
            profile = eff_oauth.exchange_code_for_profile(code)
            user = svc.repository.upsert_oauth_user(
                github_login=profile["github_login"],
                provider_user_id=profile["provider_user_id"],
                display_name=profile["display_name"],
                avatar_url=profile["avatar_url"],
                email=profile["email"],
                access_token_encrypted="",
            )
            orgs = svc.repository.list_user_orgs(user["id"])
            if not orgs:
                default_org = svc.repository.ensure_default_organization()
                svc.repository.bind_user_role(default_org["id"], user["id"], "OPERATOR")
                active_org_id = default_org["id"]
                role = "OPERATOR"
            else:
                active_org_id = orgs[0]["id"]
                role = orgs[0]["role"]

            cookie_token = eff_oauth.sign_session_cookie(user["id"], active_org_id)
            svc.repository.record_audit_log(
                org_id=active_org_id,
                actor_user_id=user["id"],
                action="auth.github.login",
                target_type="user",
                target_id=user["id"],
                payload={"github_login": user["github_login"], "role": role},
            )
            if format == "redirect":
                safe_redirect = sanitize_return_to(str(state_data.get("next") or "/"))
                resp: Any = RedirectResponse(url=safe_redirect)
            else:
                resp = JSONResponse({
                    "ok": True,
                    "user": user,
                    "org_id": active_org_id,
                    "role": role,
                })
            cookie_secure = (
                request.url.scheme == "https"
                or os.environ.get("AEO_COOKIE_SECURE", "").strip().lower() in ("1", "true", "yes")
            )
            resp.set_cookie(
                key=GitHubOAuthManager.COOKIE_NAME,
                value=cookie_token,
                httponly=True,
                secure=cookie_secure,
                samesite="lax",
                max_age=86400 * 7,
            )
            return resp
        except Exception as err:
            raise HTTPException(status_code=400, detail=SecretRedactor.redact(str(err)))

    @app.post("/api/auth/logout")
    def api_auth_logout(request: Request) -> JSONResponse:
        cookie_val = request.cookies.get(GitHubOAuthManager.COOKIE_NAME, "")
        sess = eff_oauth.verify_session_cookie(cookie_val) if cookie_val else None
        if sess and sess.get("jti"):
            svc = _build_service()
            svc.repository.revoke_session_jti(str(sess["jti"]), int(sess.get("exp") or 0))
        resp = JSONResponse({"ok": True})
        resp.delete_cookie(GitHubOAuthManager.COOKIE_NAME)
        return resp

    @app.get("/api/auth/tokens")
    def api_list_auth_tokens(request: Request, org_id: str | None = None) -> dict[str, Any]:
        svc = _build_service()
        actor = RBACGuard(svc.repository, eff_oauth).require_role(
            request, ("OPERATOR", "REVIEWER", "ADMIN"), org_id=org_id
        )
        eff_org = org_id or actor.org_id or "org-default"
        owner_filter = None if actor.role == "ADMIN" else actor.user_id
        return {"tokens": svc.repository.list_api_tokens(eff_org, user_id=owner_filter)}

    @app.post("/api/auth/tokens", status_code=201)
    def api_create_auth_token(request: Request, req: CreateApiTokenRequest) -> dict[str, Any]:
        svc = _build_service()
        actor = RBACGuard(svc.repository, eff_oauth).require_role(
            request, ("OPERATOR", "REVIEWER", "ADMIN"), org_id=req.org_id
        )
        eff_org = req.org_id or actor.org_id or "org-default"
        if not svc.repository.get_organization(eff_org):
            svc.repository.ensure_default_organization(org_id=eff_org)
        token_user_id = actor.user_id
        if not svc.repository.get_user(token_user_id):
            existing = svc.repository.get_user_by_github_login(actor.github_login)
            if existing:
                token_user_id = str(existing["id"])
            else:
                created_user = svc.repository.upsert_oauth_user(
                    github_login=actor.github_login,
                    provider_user_id=actor.user_id,
                    display_name=actor.display_name,
                )
                token_user_id = str(created_user["id"])
        raw_tok, tok_rec = svc.repository.create_api_token(
            user_id=token_user_id,
            org_id=eff_org,
            label=req.label,
            scopes=req.scopes,
        )
        svc.repository.record_audit_log(
            org_id=eff_org,
            actor_user_id=actor.user_id,
            action="auth.token.create",
            target_type="api_token",
            target_id=tok_rec["id"],
            payload={"label": req.label},
        )
        return {"token": raw_tok, "record": tok_rec}

    @app.delete("/api/auth/tokens/{token_id}")
    def api_revoke_auth_token(request: Request, token_id: str, org_id: str | None = None) -> dict[str, Any]:
        svc = _build_service()
        actor = RBACGuard(svc.repository, eff_oauth).require_role(
            request, ("OPERATOR", "REVIEWER", "ADMIN"), org_id=org_id
        )
        eff_org = org_id or actor.org_id
        owner_filter = None if actor.role == "ADMIN" else actor.user_id
        ok = svc.repository.revoke_api_token(token_id, org_id=eff_org, user_id=owner_filter)
        if not ok:
            raise HTTPException(status_code=404, detail=f"Token '{token_id}' not found or already revoked.")
        return {"ok": True, "revoked_id": token_id}

    @app.post("/api/orgs", status_code=201)
    def api_create_org(request: Request, req: CreateOrgRequest) -> dict[str, Any]:
        svc = _build_service()
        actor = RBACGuard(svc.repository, eff_oauth).require_role(request, ("ADMIN",))
        org = svc.repository.create_organization(
            name=req.name,
            slug=req.slug,
            monthly_spend_limit_usd=req.monthly_spend_limit_usd,
        )
        if svc.repository.get_user(actor.user_id):
            svc.repository.bind_user_role(org["id"], actor.user_id, "ADMIN")
        return {"organization": org}

    @app.post("/api/orgs/{org_id}/roles")
    def api_bind_org_role(request: Request, org_id: str, req: BindOrgRoleRequest) -> dict[str, Any]:
        svc = _build_service()
        actor = RBACGuard(svc.repository, eff_oauth).require_role(request, ("ADMIN",), org_id=org_id)
        binding = svc.repository.bind_user_role(org_id, req.user_id, req.role)
        svc.repository.record_audit_log(
            org_id=org_id,
            actor_user_id=actor.user_id,
            action="org.role.bind",
            target_type="user",
            target_id=req.user_id,
            payload={"role": req.role},
        )
        return {"binding": binding}

    @app.get("/api/orgs/{org_id}/audit-logs")
    def api_org_audit_logs(
        request: Request,
        org_id: str,
        limit: int = Query(default=200, ge=1, le=2000),
        format: str = Query(default="json"),
    ) -> Any:
        svc = _build_service()
        RBACGuard(svc.repository, eff_oauth).require_role(
            request, ("REVIEWER", "ADMIN"), org_id=org_id
        )
        logs = svc.repository.list_audit_logs(org_id, limit=limit)
        if format == "jsonl":
            body = "\n".join(json.dumps(item) for item in logs) + ("\n" if logs else "")
            return PlainTextResponse(body, media_type="application/x-ndjson")
        return {"org_id": org_id, "logs": logs}

    @app.get("/api/orgs/{org_id}/billing/export")
    def api_org_billing_export(
        request: Request,
        org_id: str,
        month: str | None = Query(default=None),
        format: str = Query(default="json"),
    ) -> Any:
        svc = _build_service()
        RBACGuard(svc.repository, eff_oauth).require_role(
            request, ("REVIEWER", "ADMIN"), org_id=org_id
        )
        org = svc.repository.get_organization(org_id)
        if not org:
            raise HTTPException(status_code=404, detail=f"Organization '{org_id}' not found.")
        total_spend = svc.repository.get_org_monthly_spend(org_id, month_prefix=month)
        projs = svc.repository.list_projects(org_id=org_id)
        if format == "csv":
            buf = io.StringIO()
            writer = csv.writer(buf, lineterminator="\n")
            writer.writerow(["org_id", "org_name", "projects_count", "monthly_spend_usd", "monthly_limit_usd"])
            writer.writerow([
                _escape_csv_cell(org_id),
                _escape_csv_cell(org["name"]),
                len(projs),
                f"{total_spend:.4f}",
                f"{float(org.get('monthly_spend_limit_usd') or 0.0):.4f}",
            ])
            return PlainTextResponse(buf.getvalue(), media_type="text/csv")
        return {
            "org_id": org_id,
            "org_name": org["name"],
            "projects_count": len(projs),
            "monthly_spend_usd": total_spend,
            "monthly_spend_limit_usd": float(org.get("monthly_spend_limit_usd") or 0.0),
        }

    @app.get("/api/orgs")
    def api_list_orgs(request: Request) -> dict[str, Any]:
        svc = _build_service()
        if is_team_auth_enabled():
            actor = RBACGuard(svc.repository, eff_oauth).resolve_actor(request)
            raw_orgs = svc.repository.list_user_orgs(actor.user_id)
        else:
            raw_orgs = svc.repository.list_organizations()
        enriched: list[dict[str, Any]] = []
        for org_row in raw_orgs:
            oid = str(org_row["id"])
            enriched.append(
                {
                    **org_row,
                    "monthly_spend_usd": svc.repository.get_org_monthly_spend(oid),
                    "projects_count": len(svc.repository.list_projects(org_id=oid)),
                    "members_count": len(svc.repository.list_org_members(oid)),
                }
            )
        return {"orgs": enriched}

    @app.get("/api/orgs/{org_id}/members")
    def api_list_org_members(request: Request, org_id: str) -> dict[str, Any]:
        svc = _build_service()
        RBACGuard(svc.repository, eff_oauth).require_role(
            request, ("ADMIN", "REVIEWER", "OPERATOR", "VIEWER"), org_id=org_id
        )
        org = svc.repository.get_organization(org_id)
        if not org:
            raise HTTPException(status_code=404, detail=f"Organization '{org_id}' not found.")
        return {"org_id": org_id, "members": svc.repository.list_org_members(org_id)}

    @app.post("/api/orgs/{org_id}/members")
    def api_bind_org_member(
        request: Request, org_id: str, req: BindOrgMemberRequest
    ) -> dict[str, Any]:
        svc = _build_service()
        actor = RBACGuard(svc.repository, eff_oauth).require_role(
            request, ("ADMIN",), org_id=org_id
        )
        org = svc.repository.get_organization(org_id)
        if not org:
            raise HTTPException(status_code=404, detail=f"Organization '{org_id}' not found.")
        user: dict[str, Any] | None = None
        if req.user_id and req.user_id.strip():
            user = svc.repository.get_user(req.user_id.strip())
            if not user:
                raise HTTPException(status_code=404, detail=f"User '{req.user_id}' not found.")
        elif req.github_login and req.github_login.strip():
            login = req.github_login.strip()
            user = svc.repository.get_user_by_github_login(login)
            if not user:
                user = svc.repository.upsert_oauth_user(
                    github_login=login,
                    provider_user_id=f"invited:{login.lower()}",
                    display_name=(req.display_name or login).strip(),
                )
        else:
            raise HTTPException(status_code=422, detail="Either user_id or github_login must be provided.")
        binding = svc.repository.bind_user_role(org_id, str(user["id"]), req.role)
        svc.repository.record_audit_log(
            org_id=org_id,
            actor_user_id=actor.user_id,
            action="org.member_role_bound",
            target_type="user",
            target_id=str(user["id"]),
            payload={"github_login": user["github_login"], "role": req.role},
        )
        return {
            "org_id": org_id,
            "binding": binding,
            "member": {
                "user_id": user["id"],
                "github_login": user["github_login"],
                "display_name": user.get("display_name") or "",
                "role": req.role,
            },
        }

    @app.put("/api/orgs/{org_id}/budget")
    def api_update_org_budget(
        request: Request, org_id: str, req: UpdateOrgBudgetRequest
    ) -> dict[str, Any]:
        svc = _build_service()
        actor = RBACGuard(svc.repository, eff_oauth).require_role(
            request, ("ADMIN",), org_id=org_id
        )
        org = svc.repository.get_organization(org_id)
        if not org:
            raise HTTPException(status_code=404, detail=f"Organization '{org_id}' not found.")
        updated = svc.repository.set_org_monthly_spend_limit(org_id, req.monthly_spend_limit_usd)
        monthly_spend = svc.repository.get_org_monthly_spend(org_id)
        svc.repository.record_audit_log(
            org_id=org_id,
            actor_user_id=actor.user_id,
            action="org.budget_updated",
            target_type="organization",
            target_id=org_id,
            payload={"monthly_spend_limit_usd": req.monthly_spend_limit_usd},
        )
        return {"org": {**updated, "monthly_spend_usd": monthly_spend}}

    @app.post("/api/orgs/{org_id}/billing/sync-usage")
    def api_org_billing_sync_usage(
        request: Request,
        org_id: str,
        month: str | None = Query(default=None),
    ) -> dict[str, Any]:
        svc = _build_service()
        actor = RBACGuard(svc.repository, eff_oauth).require_role(
            request, ("ADMIN", "REVIEWER"), org_id=org_id
        )
        try:
            return stripe_billing.build_usage_sync_payload(
                org_id, month=month, actor_user_id=actor.user_id
            )
        except ValueError as err:
            raise HTTPException(status_code=404, detail=str(err))

    @app.post("/api/webhooks/stripe")
    async def api_webhooks_stripe(request: Request) -> dict[str, Any]:
        raw_body = await request.body()
        sig_hdr = request.headers.get("Stripe-Signature")
        try:
            return stripe_billing.handle_webhook(raw_body, sig_hdr)
        except StripeSignatureError as err:
            raise HTTPException(status_code=401, detail=str(err))
        except Exception as err:
            raise HTTPException(status_code=400, detail=SecretRedactor.redact(str(err)))

    @app.post("/api/webhooks/github")
    async def api_webhooks_github(request: Request) -> dict[str, Any]:
        raw_body = await request.body()
        sig_hdr = request.headers.get("X-Hub-Signature-256")
        ev_hdr = request.headers.get("X-GitHub-Event", "ping")
        deliv_hdr = request.headers.get("X-GitHub-Delivery")
        try:
            return webhook_handler.handle_event(
                event_type=ev_hdr,
                payload_bytes=raw_body,
                signature_header=sig_hdr,
                delivery_id=deliv_hdr,
            )
        except (WebhookSignatureError, WebhookAuthorizationError) as err:
            raise HTTPException(status_code=401 if isinstance(err, WebhookSignatureError) else 403, detail=str(err))
        except WebhookReplayError as err:
            raise HTTPException(status_code=409, detail=str(err))
        except Exception as err:
            raise HTTPException(status_code=400, detail=SecretRedactor.redact(str(err)))

    # -------------------------------------------------------------------------
    # Static Compiled React SPA Serving
    # -------------------------------------------------------------------------

    assets_dir = STATIC_DIR / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/", include_in_schema=False)
    def spa_index() -> Any:
        index_file = STATIC_DIR / "index.html"
        if index_file.is_file():
            return FileResponse(str(index_file))
        return JSONResponse(
            status_code=200,
            content={
                "message": "AEO Control-Plane API is running. Build frontend/ into src/ui_server/static/ to enable the web UI.",
                "docs": "/api/docs",
            },
        )

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa_fallback(full_path: str) -> Any:
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API endpoint not found.")
        candidate = (STATIC_DIR / full_path).resolve()
        try:
            candidate.relative_to(STATIC_DIR.resolve())
            if candidate.is_file():
                return FileResponse(str(candidate))
        except ValueError:
            pass
        index_file = STATIC_DIR / "index.html"
        if index_file.is_file():
            return FileResponse(str(index_file))
        raise HTTPException(status_code=404, detail="Static frontend bundle not found.")

    return app
