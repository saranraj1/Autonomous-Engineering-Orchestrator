"""Integration tests for mTLS ControlPlaneClusterCoordinator, WorkerDaemon, Cluster UI API & CLI."""

from __future__ import annotations

import time

from click.testing import CliRunner
from fastapi.testclient import TestClient

from src.cli.main import cli
from src.distributed.crypto import generate_mtls_test_certs
from src.distributed.models import NodeCapability, NodeStatus, WorkerNode
from src.distributed.worker_daemon import ControlPlaneClusterCoordinator, WorkerDaemon
from src.ui_server.app import create_ui_app


def test_mtls_worker_daemon_registration_dispatch_and_failover(tmp_path):
    ca, srv_cert, srv_key, cli_cert, cli_key = generate_mtls_test_certs(str(tmp_path / "certs"))
    ws = tmp_path / "workspace"
    ws.mkdir()
    (ws / ".env").write_text("SECRET=should_not_copy", encoding="utf-8")
    (ws / "test_remote_ok.py").write_text(
        "from pathlib import Path\n\ndef test_remote_worker_write():\n    Path('remote_created.txt').write_text('ok-from-worker', encoding='utf-8')\n    assert True\n",
        encoding="utf-8",
    )

    coordinator = ControlPlaneClusterCoordinator(
        host="127.0.0.1",
        port=0,
        ca_cert_path=ca,
        server_cert_path=srv_cert,
        server_key_path=srv_key,
    )
    coordinator.start()
    try:
        daemon = WorkerDaemon(
            control_plane_host="127.0.0.1",
            control_plane_port=coordinator.bound_port,
            ca_cert_path=ca,
            client_cert_path=cli_cert,
            client_key_path=cli_key,
            node_id="worker-mtls-1",
            heartbeat_interval=0.5,
        )
        daemon.start_in_background()

        deadline = time.time() + 5.0
        while time.time() < deadline:
            nodes = coordinator.node_registry.list_nodes(status=NodeStatus.ONLINE)
            if any(n.node_id == "worker-mtls-1" for n in nodes):
                break
            time.sleep(0.05)

        online = coordinator.node_registry.list_nodes(status=NodeStatus.ONLINE)
        assert len(online) == 1
        assert online[0].node_id == "worker-mtls-1"

        res = coordinator.dispatch_remote_task(
            task_id="TASK-REMOTE-01",
            workspace_path=str(ws),
            commands=["pytest -q"],
            timeout_seconds=15.0,
        )
        assert res["status"] == "PASS"
        assert (ws / "remote_created.txt").read_text(encoding="utf-8") == "ok-from-worker"

        # Stop worker and confirm it marks OFFLINE cleanly
        daemon.stop()
        deadline2 = time.time() + 3.0
        while time.time() < deadline2:
            if not coordinator.node_registry.list_nodes(status=NodeStatus.ONLINE):
                break
            time.sleep(0.05)
        assert coordinator.node_registry.list_nodes(status=NodeStatus.ONLINE) == []
    finally:
        coordinator.stop()


def test_cluster_api_endpoints_nodes_leases_drain_and_cli_help(monkeypatch, tmp_path):
    monkeypatch.setenv("AEO_RUNTIME", "local")
    db_file = str(tmp_path / "cluster_ui.db")
    app = create_ui_app(db_path=db_file, env_path=str(tmp_path / ".env"))
    app.state.node_registry.register_node(
        WorkerNode(
            node_id="node-alpha",
            address="10.0.0.5",
            port=9100,
            capabilities=NodeCapability(cpu_cores=8, ram_mb=16384),
            status=NodeStatus.ONLINE,
        )
    )
    app.state.lease_manager.grant_lease("TASK-99", "node-alpha")

    with TestClient(app) as client:
        n_res = client.get("/api/cluster/nodes")
        assert n_res.status_code == 200
        n_data = n_res.json()
        assert n_data["distributed_enabled"] is False
        assert len(n_data["nodes"]) == 1
        assert n_data["nodes"][0]["node_id"] == "node-alpha"

        l_res = client.get("/api/cluster/leases")
        assert l_res.status_code == 200
        assert len(l_res.json()["leases"]) == 1

        d_res = client.post("/api/cluster/drain/node-alpha")
        assert d_res.status_code == 200
        assert d_res.json()["node"]["status"] == "DRAINING"

        iso_res = client.get("/api/cluster/isolation-matrix")
        assert iso_res.status_code == 200
        assert "worktree_local" in iso_res.json()["matrix"]

    runner = CliRunner()
    res_worker = runner.invoke(cli, ["worker", "join", "--help"])
    assert res_worker.exit_code == 0
    assert "--control-plane" in res_worker.output
    res_run = runner.invoke(cli, ["run", "--help"])
    assert res_run.exit_code == 0
    assert "--require-distributed" in res_run.output

    # Verify --require-distributed fails closed on SQLite/local mode cleanly
    from src.cli.factory import build_orchestrator_service
    svc, _ = build_orchestrator_service(db_path=db_file)
    ws_cli = tmp_path / "ws_cli"
    ws_cli.mkdir()
    p = svc.create_project("req-dist-test", str(ws_cli), "Verify require-distributed fail closed")
    import asyncio
    asyncio.run(svc.generate_plan(p.id))
    pres = svc.get_plan_review(p.id)
    svc.approve_plan(p.id, pres.graph_version, pres.content_hash, notes="approve for gate test")
    res_fail = runner.invoke(cli, ["--db-path", db_file, "run", p.id, "--require-distributed"])
    assert res_fail.exit_code != 0
    assert "admission gate failed" in res_fail.output.lower() or "distributed" in res_fail.output.lower()
