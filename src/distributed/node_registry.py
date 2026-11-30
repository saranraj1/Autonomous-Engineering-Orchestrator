"""Worker Node Registry managing distributed node registrations, capabilities, and heartbeats."""

from __future__ import annotations

import datetime
import threading
from typing import Any, Dict, List, Optional

from src.distributed.models import NodeCapability, NodeStatus, WorkerNode


class NodeRegistry:
    """Thread-safe registry for worker nodes in the distributed execution cluster."""

    def __init__(self):
        self._nodes: Dict[str, WorkerNode] = {}
        self._lock = threading.RLock()

    def register_node(self, node: WorkerNode) -> None:
        """Registers or updates a worker node in the cluster."""
        with self._lock:
            self._nodes[node.node_id] = node

    def get_node(self, node_id: str) -> Optional[WorkerNode]:
        """Retrieves a node by its unique ID."""
        with self._lock:
            return self._nodes.get(node_id)

    def record_heartbeat(self, node_id: str) -> bool:
        """Updates the last_heartbeat timestamp for a worker node."""
        with self._lock:
            node = self._nodes.get(node_id)
            if not node:
                return False
            node.last_heartbeat = datetime.datetime.now(datetime.timezone.utc).isoformat()
            if node.status == NodeStatus.OFFLINE:
                node.status = NodeStatus.ONLINE
            return True

    def update_status(self, node_id: str, status: NodeStatus, active_task_id: Optional[str] = None) -> bool:
        """Updates node operational status and currently assigned task."""
        with self._lock:
            node = self._nodes.get(node_id)
            if not node:
                return False
            node.status = status
            node.active_task_id = active_task_id
            return True

    def list_nodes(self, status: Optional[NodeStatus] = None) -> List[WorkerNode]:
        """Lists all registered nodes, optionally filtered by operational status."""
        with self._lock:
            if status is None:
                return list(self._nodes.values())
            return [n for n in self._nodes.values() if n.status == status]

    def find_eligible_nodes(
        self,
        requirements: Optional[Dict[str, Any]] = None,
        only_healthy: bool = True,
    ) -> List[WorkerNode]:
        """Discovers nodes that satisfy task constraints and are ready to execute work."""
        reqs = requirements or {}
        with self._lock:
            candidates: List[WorkerNode] = []
            for node in self._nodes.values():
                if node.status != NodeStatus.ONLINE:
                    continue
                if only_healthy and not node.is_healthy():
                    continue
                if node.capabilities.satisfies(reqs):
                    candidates.append(node)
            return candidates

    def reap_stale_nodes(self, max_missed_seconds: float = 30.0) -> List[str]:
        """Marks nodes missing heartbeats as OFFLINE. Returns list of reaped node IDs."""
        reaped: List[str] = []
        with self._lock:
            for node_id, node in self._nodes.items():
                if node.status != NodeStatus.OFFLINE and not node.is_healthy(max_missed_seconds=max_missed_seconds):
                    node.status = NodeStatus.OFFLINE
                    reaped.append(node_id)
        return reaped
