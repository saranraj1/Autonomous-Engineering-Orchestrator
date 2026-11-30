"""Distributed Task Dispatcher routing tasks to eligible cluster nodes and managing failovers."""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple

from src.distributed.lease_manager import LeaseManager
from src.distributed.models import NodeStatus, TaskLease, WorkerNode
from src.distributed.node_registry import NodeRegistry
from src.tasks.models import Task, TaskStatus

logger = logging.getLogger(__name__)


class NoEligibleWorkerNodeError(Exception):
    """Raised when no worker node satisfies the task's required hardware/software constraints."""


class DistributedTaskDispatcher:
    """Dispatches tasks across multi-node worker clusters with capability matching and lease protection."""

    def __init__(
        self,
        node_registry: Optional[NodeRegistry] = None,
        lease_manager: Optional[LeaseManager] = None,
        lease_duration_seconds: int = 60,
    ):
        self.node_registry = node_registry or NodeRegistry()
        self.lease_manager = lease_manager or LeaseManager(default_duration_seconds=lease_duration_seconds)

    def dispatch_task(
        self,
        task: Task,
        required_capabilities: Optional[Dict[str, Any]] = None,
    ) -> Tuple[WorkerNode, TaskLease]:
        """Selects an optimal online worker node, grants an execution lease, and marks node BUSY."""
        reqs = dict(required_capabilities or {})
        # If task metadata specifies requirements, merge them
        if task.metadata:
            if "min_ram_mb" in task.metadata:
                reqs["min_ram_mb"] = task.metadata["min_ram_mb"]
            if "gpu_required" in task.metadata:
                reqs["gpu_required"] = task.metadata["gpu_required"]
            if "os_platform" in task.metadata:
                reqs["os_platform"] = task.metadata["os_platform"]

        eligible = self.node_registry.find_eligible_nodes(reqs, only_healthy=True)
        if not eligible:
            raise NoEligibleWorkerNodeError(
                f"No healthy online worker node satisfies requirements {reqs} for task '{task.id}'."
            )

        # Load-balancing heuristic: Select node with lowest current activity / highest RAM
        selected_node = sorted(eligible, key=lambda n: n.capabilities.ram_mb, reverse=True)[0]

        # Grant execution lease
        lease = self.lease_manager.grant_lease(task_id=task.id, node_id=selected_node.node_id)

        # Mark node BUSY with active task
        self.node_registry.update_status(
            node_id=selected_node.node_id,
            status=NodeStatus.BUSY,
            active_task_id=task.id,
        )

        logger.info(
            "Dispatched task '%s' to worker node '%s' (Lease: %s, Expires: %s)",
            task.id,
            selected_node.node_id,
            lease.lease_id,
            lease.expires_at,
        )

        return selected_node, lease

    def complete_task(self, task_id: str, lease_id: str) -> None:
        """Concludes task execution, releases lease, and restores node to ONLINE status."""
        lease = self.lease_manager.get_lease_for_task(task_id)
        if lease:
            self.lease_manager.release_lease(lease_id)
            self.node_registry.update_status(node_id=lease.node_id, status=NodeStatus.ONLINE, active_task_id=None)

    def handle_failovers(self) -> List[TaskLease]:
        """Checks for expired leases, evicts failed workers, and returns orphan tasks needing re-queue."""
        expired_leases = self.lease_manager.check_and_reap_expired_leases()
        for lease in expired_leases:
            logger.warning(
                "Task '%s' lease expired on node '%s'. Triggering automatic failover.",
                lease.task_id,
                lease.node_id,
            )
            # Mark the unresponsive node as OFFLINE
            self.node_registry.update_status(node_id=lease.node_id, status=NodeStatus.OFFLINE, active_task_id=None)

        return expired_leases
