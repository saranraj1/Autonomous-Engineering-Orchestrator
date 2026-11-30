"""Unified Tiered Execution Isolation Matrix & Policy Router."""

from __future__ import annotations

import enum
import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from src.policies.docker_sandbox import (
    ContainerSandboxRunner,
    EnterpriseContainerSandbox,
    probe_docker_daemon,
)
from src.policies.provisioning_preflight import HostPrerequisiteAuditor
from src.policies.qemu_vm_runner import QemuWhpxVmRunner, probe_qemu_prerequisites
from src.policies.worker_pool_bridge import ExecutionMode, WorkerPoolExecutionBridge


class IsolationTier(str, enum.Enum):
    """Ordered execution isolation tiers available to AEO."""

    ENTERPRISE_CONTAINER_SANDBOX = "enterprise_container_sandbox"
    DOCKER_CONTAINER = "docker_container"
    WINDOWS_MULTI_SID_POOL = "windows_multi_sid_pool"
    QEMU_WHPX_VM = "qemu_whpx_vm"
    WORKTREE_LOCAL = "worktree_local"


class IsolationTierUnavailableError(RuntimeError):
    """Raised when an explicitly selected isolation tier cannot satisfy its host prerequisites."""


@dataclass(frozen=True)
class IsolationSelection:
    """Resolved execution isolation tier, readiness metadata, and runner instance."""

    tier: IsolationTier
    reason: str
    runner: Any | None = None
    readiness: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "tier": self.tier.value,
            "reason": self.reason,
            "readiness": dict(self.readiness),
        }


class IsolationTierRouter:
    """Evaluates host isolation capabilities and selects the strongest compliant tier without silent fallback."""

    def __init__(
        self,
        repo_root: Optional[str] = None,
        state_dir: Optional[str] = None,
        worker_bridge: Optional[WorkerPoolExecutionBridge] = None,
    ) -> None:
        self.repo_root = os.path.abspath(repo_root or os.getcwd())
        self.state_dir = state_dir
        self._worker_bridge = worker_bridge
        self._auditor = HostPrerequisiteAuditor()

    def _check_multi_sid_pool(self) -> tuple[bool, str]:
        if os.name != "nt":
            return (False, "Windows Multi-SID Pool is only supported on Windows NTFS hosts.")
        bridge = self._worker_bridge
        if bridge is None:
            try:
                bridge = WorkerPoolExecutionBridge(repo_root=self.repo_root, state_dir=self.state_dir)
            except Exception as exc:
                return (False, f"Worker pool bridge unavailable: {exc}")
        if bridge.mode != ExecutionMode.OPTION_B_BOUNDED_POOL:
            return (
                False,
                "Windows Multi-SID worker pool (aeo-worker-01..03) not provisioned yet; run scripts/provision_windows_worker_pool.ps1 as Administrator.",
            )
        if not self._auditor.check_is_ntfs(self.repo_root):
            return (False, "Workspace volume is not NTFS; ACL confinement unavailable.")
        sev_status, _ = self._auditor.query_seclogon_status()
        if str(sev_status).upper() not in ("RUNNING", "MANUAL", "DEMAND_START"):
            return (False, f"Secondary Logon service (seclogon) state '{sev_status}' prevents SID switching.")
        return (True, "Windows Multi-SID bounded worker pool (aeo-worker-01..03) verified.")

    def get_readiness_matrix(self) -> Dict[str, Dict[str, Any]]:
        """Returns live prerequisite readiness for all 5 isolation tiers."""
        docker_status = probe_docker_daemon(timeout_seconds=1.5)
        ent_opt_in = os.environ.get("AEO_ENTERPRISE_SANDBOX_ENABLED", "false").strip().lower() in ("1", "true", "yes")
        qemu_prereq = probe_qemu_prerequisites(timeout_seconds=1.5)
        qemu_opt_in = os.environ.get("AEO_QEMU_VM_ENABLED", "false").strip().lower() in ("1", "true", "yes")
        sid_ok, sid_reason = self._check_multi_sid_pool()

        ent_ok = bool(ent_opt_in and docker_status.available)
        ent_reason = (
            docker_status.detail
            if ent_ok
            else (
                "Set AEO_ENTERPRISE_SANDBOX_ENABLED=true with healthy Docker daemon."
                if not ent_opt_in
                else docker_status.detail
            )
        )

        qemu_ok = bool(qemu_opt_in and qemu_prereq.available)
        qemu_reason = (
            qemu_prereq.detail
            if qemu_prereq.available and qemu_opt_in
            else (
                "Set AEO_QEMU_VM_ENABLED=true once QEMU + WHPX + signed backing qcow2 are ready."
                if qemu_prereq.available and not qemu_opt_in
                else qemu_prereq.detail
            )
        )

        return {
            IsolationTier.ENTERPRISE_CONTAINER_SANDBOX.value: {
                "available": ent_ok,
                "detail": ent_reason,
                "security_profile": "read-only rootfs, seccomp, non-root, --network=none, egress allowlist",
            },
            IsolationTier.DOCKER_CONTAINER.value: {
                "available": docker_status.available,
                "detail": docker_status.detail,
                "security_profile": "rootless OCI container, --cap-drop=ALL, --network=none",
            },
            IsolationTier.WINDOWS_MULTI_SID_POOL.value: {
                "available": sid_ok,
                "detail": sid_reason,
                "security_profile": "NTFS deny-ACL + Windows Job Object + per-worker SID",
            },
            IsolationTier.QEMU_WHPX_VM.value: {
                "available": qemu_ok,
                "detail": qemu_reason,
                "security_profile": "WHPX hardware VM, CoW qcow2 overlay, -nic none",
            },
            IsolationTier.WORKTREE_LOCAL.value: {
                "available": True,
                "detail": "Always available baseline isolated Git worktree confinement.",
                "security_profile": "Git worktree + canonical path & command allowlist confinement",
            },
        }

    def select_tier(self, requested_mode: Optional[str] = "auto") -> IsolationSelection:
        """Selects requested isolation tier (failing closed if unavailable) or auto-selects best ready tier."""
        mode = (requested_mode or "auto").strip().lower()
        matrix = self.get_readiness_matrix()

        if mode != "auto":
            try:
                tier = IsolationTier(mode)
            except ValueError:
                raise IsolationTierUnavailableError(f"Unknown execution isolation tier '{requested_mode}'.")
            entry = matrix[tier.value]
            if not entry["available"]:
                raise IsolationTierUnavailableError(
                    f"Requested isolation tier '{tier.value}' failed prerequisites: {entry['detail']}"
                )
            return IsolationSelection(
                tier=tier,
                reason=entry["detail"],
                runner=self._build_runner(tier),
                readiness=matrix,
            )

        priority_order: List[IsolationTier] = [
            IsolationTier.ENTERPRISE_CONTAINER_SANDBOX,
            IsolationTier.DOCKER_CONTAINER,
            IsolationTier.WINDOWS_MULTI_SID_POOL,
            IsolationTier.QEMU_WHPX_VM,
            IsolationTier.WORKTREE_LOCAL,
        ]
        for tier in priority_order:
            if matrix[tier.value]["available"]:
                return IsolationSelection(
                    tier=tier,
                    reason=matrix[tier.value]["detail"],
                    runner=self._build_runner(tier),
                    readiness=matrix,
                )

        return IsolationSelection(
            tier=IsolationTier.WORKTREE_LOCAL,
            reason="Default Git worktree confinement.",
            runner=None,
            readiness=matrix,
        )

    def _build_runner(self, tier: IsolationTier) -> Any | None:
        if tier == IsolationTier.ENTERPRISE_CONTAINER_SANDBOX:
            seccomp = os.environ.get("AEO_SECCOMP_PROFILE", "").strip() or None
            egress_raw = os.environ.get("AEO_EGRESS_ALLOWLIST", "").strip()
            egress = tuple(x.strip() for x in egress_raw.split(",") if x.strip()) if egress_raw else ()
            return EnterpriseContainerSandbox(seccomp_profile=seccomp, egress_allowlist=egress)
        if tier == IsolationTier.DOCKER_CONTAINER:
            return ContainerSandboxRunner()
        if tier == IsolationTier.QEMU_WHPX_VM:
            return QemuWhpxVmRunner()
        return None
