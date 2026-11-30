"""Resource and configuration admission gate for multi-node distributed execution."""

from __future__ import annotations

from dataclasses import dataclass, field
import ctypes
import logging
import os
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)


class DistributedExecutionRequiredError(RuntimeError):
    """Raised when --require-distributed is set but distributed admission checks fail."""


@dataclass(frozen=True)
class DistributedGateDecision:
    """Evaluated admission status for enabling multi-node distributed worker dispatch."""

    enabled: bool
    reason: str
    backend_type: str = "sqlite"
    free_ram_mb: int = 0
    cpu_count: int = 1
    details: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "enabled": self.enabled,
            "reason": self.reason,
            "backend_type": self.backend_type,
            "free_ram_mb": self.free_ram_mb,
            "cpu_count": self.cpu_count,
            "details": dict(self.details),
        }


def query_available_ram_mb() -> int:
    """Queries available physical RAM in MiB without external dependencies."""
    if os.name == "nt":
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        try:
            mem = MEMORYSTATUSEX()
            mem.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
                return int(mem.ullAvailPhys // (1024 * 1024))
        except Exception:
            return 0
    else:
        try:
            with open("/proc/meminfo", "r", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("MemAvailable:"):
                        kb = int(line.split()[1])
                        return kb // 1024
        except OSError:
            pass
    return 0


def _check_mtls_certs(
    ca_cert_path: Optional[str] = None,
    server_cert_path: Optional[str] = None,
    server_key_path: Optional[str] = None,
) -> tuple[bool, str]:
    ca = ca_cert_path or os.environ.get("AEO_MTLS_CA_CERT", "").strip()
    cert = server_cert_path or os.environ.get("AEO_MTLS_SERVER_CERT", "").strip()
    key = server_key_path or os.environ.get("AEO_MTLS_SERVER_KEY", "").strip()
    if not (ca and cert and key):
        return (
            False,
            "mTLS CA/server certificate paths not configured (set AEO_MTLS_CA_CERT, AEO_MTLS_SERVER_CERT, AEO_MTLS_SERVER_KEY).",
        )
    missing = [p for p in (ca, cert, key) if not os.path.isfile(p)]
    if missing:
        return (False, f"mTLS certificate file(s) missing on disk: {', '.join(missing)}")
    return (True, "mTLS CA and server certificates verified.")


def evaluate_distributed_readiness(
    db_backend: Any | None = None,
    min_free_ram_mb: Optional[int] = None,
    online_nodes_count: int = 0,
    require_mtls: bool = False,
    ca_cert_path: Optional[str] = None,
    server_cert_path: Optional[str] = None,
    server_key_path: Optional[str] = None,
) -> DistributedGateDecision:
    """Allows distributed workers strictly when explicitly opted in AND host/DB resources qualify."""
    opt_in = os.environ.get("AEO_DISTRIBUTED_ENABLED", "false").strip().lower() in ("1", "true", "yes")
    raw_backend = str(getattr(db_backend, "backend_name", "") or type(db_backend).__name__ or "sqlite").lower()
    if "postgres" in raw_backend:
        backend_name = "postgres"
    elif "sqlite" in raw_backend:
        backend_name = "sqlite"
    else:
        backend_name = raw_backend
    is_postgres = backend_name == "postgres"
    free_ram = query_available_ram_mb()
    cpu_cnt = os.cpu_count() or 1
    req_ram = min_free_ram_mb if min_free_ram_mb is not None else int(os.environ.get("AEO_MIN_NODE_FREE_RAM_MB", "1024"))

    if not opt_in:
        return DistributedGateDecision(
            enabled=False,
            reason="Disabled by default (AEO_DISTRIBUTED_ENABLED != true); running local single-node mode.",
            backend_type=backend_name,
            free_ram_mb=free_ram,
            cpu_count=cpu_cnt,
            details={"opt_in": False, "is_postgres": is_postgres, "online_nodes": online_nodes_count},
        )

    if not is_postgres:
        return DistributedGateDecision(
            enabled=False,
            reason="PostgreSQL backend is required for multi-node distributed task leases.",
            backend_type=backend_name,
            free_ram_mb=free_ram,
            cpu_count=cpu_cnt,
            details={"opt_in": True, "is_postgres": False},
        )

    if free_ram > 0 and free_ram < req_ram:
        return DistributedGateDecision(
            enabled=False,
            reason=f"Insufficient free host RAM ({free_ram} MiB < {req_ram} MiB required).",
            backend_type=backend_name,
            free_ram_mb=free_ram,
            cpu_count=cpu_cnt,
            details={"opt_in": True, "required_ram_mb": req_ram},
        )

    if cpu_cnt < 2:
        return DistributedGateDecision(
            enabled=False,
            reason="Multi-node worker coordination requires >= 2 CPU cores.",
            backend_type=backend_name,
            free_ram_mb=free_ram,
            cpu_count=cpu_cnt,
        )

    if require_mtls:
        mtls_ok, mtls_msg = _check_mtls_certs(ca_cert_path, server_cert_path, server_key_path)
        if not mtls_ok:
            return DistributedGateDecision(
                enabled=False,
                reason=mtls_msg,
                backend_type=backend_name,
                free_ram_mb=free_ram,
                cpu_count=cpu_cnt,
                details={"mtls_valid": False, "online_nodes": online_nodes_count},
            )

    if online_nodes_count <= 0:
        return DistributedGateDecision(
            enabled=False,
            reason="No online distributed worker nodes registered yet; keeping local execution.",
            backend_type=backend_name,
            free_ram_mb=free_ram,
            cpu_count=cpu_cnt,
            details={"online_nodes": 0},
        )

    return DistributedGateDecision(
        enabled=True,
        reason="Distributed execution gates passed cleanly.",
        backend_type=backend_name,
        free_ram_mb=free_ram,
        cpu_count=cpu_cnt,
        details={"online_nodes": online_nodes_count, "required_ram_mb": req_ram},
    )


class DistributedExecutionGate:
    """Evaluates and enforces admission checks for multi-node distributed dispatch."""

    def __init__(
        self,
        db_backend: Any | None = None,
        node_registry: Any | None = None,
        min_free_ram_mb: Optional[int] = None,
        require_mtls: bool = False,
        ca_cert_path: Optional[str] = None,
        server_cert_path: Optional[str] = None,
        server_key_path: Optional[str] = None,
    ) -> None:
        self.db_backend = db_backend
        self.node_registry = node_registry
        self.min_free_ram_mb = min_free_ram_mb
        self.require_mtls = require_mtls
        self.ca_cert_path = ca_cert_path
        self.server_cert_path = server_cert_path
        self.server_key_path = server_key_path

    def evaluate(self, require_distributed: bool = False) -> DistributedGateDecision:
        online_cnt = 0
        if self.node_registry is not None:
            try:
                from src.distributed.models import NodeStatus

                online_cnt = len(self.node_registry.list_nodes(status=NodeStatus.ONLINE))
            except Exception:
                online_cnt = 0
        decision = evaluate_distributed_readiness(
            db_backend=self.db_backend,
            min_free_ram_mb=self.min_free_ram_mb,
            online_nodes_count=online_cnt,
            require_mtls=self.require_mtls,
            ca_cert_path=self.ca_cert_path,
            server_cert_path=self.server_cert_path,
            server_key_path=self.server_key_path,
        )
        if not decision.enabled:
            logger.info("DISTRIBUTED_BYPASSED: %s", decision.reason)
            if require_distributed:
                raise DistributedExecutionRequiredError(
                    f"Distributed execution explicitly required (--require-distributed), "
                    f"but admission gate failed: {decision.reason}"
                )
        return decision
