"""Integration tests for Resource-Gated Distributed Execution, Enterprise Sandbox, QEMU/WHPX Runner & Isolation Router."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from src.distributed.crypto import generate_mtls_test_certs
from src.distributed.gate import (
    DistributedExecutionGate,
    DistributedExecutionRequiredError,
    evaluate_distributed_readiness,
)
from src.distributed.models import NodeCapability, NodeStatus, WorkerNode
from src.distributed.node_registry import NodeRegistry
from src.policies.docker_sandbox import EnterpriseContainerSandbox
from src.policies.isolation_router import IsolationTier, IsolationTierRouter, IsolationTierUnavailableError
from src.policies.qemu_vm_runner import QemuPrerequisiteError, QemuWhpxVmRunner
from src.scheduler.models import UnauthorizedGraphExecutionError


class _FakePostgresBackend:
    backend_name = "postgres"


def test_distributed_gate_disabled_by_default_and_fail_closed(monkeypatch, caplog):
    monkeypatch.delenv("AEO_DISTRIBUTED_ENABLED", raising=False)
    gate = DistributedExecutionGate(db_backend=None)

    with caplog.at_level(logging.INFO):
        decision = gate.evaluate(require_distributed=False)
    assert decision.enabled is False
    assert "Disabled by default" in decision.reason
    assert any("DISTRIBUTED_BYPASSED" in rec.message for rec in caplog.records)

    with pytest.raises(DistributedExecutionRequiredError):
        gate.evaluate(require_distributed=True)


def test_distributed_gate_requires_postgres_mtls_and_online_nodes(monkeypatch, tmp_path):
    monkeypatch.setenv("AEO_DISTRIBUTED_ENABLED", "true")
    monkeypatch.setenv("AEO_MIN_NODE_FREE_RAM_MB", "1")

    # 1. SQLite rejected even when opted in
    dec_sqlite = evaluate_distributed_readiness(db_backend="sqlite", online_nodes_count=1)
    assert dec_sqlite.enabled is False
    assert "PostgreSQL backend is required" in dec_sqlite.reason

    # 1b. Insufficient free host RAM fails closed deterministically
    dec_ram = evaluate_distributed_readiness(
        db_backend=_FakePostgresBackend(),
        min_free_ram_mb=999_999_999,
        online_nodes_count=1,
    )
    assert dec_ram.enabled is False
    assert "RAM" in dec_ram.reason

    # 2. Postgres without mTLS certs when required -> fail closed
    dec_no_cert = evaluate_distributed_readiness(
        db_backend=_FakePostgresBackend(),
        min_free_ram_mb=1,
        online_nodes_count=1,
        require_mtls=True,
    )
    assert dec_no_cert.enabled is False
    assert "mTLS" in dec_no_cert.reason

    # 3. Valid certs + Postgres + online node -> enabled
    ca, srv_cert, srv_key, _, _ = generate_mtls_test_certs(str(tmp_path))
    reg = NodeRegistry()
    gate = DistributedExecutionGate(
        db_backend=_FakePostgresBackend(),
        node_registry=reg,
        min_free_ram_mb=1,
        require_mtls=True,
        ca_cert_path=ca,
        server_cert_path=srv_cert,
        server_key_path=srv_key,
    )
    # 0 nodes registered -> disabled
    assert gate.evaluate(require_distributed=False).enabled is False

    reg.register_node(
        WorkerNode(
            node_id="w-1",
            address="127.0.0.1",
            port=9001,
            capabilities=NodeCapability(cpu_cores=4, ram_mb=8192),
            status=NodeStatus.ONLINE,
        )
    )
    ok_dec = gate.evaluate(require_distributed=True)
    assert ok_dec.enabled is True


def test_enterprise_container_sandbox_hardened_args(tmp_path):
    ws = tmp_path / "repo"
    ws.mkdir()
    runner = EnterpriseContainerSandbox(
        image="ghcr.io/aeo/runner:1.0",
        seccomp_profile="/etc/aeo/seccomp.json",
        read_only_rootfs=True,
        egress_allowlist=("pypi.org",),
        registry_auth_config="/etc/docker/ro_config.json",
    )
    argv = runner.build_docker_run_args(["pytest", "-q"], str(ws))
    joined = " ".join(argv)
    assert "--config /etc/docker/ro_config.json" in joined
    assert "--cap-drop=ALL" in joined
    assert "--security-opt=no-new-privileges" in joined
    assert "--security-opt=seccomp=/etc/aeo/seccomp.json" in joined
    assert "--read-only" in joined
    assert "--tmpfs /tmp:rw,noexec,nosuid,size=256m" in joined
    assert "--network=none" in joined
    assert "AEO_EGRESS_ALLOWLIST=pypi.org" in joined


def test_qemu_runner_fails_closed_when_unprovisioned_and_runs_overlay_with_mocked_binaries(monkeypatch, tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / ".git").mkdir()
    (ws / ".git" / "config").write_text("secret-git", encoding="utf-8")
    (ws / ".env").write_text("API_KEY=secret123", encoding="utf-8")
    (ws / "app.py").write_text("x = 1\n", encoding="utf-8")

    # 1. No QEMU binaries -> fail closed
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    runner = QemuWhpxVmRunner(backing_image_path=str(tmp_path / "missing.qcow2"))
    with pytest.raises(QemuPrerequisiteError):
        runner.run_command(["pytest"], str(ws))

    # 2. Provision dummy backing image & verified SHA256 + whpx accel probe
    backing = tmp_path / "base.qcow2"
    backing.write_bytes(b"QCOW2_TEST_IMAGE")
    sha = hashlib.sha256(b"QCOW2_TEST_IMAGE").hexdigest()

    monkeypatch.setattr(shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr("src.policies.qemu_vm_runner.query_available_ram_mb", lambda: 8192)
    monkeypatch.setattr("src.policies.qemu_vm_runner._query_free_disk_mb", lambda _p: 50000)

    def _fake_subprocess_run(cmd, **_kwargs):
        if "-accel" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="Accelerators supported: tcg whpx\n", stderr="")
        if "create" in cmd:
            Path(cmd[-1]).write_bytes(b"OVERLAY")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", _fake_subprocess_run)

    captured = {}

    def _fake_guest(qemu_argv, command_str, in_archive, timeout_s):
        captured["argv"] = qemu_argv
        captured["in_archive"] = in_archive
        return (0, "1 passed in VM", "", b"")

    runner_ok = QemuWhpxVmRunner(
        backing_image_path=str(backing),
        expected_sha256=sha,
        guest_executor=_fake_guest,
    )
    res = runner_ok.run_command(["pytest", "-q"], str(ws))
    assert res.exit_code == 0
    assert "accel=whpx" in " ".join(captured["argv"])
    assert "-nic none" in " ".join(captured["argv"])
    # Ensure input archive excluded .git and .env
    import io, tarfile
    with tarfile.open(fileobj=io.BytesIO(captured["in_archive"]), mode="r:gz") as tf:
        names = tf.getnames()
    assert "app.py" in names
    assert all(".env" not in n and ".git" not in n for n in names)


def test_isolation_router_matrix_and_fail_closed(monkeypatch, tmp_path):
    monkeypatch.setattr(shutil, "which", lambda _n: None)
    router = IsolationTierRouter(repo_root=str(tmp_path))
    matrix = router.get_readiness_matrix()
    assert matrix[IsolationTier.WORKTREE_LOCAL.value]["available"] is True
    assert matrix[IsolationTier.DOCKER_CONTAINER.value]["available"] is False
    assert matrix[IsolationTier.QEMU_WHPX_VM.value]["available"] is False

    auto_sel = router.select_tier("auto")
    assert auto_sel.tier == IsolationTier.WORKTREE_LOCAL

    with pytest.raises(IsolationTierUnavailableError):
        router.select_tier("qemu_whpx_vm")
