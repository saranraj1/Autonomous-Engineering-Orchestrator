"""Lightweight zero-external-dependency MCP stdio JSON-RPC 2.0 server for AEO."""

from __future__ import annotations

import asyncio
import json
import sys
from typing import Any, Callable, TextIO

from src.cli.factory import build_orchestrator_service
from src.diagnostics.redaction import SecretRedactor
from src.intelligence.repo_memory import RepoMemoryStore


def _tool_definitions() -> list[dict[str, Any]]:
    return [
        {
            "name": "aeo_list_projects",
            "description": "List persisted AEO engineering projects and their lifecycle summaries.",
            "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        },
        {
            "name": "aeo_inspect_repo",
            "description": "Inspect ground-truth repository tree, tests, branch, and environment readiness for a project.",
            "inputSchema": {
                "type": "object",
                "properties": {"project_id": {"type": "string", "description": "Target AEO project ID."}},
                "required": ["project_id"],
            },
        },
        {
            "name": "aeo_propose_plan",
            "description": "Generate a DRAFT TaskGraph plan for a project (human gate still required before execution).",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "project_id": {"type": "string"},
                    "summary": {"type": "string", "default": ""},
                },
                "required": ["project_id"],
            },
        },
        {
            "name": "aeo_get_diff",
            "description": "Read isolated task worktree Git diffs and verification outcomes for a project.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "project_id": {"type": "string"},
                    "version": {"type": "integer"},
                },
                "required": ["project_id"],
            },
        },
        {
            "name": "aeo_retry_task",
            "description": "Retry a failed or paused task in place with an optional operator fix hint.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "project_id": {"type": "string"},
                    "task_id": {"type": "string"},
                    "hint": {"type": "string"},
                    "override_verification_cmd": {"type": "string"},
                },
                "required": ["project_id", "task_id"],
            },
        },
        {
            "name": "aeo_read_repo_memory",
            "description": "Read secret-redacted architectural conventions and INT-5 postmortems from `.aeo/memory.json`.",
            "inputSchema": {
                "type": "object",
                "properties": {"repo_path": {"type": "string"}},
                "required": ["repo_path"],
            },
        },
    ]


class AeoMcpServer:
    """Handles MCP JSON-RPC 2.0 requests cleanly using OrchestratorService."""

    def __init__(self, db_path: str | None = None, service_factory: Callable[[], Any] | None = None) -> None:
        self.db_path = db_path
        self._service_factory = service_factory or (lambda: build_orchestrator_service(db_path=self.db_path)[0])

    def _call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if name == "aeo_read_repo_memory":
            repo_path = str(arguments.get("repo_path") or "").strip()
            if not repo_path:
                raise ValueError("repo_path is required.")
            store = RepoMemoryStore(repo_path)
            return {
                "repo_path": store.repo_root,
                "entries": [e.to_dict() for e in store.load_entries()],
            }

        svc = self._service_factory()
        if name == "aeo_list_projects":
            return {"projects": [s.to_dict() for s in svc.list_projects()]}
        if name == "aeo_inspect_repo":
            return svc.inspect_repository(str(arguments["project_id"]))
        if name == "aeo_propose_plan":
            graph, _ = asyncio.run(
                svc.generate_plan(
                    project_id=str(arguments["project_id"]),
                    existing_repo_summary=str(arguments.get("summary") or ""),
                )
            )
            return {
                "project_id": graph.project_id,
                "version": graph.version,
                "status": graph.status.value,
                "tasks_count": len(graph.tasks),
                "tasks": [{"id": tid, "title": t.title, "status": t.status.value} for tid, t in graph.tasks.items()],
            }
        if name == "aeo_get_diff":
            ver = arguments.get("version")
            return svc.get_project_diff(str(arguments["project_id"]), version=int(ver) if ver is not None else None)
        if name == "aeo_retry_task":
            task = asyncio.run(
                svc.retry_task(
                    project_id=str(arguments["project_id"]),
                    task_id=str(arguments["task_id"]),
                    hint=arguments.get("hint"),
                    override_verification_cmd=arguments.get("override_verification_cmd"),
                )
            )
            return {"task_id": task.id, "status": task.status.value, "attempt_count": task.attempt_count}
        raise ValueError(f"Unknown MCP tool: '{name}'")

    def handle_message(self, msg: dict[str, Any]) -> dict[str, Any] | None:
        """Processes one decoded JSON-RPC 2.0 request and returns response dict (None for notifications)."""
        req_id = msg.get("id")
        method = str(msg.get("method") or "")
        params = msg.get("params") if isinstance(msg.get("params"), dict) else {}

        # Notifications have no id and expect no reply
        if req_id is None and method.startswith("notifications/"):
            return None

        try:
            if method == "initialize":
                result: dict[str, Any] = {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "autonomous-engineering-orchestrator", "version": "1.0.0"},
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": _tool_definitions()}
            elif method == "tools/call":
                tool_name = str(params.get("name") or "")
                args = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
                raw_out = self._call_tool(tool_name, args)
                redacted_out = SecretRedactor.redact_structure(raw_out)
                result = {
                    "content": [{"type": "text", "text": json.dumps(redacted_out, indent=2, default=str)}],
                    "isError": False,
                }
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Method '{method}' not found"},
                }
            return {"jsonrpc": "2.0", "id": req_id, "result": result}
        except Exception as err:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": SecretRedactor.redact(str(err))}],
                    "isError": True,
                },
            } if method == "tools/call" else {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32000, "message": SecretRedactor.redact(str(err))},
            }


def serve_mcp_stdio(
    db_path: str | None = None,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
) -> None:
    """Runs blocking MCP stdio JSON-RPC 2.0 loop supporting newline JSON and Content-Length framing."""
    in_stream = stdin or sys.stdin
    out_stream = stdout or sys.stdout
    server = AeoMcpServer(db_path=db_path)

    def _emit(payload_obj: dict[str, Any], use_content_length: bool) -> None:
        encoded = json.dumps(payload_obj)
        if use_content_length:
            byte_len = len(encoded.encode("utf-8"))
            out_stream.write(f"Content-Length: {byte_len}\r\n\r\n{encoded}")
        else:
            out_stream.write(encoded + "\n")
        out_stream.flush()

    while True:
        raw_line = in_stream.readline()
        if raw_line == "":
            break
        line = raw_line.strip()
        if not line:
            continue

        framed = False
        if line.lower().startswith("content-length:"):
            framed = True
            headers = [line]
            content_len = 0
            for hdr_line in headers:
                k, _, v = hdr_line.partition(":")
                if k.strip().lower() == "content-length":
                    try:
                        content_len = int(v.strip())
                    except ValueError:
                        content_len = 0
            # Drain remaining header lines until blank separator line
            while True:
                sep = in_stream.readline()
                if sep == "" or sep.strip() == "":
                    break
                k, _, v = sep.partition(":")
                if k.strip().lower() == "content-length":
                    try:
                        content_len = int(v.strip())
                    except ValueError:
                        pass
            if content_len <= 0:
                continue
            body_text = in_stream.read(content_len)
            if not body_text:
                break
        else:
            body_text = line

        try:
            msg = json.loads(body_text)
        except json.JSONDecodeError:
            _emit(
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}},
                use_content_length=framed,
            )
            continue

        resp = server.handle_message(msg)
        if resp is not None:
            _emit(resp, use_content_length=framed)
