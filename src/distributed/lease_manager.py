"""Execution lease manager granting and tracking time-bounded task leases across worker nodes."""

from __future__ import annotations

import datetime
import threading
from typing import Dict, List, Optional

from src.distributed.models import TaskLease


class LeaseError(Exception):
    """Base exception for lease operations."""


class LeaseExpiredError(LeaseError):
    """Raised when an operation is attempted on an expired lease."""


class LeaseManager:
    """Manages lease allocation, renewals, and automatic task eviction on worker failure."""

    def __init__(self, default_duration_seconds: int = 60):
        self.default_duration_seconds = default_duration_seconds
        self._leases_by_task: Dict[str, TaskLease] = {}
        self._leases_by_id: Dict[str, TaskLease] = {}
        self._lock = threading.RLock()

    def grant_lease(self, task_id: str, node_id: str, duration_seconds: Optional[int] = None) -> TaskLease:
        """Issues a new execution lease for a task to a designated node."""
        dur = duration_seconds or self.default_duration_seconds
        with self._lock:
            # If an existing non-expired lease exists for this task, fail-closed
            existing = self._leases_by_task.get(task_id)
            if existing and not existing.is_expired:
                raise LeaseError(f"Task '{task_id}' already has an active lease ({existing.lease_id}) with node '{existing.node_id}'.")

            lease = TaskLease(task_id=task_id, node_id=node_id, duration_seconds=dur)
            self._leases_by_task[task_id] = lease
            self._leases_by_id[lease.lease_id] = lease
            return lease

    def renew_lease(self, lease_id: str, extension_seconds: Optional[int] = None) -> TaskLease:
        """Renews an active lease, extending its expiration time."""
        ext = extension_seconds or self.default_duration_seconds
        with self._lock:
            lease = self._leases_by_id.get(lease_id)
            if not lease:
                raise LeaseError(f"Lease '{lease_id}' not found.")
            if lease.is_expired:
                raise LeaseExpiredError(f"Cannot renew expired lease '{lease_id}'.")

            now = datetime.datetime.now(datetime.timezone.utc)
            new_exp = now + datetime.timedelta(seconds=ext)

            renewed = TaskLease(
                lease_id=lease.lease_id,
                task_id=lease.task_id,
                node_id=lease.node_id,
                duration_seconds=ext,
                granted_at=lease.granted_at,
                expires_at=new_exp.isoformat(),
            )
            self._leases_by_id[lease_id] = renewed
            self._leases_by_task[renewed.task_id] = renewed
            return renewed

    def release_lease(self, lease_id: str) -> None:
        """Explicitly releases a lease upon successful task completion."""
        with self._lock:
            lease = self._leases_by_id.pop(lease_id, None)
            if lease and lease.task_id in self._leases_by_task:
                if self._leases_by_task[lease.task_id].lease_id == lease_id:
                    del self._leases_by_task[lease.task_id]

    def get_lease_for_task(self, task_id: str) -> Optional[TaskLease]:
        with self._lock:
            return self._leases_by_task.get(task_id)

    def list_leases(self) -> List[TaskLease]:
        with self._lock:
            return list(self._leases_by_id.values())

    def check_and_reap_expired_leases(self) -> List[TaskLease]:
        """Identifies and removes all expired leases. Returns evicted leases for task failover."""
        evicted: List[TaskLease] = []
        with self._lock:
            task_ids_to_remove = []
            for task_id, lease in self._leases_by_task.items():
                if lease.is_expired:
                    evicted.append(lease)
                    task_ids_to_remove.append(task_id)

            for tid in task_ids_to_remove:
                l = self._leases_by_task.pop(tid, None)
                if l:
                    self._leases_by_id.pop(l.lease_id, None)

        return evicted
