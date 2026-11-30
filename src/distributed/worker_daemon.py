"""Distributed Worker Daemon (`aeo worker join`) and Control-Plane mTLS Coordinator."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
import os
import platform
import shutil
import socket
import sys
import tarfile
import tempfile
import threading
import time
import uuid
from typing import Any, Callable, Dict, Optional

from src.bridge.protocol import BridgeFrame, FrameFlags, FrameType
from src.bridge.transport import FrameTransport, TransportClosedError, TransportError
from src.diagnostics.redaction import SecretRedactor
from src.distributed.dispatcher import DistributedTaskDispatcher
from src.distributed.lease_manager import LeaseManager
from src.distributed.models import NodeCapability, NodeStatus, WorkerNode
from src.distributed.mtls_transport import (
    MTLSServer,
    create_client_ssl_context,
    create_server_ssl_context,
)
from src.distributed.node_registry import NodeRegistry
from src.policies.confinement import canonicalize_path, is_path_inside_workspace, is_sensitive_path
from src.policies.docker_sandbox import probe_docker_daemon
from src.verification.engine import VerificationEngine
from src.verification.models import VerificationSpec, VerificationStatus

logger = logging.getLogger(__name__)


def detect_node_capabilities() -> NodeCapability:
    """Queries live host hardware & runtime capabilities cleanly."""
    from src.distributed.gate import query_available_ram_mb

    cpus = os.cpu_count() or 2
    ram_mb = query_available_ram_mb() or 4096
    os_name = platform.system().lower()
    if "windows" in os_name:
        os_plat = "windows"
    elif "darwin" in os_name:
        os_plat = "darwin"
    else:
        os_plat = "linux"

    runtimes = [f"python{sys.version_info.major}.{sys.version_info.minor}"]
    if shutil.which("git"):
        runtimes.append("git")
    if probe_docker_daemon(timeout_seconds=1.5).available:
        runtimes.append("docker")
    if shutil.which("qemu-system-x86_64"):
        runtimes.append("qemu-whpx")

    return NodeCapability(
        cpu_cores=cpus,
        ram_mb=ram_mb,
        gpu_available=bool(shutil.which("nvidia-smi")),
        gpu_model="NVIDIA GPU" if shutil.which("nvidia-smi") else None,
        os_platform=os_plat,
        runtimes=runtimes,
    )


def pack_workspace_archive(workspace_path: str) -> bytes:
    """Creates a clean, secret-stripped tar.gz payload from workspace_path."""
    canon_ws = canonicalize_path(workspace_path)
    buf = io.BytesIO()
    ignore_dirs = {".git", ".aeo", "__pycache__", ".pytest_cache", "node_modules", ".venv", "venv"}
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for dp, dns, fns in os.walk(canon_ws):
            dns[:] = sorted(d for d in dns if d not in ignore_dirs)
            for fn in sorted(fns):
                full_p = os.path.join(dp, fn)
                rel = os.path.relpath(full_p, canon_ws).replace("\\", "/")
                if is_sensitive_path(rel) or os.path.islink(full_p):
                    continue
                tf.add(full_p, arcname=rel, recursive=False)
    return buf.getvalue()


def unpack_workspace_archive(archive_bytes: bytes, dest_dir: str) -> list[str]:
    """Extracts a tar.gz payload strictly confined inside dest_dir, rejecting traversal/symlinks."""
    canon_dest = canonicalize_path(dest_dir)
    os.makedirs(canon_dest, exist_ok=True)
    extracted: list[str] = []
    buf = io.BytesIO(archive_bytes)
    with tarfile.open(fileobj=buf, mode="r:gz") as tf:
        for member in tf.getmembers():
            if member.issym() or member.islnk() or member.isdev():
                raise ValueError(f"Unsafe archive entry rejected: {member.name}")
            clean_name = member.name.replace("\\", "/").lstrip("/")
            if not clean_name or ".." in clean_name.split("/"):
                raise ValueError(f"Path traversal archive entry rejected: {member.name}")
            if is_sensitive_path(clean_name):
                continue
            target = canonicalize_path(os.path.join(canon_dest, clean_name))
            if not is_path_inside_workspace(target, canon_dest):
                raise ValueError(f"Archive path escape rejected: {member.name}")
            if member.isdir():
                os.makedirs(target, exist_ok=True)
            elif member.isfile():
                os.makedirs(os.path.dirname(target), exist_ok=True)
                src_f = tf.extractfile(member)
                if src_f is not None:
                    with open(target, "wb") as out_f:
                        out_f.write(src_f.read())
                    extracted.append(clean_name)
    return extracted


class ControlPlaneClusterCoordinator:
    """Control-plane coordinator accepting mTLS worker registrations, heartbeats, and task dispatches."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 0,
        ca_cert_path: str = "",
        server_cert_path: str = "",
        server_key_path: str = "",
        node_registry: Optional[NodeRegistry] = None,
        lease_manager: Optional[LeaseManager] = None,
        dispatcher: Optional[DistributedTaskDispatcher] = None,
        event_sink: Optional[Callable[[dict[str, Any]], None]] = None,
    ) -> None:
        self.host = host
        self.port = port
        self.ca_cert_path = ca_cert_path
        self.server_cert_path = server_cert_path
        self.server_key_path = server_key_path
        self.node_registry = node_registry or NodeRegistry()
        self.lease_manager = lease_manager or LeaseManager(default_duration_seconds=60)
        self.dispatcher = dispatcher or DistributedTaskDispatcher(
            node_registry=self.node_registry,
            lease_manager=self.lease_manager,
        )
        self.event_sink = event_sink
        self._server: Optional[MTLSServer] = None
        self._lock = threading.RLock()
        self._connections: Dict[str, FrameTransport] = {}
        self._pending_results: Dict[str, threading.Event] = {}
        self._results: Dict[str, dict[str, Any]] = {}
        self._seq = 0

    @property
    def bound_port(self) -> int:
        return self._server.bound_port if self._server else self.port

    def start(self) -> None:
        ssl_ctx = create_server_ssl_context(
            ca_cert_path=self.ca_cert_path,
            server_cert_path=self.server_cert_path,
            server_key_path=self.server_key_path,
        )
        self._server = MTLSServer(
            host=self.host,
            port=self.port,
            ssl_context=ssl_ctx,
            on_client_connected=self._handle_worker_connection,
        )
        self._server.start()

    def stop(self) -> None:
        with self._lock:
            for tr in list(self._connections.values()):
                try:
                    tr.close()
                except Exception:
                    pass
            self._connections.clear()
        if self._server:
            self._server.stop()

    def _next_seq(self) -> int:
        with self._lock:
            self._seq += 1
            return self._seq

    def _send_json(self, transport: FrameTransport, msg: dict[str, Any]) -> None:
        data = json.dumps(msg).encode("utf-8")
        frame = BridgeFrame(
            frame_type=FrameType.DATA,
            stream_id=1,
            sequence_number=self._next_seq(),
            flags=FrameFlags.FIN,
            payload=data,
        )
        transport.send_frame(frame, timeout=15.0)

    def _handle_worker_connection(self, transport: FrameTransport, tls_conn: Any) -> None:
        bound_node_id: Optional[str] = None
        try:
            while True:
                try:
                    frame = transport.receive_frame(timeout=30.0)
                except TransportError as err:
                    if "timed out" in str(err).lower():
                        continue
                    raise
                if frame.frame_type == FrameType.PING:
                    pong = BridgeFrame(
                        frame_type=FrameType.PONG,
                        stream_id=frame.stream_id,
                        sequence_number=self._next_seq(),
                    )
                    transport.send_frame(pong, timeout=5.0)
                    continue
                if frame.frame_type == FrameType.CLOSE:
                    break
                if frame.frame_type != FrameType.DATA:
                    continue

                payload = json.loads(frame.payload.decode("utf-8"))
                msg_type = str(payload.get("type") or "")

                if msg_type == "REGISTER":
                    bound_node_id = str(payload.get("node_id") or f"node-{uuid.uuid4().hex[:8]}")
                    caps_raw = payload.get("capabilities") or {}
                    caps = NodeCapability(
                        cpu_cores=int(caps_raw.get("cpu_cores", 2)),
                        ram_mb=int(caps_raw.get("ram_mb", 4096)),
                        gpu_available=bool(caps_raw.get("gpu_available", False)),
                        gpu_model=caps_raw.get("gpu_model"),
                        os_platform=str(caps_raw.get("os_platform", "linux")),
                        runtimes=list(caps_raw.get("runtimes") or ["python3.11"]),
                    )
                    node = WorkerNode(
                        node_id=bound_node_id,
                        address=str(payload.get("address") or "127.0.0.1"),
                        port=int(payload.get("port") or 0),
                        status=NodeStatus.ONLINE,
                        capabilities=caps,
                    )
                    self.node_registry.register_node(node)
                    with self._lock:
                        self._connections[bound_node_id] = transport
                    self._send_json(transport, {"type": "REGISTER_ACK", "node_id": bound_node_id})

                elif msg_type == "HEARTBEAT" and bound_node_id:
                    self.node_registry.record_heartbeat(bound_node_id)
                    lease_id = payload.get("lease_id")
                    if lease_id:
                        try:
                            self.lease_manager.renew_lease(str(lease_id))
                        except Exception:
                            pass
                    self._send_json(transport, {"type": "HEARTBEAT_ACK", "node_id": bound_node_id})

                elif msg_type == "EVENT" and self.event_sink:
                    self.event_sink(SecretRedactor.redact_structure(payload))

                elif msg_type == "TASK_RESULT":
                    task_id = str(payload.get("task_id") or "")
                    with self._lock:
                        self._results[task_id] = SecretRedactor.redact_structure(payload)
                        ev = self._pending_results.get(task_id)
                    if ev is not None:
                        ev.set()
        except (TransportClosedError, TransportError, OSError, json.JSONDecodeError):
            pass
        finally:
            if bound_node_id:
                with self._lock:
                    self._connections.pop(bound_node_id, None)
                self.node_registry.update_status(bound_node_id, NodeStatus.OFFLINE)
            transport.close()

    def dispatch_remote_task(
        self,
        *,
        task_id: str,
        workspace_path: str,
        commands: list[str],
        prompt: str = "",
        timeout_seconds: float = 60.0,
        required_capabilities: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        """Selects an eligible online node, grants lease, pushes archive over mTLS, and awaits result."""
        from src.tasks.models import Task

        synthetic = Task(id=task_id, project_id="cluster", title=task_id, description=prompt)
        node, lease = self.dispatcher.dispatch_task(synthetic, required_capabilities=required_capabilities)
        with self._lock:
            transport = self._connections.get(node.node_id)
            if not transport:
                self.dispatcher.complete_task(task_id, lease.lease_id)
                raise RuntimeError(f"Worker node '{node.node_id}' connection unavailable.")
            wait_ev = threading.Event()
            self._pending_results[task_id] = wait_ev

        archive_b64 = base64.b64encode(pack_workspace_archive(workspace_path)).decode("ascii")
        self._send_json(
            transport,
            {
                "type": "TASK_ASSIGN",
                "task_id": task_id,
                "lease_id": lease.lease_id,
                "commands": list(commands),
                "prompt": prompt,
                "archive_b64": archive_b64,
                "timeout_seconds": timeout_seconds,
            },
        )

        signaled = wait_ev.wait(timeout=timeout_seconds)
        with self._lock:
            self._pending_results.pop(task_id, None)
            result = self._results.pop(task_id, None)

        if not signaled or result is None:
            # Fail closed on missing reply or crashed worker
            self.node_registry.update_status(node.node_id, NodeStatus.OFFLINE)
            raise TimeoutError(f"Remote worker '{node.node_id}' did not finish task '{task_id}' within {timeout_seconds}s.")

        self.dispatcher.complete_task(task_id, lease.lease_id)
        if result.get("output_archive_b64"):
            out_bytes = base64.b64decode(result["output_archive_b64"])
            unpack_workspace_archive(out_bytes, workspace_path)
        return result


class WorkerDaemon:
    """Headless remote worker daemon connecting over mTLS (`aeo worker join`)."""

    def __init__(
        self,
        control_plane_host: str,
        control_plane_port: int,
        ca_cert_path: str,
        client_cert_path: str,
        client_key_path: str,
        node_id: Optional[str] = None,
        heartbeat_interval: float = 5.0,
        sandbox_mode: str = "worktree_local",
    ) -> None:
        self.control_plane_host = control_plane_host
        self.control_plane_port = control_plane_port
        self.ca_cert_path = ca_cert_path
        self.client_cert_path = client_cert_path
        self.client_key_path = client_key_path
        self.node_id = node_id or f"worker-{uuid.uuid4().hex[:8]}"
        self.heartbeat_interval = max(0.2, heartbeat_interval)
        self.sandbox_mode = sandbox_mode
        self._stop_event = threading.Event()
        self._transport: Optional[FrameTransport] = None
        self._seq = 0
        self._active_lease_id: Optional[str] = None
        self._lock = threading.RLock()

    def stop(self) -> None:
        self._stop_event.set()
        if self._transport:
            try:
                self._transport.close()
            except Exception:
                pass

    def start_in_background(self) -> threading.Thread:
        """Starts run_forever() in a background daemon thread."""
        t = threading.Thread(target=self.run_forever, daemon=True)
        t.start()
        return t

    def _send_json(self, msg: dict[str, Any]) -> None:
        if not self._transport:
            return
        with self._lock:
            self._seq += 1
            seq = self._seq
        frame = BridgeFrame(
            frame_type=FrameType.DATA,
            stream_id=1,
            sequence_number=seq,
            flags=FrameFlags.FIN,
            payload=json.dumps(msg).encode("utf-8"),
        )
        self._transport.send_frame(frame, timeout=10.0)

    def _execute_assigned_task(self, payload: dict[str, Any]) -> dict[str, Any]:
        task_id = str(payload.get("task_id") or "")
        commands = [str(c) for c in (payload.get("commands") or ["python -m pytest -q"])]
        prompt = str(payload.get("prompt") or "")
        timeout_seconds = float(payload.get("timeout_seconds") or 60.0)
        archive_b64 = str(payload.get("archive_b64") or "")

        with tempfile.TemporaryDirectory(prefix=f"aeo_w_{task_id}_") as tmp_ws:
            if archive_b64:
                unpack_workspace_archive(base64.b64decode(archive_b64), tmp_ws)

            self._send_json(
                {
                    "type": "EVENT",
                    "node_id": self.node_id,
                    "task_id": task_id,
                    "event_type": "worker_task_started",
                }
            )
            action_summary = ""
            if prompt:
                from src.runtime.local_action_runtime import LocalWorkspaceActionRuntime

                local_rt = LocalWorkspaceActionRuntime()
                if local_rt.parse_actions_from_prompt(prompt):
                    act_res = asyncio.run(
                        local_rt.execute_task(
                            prompt=prompt,
                            workspace_path=tmp_ws,
                            timeout_seconds=timeout_seconds,
                        )
                    )
                    action_summary = act_res.text_output or ""
                    if not act_res.is_success:
                        return {
                            "type": "TASK_RESULT",
                            "node_id": self.node_id,
                            "task_id": task_id,
                            "lease_id": payload.get("lease_id"),
                            "passed": False,
                            "status": "FAIL",
                            "evidence_hash": "",
                            "stdout": SecretRedactor.redact(
                                (act_res.error_message or action_summary)[:4000]
                            ),
                            "output_archive_b64": "",
                        }

            verif_engine = VerificationEngine(default_workspace_boundary=tmp_ws)
            spec = VerificationSpec(
                name=f"worker_{task_id}",
                commands=tuple(commands),
                timeout_seconds=max(1, int(timeout_seconds)),
            )
            res = asyncio.run(
                verif_engine.execute_verification(
                    task_id=task_id,
                    spec=spec,
                    workspace_boundary=tmp_ws,
                )
            )
            out_archive = pack_workspace_archive(tmp_ws)
            stdout_txt = "\n".join(c.stdout for c in res.command_results)
            if action_summary:
                stdout_txt = f"{action_summary}\n{stdout_txt}".strip()
            return {
                "type": "TASK_RESULT",
                "node_id": self.node_id,
                "task_id": task_id,
                "lease_id": payload.get("lease_id"),
                "passed": bool(res.passed and res.status == VerificationStatus.PASS),
                "status": res.status.value,
                "evidence_hash": res.evidence_hash,
                "stdout": SecretRedactor.redact(stdout_txt[:4000]),
                "output_archive_b64": base64.b64encode(out_archive).decode("ascii"),
            }

    def run_forever(self) -> None:
        """Connects to the control plane via mTLS and services assigned tasks until stopped."""
        ssl_ctx = create_client_ssl_context(
            ca_cert_path=self.ca_cert_path,
            client_cert_path=self.client_cert_path,
            client_key_path=self.client_key_path,
        )
        raw_sock = socket.create_connection((self.control_plane_host, self.control_plane_port), timeout=10.0)
        tls_sock = ssl_ctx.wrap_socket(raw_sock, server_hostname=self.control_plane_host)
        self._transport = FrameTransport(tls_sock)

        caps = detect_node_capabilities()
        self._send_json(
            {
                "type": "REGISTER",
                "node_id": self.node_id,
                "address": "127.0.0.1",
                "port": 0,
                "capabilities": caps.to_dict(),
            }
        )

        def _hb_loop() -> None:
            while not self._stop_event.wait(self.heartbeat_interval):
                try:
                    self._send_json(
                        {
                            "type": "HEARTBEAT",
                            "node_id": self.node_id,
                            "lease_id": self._active_lease_id,
                        }
                    )
                except Exception:
                    break

        hb_thread = threading.Thread(target=_hb_loop, daemon=True)
        hb_thread.start()

        try:
            while not self._stop_event.is_set():
                try:
                    frame = self._transport.receive_frame(timeout=1.0)
                except TransportError as err:
                    if "timed out" in str(err).lower():
                        continue
                    break
                if frame.frame_type != FrameType.DATA:
                    continue
                msg = json.loads(frame.payload.decode("utf-8"))
                mtype = str(msg.get("type") or "")
                if mtype == "TASK_ASSIGN":
                    self._active_lease_id = msg.get("lease_id")
                    try:
                        res_msg = self._execute_assigned_task(msg)
                        self._send_json(res_msg)
                    finally:
                        self._active_lease_id = None
                elif mtype == "DRAIN":
                    break
        finally:
            self.stop()
