"""Comprehensive tests for Sprint 5: Multi-Node Distributed Worker Network over mTLS."""

import ssl
import time
from pathlib import Path
import pytest

from src.bridge.protocol import (
    BridgeFrame,
    FrameType,
    decode_frame,
    encode_frame,
)
from src.bridge.transport import TransportError
from src.distributed.crypto import generate_mtls_test_certs
from src.distributed.dispatcher import DistributedTaskDispatcher, NoEligibleWorkerNodeError
from src.distributed.lease_manager import LeaseError, LeaseExpiredError, LeaseManager
from src.distributed.models import NodeCapability, NodeStatus, TaskLease, WorkerNode
from src.distributed.mtls_transport import (
    MTLSClient,
    MTLSServer,
    create_client_ssl_context,
    create_server_ssl_context,
)
from src.distributed.node_registry import NodeRegistry
from src.tasks.models import Task, TaskPriority, TaskStatus


class TestNodeCapabilitiesAndRegistry:
    """Verifies node capability filtering, health checks, and cluster registry."""

    def test_node_capability_matching(self):
        cap = NodeCapability(
            cpu_cores=8,
            ram_mb=16384,
            gpu_available=True,
            gpu_model="NVIDIA RTX 4090",
            os_platform="windows",
            runtimes=["python3.11", "docker"],
        )

        # Satisfies lower or equal constraints
        assert cap.satisfies({"min_cpu_cores": 4, "min_ram_mb": 8192}) is True
        assert cap.satisfies({"gpu_required": True}) is True
        assert cap.satisfies({"os_platform": "windows", "required_runtime": "python3.11"}) is True

        # Fails higher constraints
        assert cap.satisfies({"min_cpu_cores": 16}) is False
        assert cap.satisfies({"os_platform": "linux"}) is False
        assert cap.satisfies({"required_runtime": "node20"}) is False

    def test_node_registry_lifecycle(self):
        reg = NodeRegistry()
        node = WorkerNode(
            node_id="worker-node-1",
            address="127.0.0.1",
            port=9001,
            capabilities=NodeCapability(cpu_cores=16, ram_mb=32768, gpu_available=True),
        )

        reg.register_node(node)
        assert reg.get_node("worker-node-1") is not None
        assert len(reg.list_nodes()) == 1

        # Heartbeat update
        assert reg.record_heartbeat("worker-node-1") is True
        assert reg.record_heartbeat("non-existent-node") is False

        # Status update
        reg.update_status("worker-node-1", NodeStatus.BUSY, active_task_id="T-01")
        assert reg.get_node("worker-node-1").status == NodeStatus.BUSY

        # Query eligible nodes
        eligible = reg.find_eligible_nodes({"min_cpu_cores": 8})
        # Node is BUSY, so not currently eligible
        assert len(eligible) == 0

        # Mark ONLINE
        reg.update_status("worker-node-1", NodeStatus.ONLINE, active_task_id=None)
        eligible = reg.find_eligible_nodes({"min_cpu_cores": 8})
        assert len(eligible) == 1


class TestLeaseManager:
    """Verifies time-bounded execution leases, renewals, and expiration failovers."""

    def test_grant_lease_and_prevent_double_leasing(self):
        mgr = LeaseManager(default_duration_seconds=60)
        lease1 = mgr.grant_lease(task_id="T-TASK-1", node_id="worker-1")
        assert lease1.task_id == "T-TASK-1"
        assert lease1.node_id == "worker-1"
        assert lease1.is_expired is False

        # Attempting to grant another lease for the same active task must fail-closed
        with pytest.raises(LeaseError):
            mgr.grant_lease(task_id="T-TASK-1", node_id="worker-2")

    def test_renew_lease(self):
        mgr = LeaseManager(default_duration_seconds=60)
        lease = mgr.grant_lease(task_id="T-TASK-2", node_id="worker-1")

        renewed = mgr.renew_lease(lease.lease_id, extension_seconds=120)
        assert renewed.lease_id == lease.lease_id
        assert renewed.duration_seconds == 120

    def test_reap_expired_leases(self):
        # Create lease with 0-second duration for instantaneous expiration
        mgr = LeaseManager(default_duration_seconds=0)
        lease = mgr.grant_lease(task_id="T-EXPIRE", node_id="worker-1")

        time.sleep(0.01)
        assert lease.is_expired is True

        evicted = mgr.check_and_reap_expired_leases()
        assert len(evicted) == 1
        assert evicted[0].task_id == "T-EXPIRE"
        assert mgr.get_lease_for_task("T-EXPIRE") is None


class TestDistributedTaskDispatcher:
    """Verifies capability-based node matching and automatic failover."""

    def test_dispatch_and_complete_task(self):
        reg = NodeRegistry()
        node_standard = WorkerNode(
            node_id="standard-1",
            address="127.0.0.1",
            port=9001,
            capabilities=NodeCapability(cpu_cores=4, ram_mb=8192, gpu_available=False),
        )
        node_gpu = WorkerNode(
            node_id="gpu-1",
            address="127.0.0.1",
            port=9002,
            capabilities=NodeCapability(cpu_cores=16, ram_mb=32768, gpu_available=True),
        )
        reg.register_node(node_standard)
        reg.register_node(node_gpu)

        dispatcher = DistributedTaskDispatcher(node_registry=reg)

        # Task requiring GPU
        gpu_task = Task(
            id="T-ML-TRAIN",
            project_id="P-1",
            graph_version=1,
            title="Train model checkpoint",
            description="Run training step",
            status=TaskStatus.READY,
            priority=TaskPriority.HIGH,
            metadata={"gpu_required": True},
        )

        selected, lease = dispatcher.dispatch_task(gpu_task)
        assert selected.node_id == "gpu-1"
        assert selected.status == NodeStatus.BUSY
        assert lease.task_id == "T-ML-TRAIN"

        # Complete task
        dispatcher.complete_task(gpu_task.id, lease.lease_id)
        assert reg.get_node("gpu-1").status == NodeStatus.ONLINE

    def test_dispatch_fails_when_no_eligible_node(self):
        reg = NodeRegistry()
        reg.register_node(WorkerNode("weak-1", "127.0.0.1", 9001, capabilities=NodeCapability(cpu_cores=2, ram_mb=2048)))
        dispatcher = DistributedTaskDispatcher(node_registry=reg)

        heavy_task = Task(
            id="T-HEAVY",
            project_id="P-1",
            graph_version=1,
            title="Heavy simulation",
            description="High RAM",
            status=TaskStatus.READY,
            priority=TaskPriority.HIGH,
            metadata={"min_ram_mb": 16384},
        )

        with pytest.raises(NoEligibleWorkerNodeError):
            dispatcher.dispatch_task(heavy_task)

    def test_handle_failover_on_expired_lease(self):
        reg = NodeRegistry()
        node = WorkerNode("worker-failover", "127.0.0.1", 9001)
        reg.register_node(node)

        # Dispatcher with 0s lease duration for instant expiry
        dispatcher = DistributedTaskDispatcher(node_registry=reg, lease_duration_seconds=0)

        task = Task(id="T-FAIL", project_id="P-1", graph_version=1, title="Failing task", description="desc", status=TaskStatus.READY, priority=TaskPriority.MEDIUM)
        selected, lease = dispatcher.dispatch_task(task)
        assert selected.status == NodeStatus.BUSY

        time.sleep(0.01)

        # Handle failovers
        expired = dispatcher.handle_failovers()
        assert len(expired) == 1
        assert expired[0].task_id == "T-FAIL"
        # Node must be marked OFFLINE
        assert reg.get_node("worker-failover").status == NodeStatus.OFFLINE


class TestMTLSSocketCommunication:
    """Verifies genuine mutual TLS 1.3 socket handshake and 24-byte wire framing over loopback."""

    @pytest.fixture(scope="module")
    def mtls_certs(self, tmp_path_factory):
        cert_dir = tmp_path_factory.mktemp("mtls_certs")
        return generate_mtls_test_certs(cert_dir)

    def test_mtls_bidirectional_frame_exchange(self, mtls_certs):
        ca_crt, srv_crt, srv_key, cli_crt, cli_key = mtls_certs

        server_ctx = create_server_ssl_context(ca_crt, srv_crt, srv_key)
        client_ctx = create_client_ssl_context(ca_crt, cli_crt, cli_key)

        received_frames = []

        def server_handler(transport, tls_sock):
            try:
                frame = transport.receive_frame(timeout=3.0)
                if frame:
                    received_frames.append(frame)
                    # Respond with ACK
                    ack_frame = BridgeFrame(
                        frame_type=FrameType.ACK,
                        stream_id=frame.stream_id,
                        sequence_number=frame.sequence_number,
                        payload=b'{"status": "ACK_SUCCESS"}',
                    )
                    transport.send_frame(ack_frame)
            finally:
                transport.close()

        # Start mTLS Server on ephemeral loopback port
        server = MTLSServer(
            host="127.0.0.1",
            port=0,
            ssl_context=server_ctx,
            on_client_connected=server_handler,
        )
        server.start()
        bound_port = server.bound_port

        try:
            # Connect mTLS Client
            client = MTLSClient(
                host="127.0.0.1",
                port=bound_port,
                ssl_context=client_ctx,
                server_hostname="127.0.0.1",
            )
            transport = client.connect(timeout=3.0)

            # Send DATA Frame across mTLS
            data_frame = BridgeFrame(
                frame_type=FrameType.DATA,
                stream_id=101,
                sequence_number=1,
                payload=b'{"task_id": "T-REMOTE-01", "action": "EXECUTE"}',
            )
            transport.send_frame(data_frame)

            # Receive ACK
            reply = transport.receive_frame(timeout=3.0)
            assert reply is not None
            assert reply.frame_type == FrameType.ACK
            assert reply.stream_id == 101
            assert b"ACK_SUCCESS" in reply.payload

            # Verify server received the authentic frame
            time.sleep(0.05)
            assert len(received_frames) == 1
            assert received_frames[0].stream_id == 101
            assert received_frames[0].payload == data_frame.payload

            client.close()
        finally:
            server.stop()

    def test_unauthenticated_client_rejected(self, mtls_certs):
        ca_crt, srv_crt, srv_key, _, _ = mtls_certs

        server_ctx = create_server_ssl_context(ca_crt, srv_crt, srv_key)
        server = MTLSServer(host="127.0.0.1", port=0, ssl_context=server_ctx)
        server.start()
        bound_port = server.bound_port

        try:
            # Client without certificate (or self-signed invalid cert)
            unauth_ctx = ssl.create_default_context(ssl.Purpose.SERVER_AUTH)
            unauth_ctx.check_hostname = False
            unauth_ctx.verify_mode = ssl.CERT_NONE

            client = MTLSClient(
                host="127.0.0.1",
                port=bound_port,
                ssl_context=unauth_ctx,
                server_hostname="127.0.0.1",
            )
            # Handshake must fail because server enforces ssl.CERT_REQUIRED
            with pytest.raises((ssl.SSLError, ConnectionResetError, OSError, TransportError)):
                client.connect(timeout=2.0)
                # If connect superficially succeeds, immediate frame write/read fails
                if client.transport:
                    client.transport.receive_frame(timeout=1.0)
        finally:
            server.stop()
