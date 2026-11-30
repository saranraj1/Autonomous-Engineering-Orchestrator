"""Integration tests for Plan 1 Phase C/D: GitHubBridge, RepoMemoryStore (.aeo/memory.json), and AeoMcpServer."""

from __future__ import annotations

import io
import json
from pathlib import Path
import subprocess

from src.mcp_bridge.server import AeoMcpServer, serve_mcp_stdio
from src.intelligence.repo_memory import RepoMemoryStore
from src.worktree.github_bridge import GitHubBridge


def test_repo_memory_store_redacts_secrets_and_updates_git_exclude(tmp_path: Path) -> None:
    repo = tmp_path / "mem_repo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)

    store = RepoMemoryStore(str(repo))
    entry = store.record_postmortem(
        task_id="TASK-1",
        title="JWT Verifier",
        lesson="Use RS256 explicitly; never leak key=AIzaSySecretTokenValue1234567890",
    )
    assert "AIzaSySecretTokenValue" not in entry.summary
    assert "[REDACTED" in entry.summary

    # Ensure .aeo/ excluded locally in .git/info/exclude so git status stays clean
    exclude_file = repo / ".git" / "info" / "exclude"
    assert exclude_file.exists()
    assert ".aeo/" in exclude_file.read_text(encoding="utf-8")

    st = subprocess.run(["git", "status", "--porcelain"], cwd=repo, capture_output=True, text=True, check=True)
    assert ".aeo/" not in st.stdout

    prompt_ctx = store.render_prompt_context()
    assert "[postmortem]" in prompt_ctx
    assert "JWT Verifier" in prompt_ctx


def test_github_bridge_issue_parse_and_status(monkeypatch) -> None:
    fake_issue = json.dumps({
        "number": 42,
        "title": "Add rate limiting",
        "body": "Enforce 100 req/min cleanly with token AIzaSyFakeKeyToken1234567890abcdefg",
        "url": "https://github.com/org/repo/issues/42",
        "labels": [{"name": "backend"}],
    })

    class FakeProc:
        returncode = 0
        stdout = fake_issue
        stderr = ""

    monkeypatch.setattr("shutil.which", lambda name: "gh" if name == "gh" else None)
    monkeypatch.setattr("subprocess.run", lambda *args, **kwargs: FakeProc())

    parsed = GitHubBridge.fetch_issue("#42")
    assert parsed["number"] == 42
    assert "GitHub Issue #42: Add rate limiting" in parsed["specification"]
    assert "AIzaSyFakeKey" not in parsed["specification"]


def test_mcp_stdio_server_initialize_tools_list_and_call(tmp_path: Path) -> None:
    repo = tmp_path / "mcp_repo"
    repo.mkdir()
    RepoMemoryStore(str(repo)).record_entry("convention", "Run pytest -q before merge")

    server = AeoMcpServer(db_path=str(tmp_path / "mcp.db"))
    in_buf = io.StringIO(
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        + "\n"
        + json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"})
        + "\n"
        + json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        + "\n"
        + json.dumps({
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "aeo_read_repo_memory", "arguments": {"repo_path": str(repo)}},
        })
        + "\n"
        + json.dumps({
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "aeo_list_projects", "arguments": {}},
        })
        + "\n"
    )
    out_buf = io.StringIO()

    # Use server directly over loop reading from in_buf
    for line in in_buf:
        resp = server.handle_message(json.loads(line))
        if resp is not None:
            out_buf.write(json.dumps(resp) + "\n")

    lines = [json.loads(l) for l in out_buf.getvalue().strip().splitlines()]
    assert len(lines) == 4  # notification produced no response
    assert lines[0]["id"] == 1
    assert lines[0]["result"]["serverInfo"]["name"] == "autonomous-engineering-orchestrator"
    tool_names = {t["name"] for t in lines[1]["result"]["tools"]}
    assert {"aeo_list_projects", "aeo_inspect_repo", "aeo_propose_plan", "aeo_get_diff", "aeo_retry_task", "aeo_read_repo_memory"}.issubset(tool_names)
    mem_payload = json.loads(lines[2]["result"]["content"][0]["text"])
    assert mem_payload["entries"][0]["summary"] == "Run pytest -q before merge"
    assert json.loads(lines[3]["result"]["content"][0]["text"]) == {"projects": []}


def test_mcp_stdio_server_handles_content_length_and_newline_framing(tmp_path: Path) -> None:
    req1 = json.dumps({"jsonrpc": "2.0", "id": 10, "method": "initialize", "params": {}})
    req2 = json.dumps({"jsonrpc": "2.0", "id": 11, "method": "tools/list", "params": {}})
    framed = (
        f"Content-Length: {len(req1.encode('utf-8'))}\r\n\r\n{req1}"
        f"Content-Length: {len(req2.encode('utf-8'))}\r\n\r\n{req2}"
    )
    in_buf = io.StringIO(framed)
    out_buf = io.StringIO()
    serve_mcp_stdio(db_path=str(tmp_path / "framed.db"), stdin=in_buf, stdout=out_buf)

    out_text = out_buf.getvalue()
    assert out_text.count("Content-Length:") == 2
    assert '"id": 10' in out_text
    assert '"aeo_list_projects"' in out_text

