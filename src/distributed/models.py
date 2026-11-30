"""Data models for multi-node distributed workers, node capabilities, and execution leases."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import datetime
from enum import Enum
from typing import Any, Dict, List, Optional
import uuid


class NodeStatus(str, Enum):
    """Operational status of a registered worker node."""

    ONLINE = "ONLINE"
    BUSY = "BUSY"
    DRAINING = "DRAINING"
    OFFLINE = "OFFLINE"


@dataclass(frozen=True)
class NodeCapability:
    """Hardware, OS, and runtime capabilities declared by a worker node."""

    cpu_cores: int = 4
    ram_mb: int = 8192
    gpu_available: bool = False
    gpu_model: Optional[str] = None
    os_platform: str = "windows"  # "windows", "linux", "darwin"
    runtimes: List[str] = field(default_factory=lambda: ["python3.11"])

    def satisfies(self, required: Dict[str, Any]) -> bool:
        """Evaluates whether this node meets or exceeds required task constraints."""
        if "min_cpu_cores" in required and self.cpu_cores < required["min_cpu_cores"]:
            return False
        if "min_ram_mb" in required and self.ram_mb < required["min_ram_mb"]:
            return False
        if required.get("gpu_required", False) and not self.gpu_available:
            return False
        if "os_platform" in required and self.os_platform.lower() != required["os_platform"].lower():
            return False
        if "required_runtime" in required:
            req_rt = required["required_runtime"].lower()
            if not any(req_rt in rt.lower() for rt in self.runtimes):
                return False
        return True

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class WorkerNode:
    """A registered worker node in the distributed AEO execution network."""

    node_id: str
    address: str
    port: int
    status: NodeStatus = NodeStatus.ONLINE
    capabilities: NodeCapability = field(default_factory=NodeCapability)
    last_heartbeat: str = field(default_factory=lambda: datetime.datetime.now(datetime.timezone.utc).isoformat())
    active_task_id: Optional[str] = None
    lease_expires_at: Optional[str] = None

    def is_healthy(self, max_missed_seconds: float = 30.0) -> bool:
        """Determines if the node has reported a recent heartbeat."""
        try:
            last = datetime.datetime.fromisoformat(self.last_heartbeat)
            now = datetime.datetime.now(datetime.timezone.utc)
            return (now - last).total_seconds() <= max_missed_seconds
        except Exception:
            return False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "node_id": self.node_id,
            "address": self.address,
            "port": self.port,
            "status": self.status.value,
            "capabilities": self.capabilities.to_dict(),
            "last_heartbeat": self.last_heartbeat,
            "active_task_id": self.active_task_id,
            "lease_expires_at": self.lease_expires_at,
        }


@dataclass(frozen=True)
class TaskLease:
    """A time-bounded execution lease granted to a worker node for a specific task."""

    lease_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    task_id: str = ""
    node_id: str = ""
    duration_seconds: int = 60
    granted_at: str = field(default_factory=lambda: datetime.datetime.now(datetime.timezone.utc).isoformat())
    expires_at: str = ""

    def __post_init__(self):
        if not self.expires_at:
            grant = datetime.datetime.fromisoformat(self.granted_at)
            exp = grant + datetime.timedelta(seconds=self.duration_seconds)
            object.__setattr__(self, "expires_at", exp.isoformat())

    @property
    def is_expired(self) -> bool:
        try:
            exp = datetime.datetime.fromisoformat(self.expires_at)
            now = datetime.datetime.now(datetime.timezone.utc)
            return now > exp
        except Exception:
            return True

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
