"""Lightweight rootless Docker/OCI Container Sandbox runner operating inside AEO Git worktrees."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import os
import re
import shlex
import shutil
import subprocess
import time
from typing import Any, Dict, List, Optional, Sequence

from src.diagnostics.redaction import SecretRedactor
from src.policies.confinement import canonicalize_path, is_command_permitted
from src.verification.models import VerificationCommandResult, VerificationStatus, utc_now_iso


DEFAULT_SANDBOX_IMAGE = "python:3.11-slim"


@dataclass(frozen=True)
class DockerSandboxStatus:
    """Host Docker daemon readiness snapshot."""

    available: bool
    docker_binary: str | None
    detail: str
    default_image: str = DEFAULT_SANDBOX_IMAGE

    def to_dict(self) -> Dict[str, Any]:
        return {
            "available": self.available,
            "docker_binary": self.docker_binary,
            "detail": self.detail,
            "default_image": self.default_image,
        }


def probe_docker_daemon(timeout_seconds: float = 3.0) -> DockerSandboxStatus:
    """Probes host Docker CLI & daemon availability safely without raising."""
    docker_bin = shutil.which("docker")
    if not docker_bin:
        return DockerSandboxStatus(
            available=False,
            docker_binary=None,
            detail="docker CLI binary not found on PATH.",
        )
    try:
        proc = subprocess.run(
            [docker_bin, "info", "--format", "{{.ServerVersion}}"],
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
        if proc.returncode == 0:
            ver = (proc.stdout or "").strip()
            return DockerSandboxStatus(
                available=True,
                docker_binary=docker_bin,
                detail=f"Docker daemon online (server {ver or 'unknown'}).",
            )
        err = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
        return DockerSandboxStatus(
            available=False,
            docker_binary=docker_bin,
            detail=SecretRedactor.redact(f"Docker daemon unreachable: {err[:180]}"),
        )
    except subprocess.TimeoutExpired:
        return DockerSandboxStatus(
            available=False,
            docker_binary=docker_bin,
            detail=f"Docker daemon probe timed out after {timeout_seconds:.1f}s (daemon starting or unreachable).",
        )
    except Exception as exc:
        return DockerSandboxStatus(
            available=False,
            docker_binary=docker_bin,
            detail=SecretRedactor.redact(str(exc)),
        )


def resolve_execution_sandbox_mode(
    configured_mode: str | None,
    docker_status: DockerSandboxStatus | None = None,
) -> tuple[str, str]:
    """Resolves requested sandbox mode ('worktree_local' | 'docker_container' | 'auto').

    Fails closed when 'docker_container' is explicitly requested and Docker daemon is unreachable.
    """
    mode = (configured_mode or "worktree_local").strip().lower()
    if mode not in ("worktree_local", "docker_container", "auto"):
        mode = "worktree_local"

    if mode == "worktree_local":
        return ("worktree_local", "Using isolated host Git worktree confinement.")

    st = docker_status or probe_docker_daemon()
    if st.available:
        return ("docker_container", st.detail)

    if mode == "docker_container":
        raise RuntimeError(
            f"Project execution_sandbox='docker_container' requires an active Docker daemon ({st.detail})."
        )
    return ("worktree_local", f"Auto sandbox fallback to host worktree_local ({st.detail}).")


class ContainerSandboxRunner:
    """Executes verified workspace commands inside ephemeral, resource-capped OCI containers."""

    def __init__(
        self,
        image: str = DEFAULT_SANDBOX_IMAGE,
        memory_limit: str = "2g",
        cpu_limit: str = "2",
        pids_limit: int = 128,
        network_mode: str = "none",
    ) -> None:
        clean_image = (image or DEFAULT_SANDBOX_IMAGE).strip()
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/@-]{0,254}", clean_image):
            raise ValueError(f"Invalid sandbox docker_image: '{clean_image}'.")
        norm_net = (network_mode or "none").strip().lower()
        if norm_net not in ("none", "bridge"):
            raise ValueError(f"Sandbox docker_network must be 'none' or 'bridge', got '{network_mode}'.")
        self.image = clean_image
        self.memory_limit = memory_limit
        self.cpu_limit = cpu_limit
        self.pids_limit = pids_limit
        self.network_mode = norm_net

    def build_docker_run_args(
        self,
        command_argv: Sequence[str],
        workspace_path: str,
        docker_binary: str = "docker",
    ) -> List[str]:
        """Constructs hardened `docker run` argument array mounting strictly workspace_path."""
        canon_ws = canonicalize_path(workspace_path)
        docker_mount = canon_ws.replace("\\", "/")
        args = [
            docker_binary,
            "run",
            "--rm",
            "--init",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            f"--memory={self.memory_limit}",
            f"--cpus={self.cpu_limit}",
            f"--pids-limit={self.pids_limit}",
            f"--network={self.network_mode}",
            "-v",
            f"{docker_mount}:/workspace",
            "-w",
            "/workspace",
            "-e",
            "PYTHONDONTWRITEBYTECODE=1",
            "-e",
            "PYTHONPATH=/workspace",
            self.image,
        ]
        args.extend(command_argv)
        return args

    async def execute_verification_command(
        self,
        command_str: str,
        workspace_boundary: str,
        allowed_commands: tuple[str, ...] = ("pytest", "python", "python -m pytest", "ruff", "black"),
        timeout_seconds: float = 60.0,
        max_output_bytes: int = 512 * 1024,
    ) -> VerificationCommandResult:
        """Executes a confined verification command inside an ephemeral Docker container."""
        start_t = time.time()
        start_iso = utc_now_iso()
        canon_ws = canonicalize_path(workspace_boundary)

        permitted, reason = is_command_permitted(
            command_str,
            allowed_commands=allowed_commands,
            workspace_boundary=canon_ws,
            working_directory=canon_ws,
        )
        if not permitted:
            return VerificationCommandResult(
                command=command_str,
                working_directory=canon_ws,
                start_time=start_iso,
                end_time=utc_now_iso(),
                duration_seconds=time.time() - start_t,
                exit_code=-1,
                stdout="",
                stderr=f"Command '{command_str}' rejected by sandbox confinement: {reason}",
                timed_out=False,
                status=VerificationStatus.BLOCKED,
                error_message=reason,
            )

        status = probe_docker_daemon()
        if not status.available or not status.docker_binary:
            return VerificationCommandResult(
                command=command_str,
                working_directory=canon_ws,
                start_time=start_iso,
                end_time=utc_now_iso(),
                duration_seconds=time.time() - start_t,
                exit_code=-1,
                stdout="",
                stderr=status.detail,
                timed_out=False,
                status=VerificationStatus.ERROR,
                error_message=status.detail,
            )

        posix_flag = os.name != "nt"
        argv = shlex.split(command_str, posix=posix_flag)
        if not argv:
            return VerificationCommandResult(
                command=command_str,
                working_directory=canon_ws,
                start_time=start_iso,
                end_time=utc_now_iso(),
                duration_seconds=0.0,
                exit_code=-1,
                stdout="",
                stderr="Empty verification command",
                timed_out=False,
                status=VerificationStatus.BLOCKED,
                error_message="Empty verification command",
            )

        if os.name == "nt":
            argv = [t.strip('"').strip("'") for t in argv]

        docker_argv = self.build_docker_run_args(argv, canon_ws, docker_binary=status.docker_binary)
        proc = None
        try:
            proc = await asyncio.create_subprocess_exec(
                *docker_argv,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=timeout_seconds)
                timed_out = False
            except asyncio.TimeoutError:
                timed_out = True
                if proc.pid:
                    proc.kill()
                stdout_b = b""
                stderr_b = f"Container command timed out after {timeout_seconds}s".encode("utf-8")

            stdout_str = SecretRedactor.redact(stdout_b.decode("utf-8", errors="replace")[:max_output_bytes])
            stderr_str = SecretRedactor.redact(stderr_b.decode("utf-8", errors="replace")[:max_output_bytes])
            code = proc.returncode if proc.returncode is not None else (-1 if timed_out else 0)
            vstat = (
                VerificationStatus.TIMEOUT
                if timed_out
                else (VerificationStatus.PASS if code == 0 else VerificationStatus.FAIL)
            )
            return VerificationCommandResult(
                command=command_str,
                working_directory=canon_ws,
                start_time=start_iso,
                end_time=utc_now_iso(),
                duration_seconds=time.time() - start_t,
                exit_code=code,
                stdout=stdout_str,
                stderr=stderr_str,
                timed_out=timed_out,
                status=vstat,
                error_message=stderr_str if vstat != VerificationStatus.PASS else None,
            )
        except Exception as err:
            err_msg = SecretRedactor.redact(str(err))
            return VerificationCommandResult(
                command=command_str,
                working_directory=canon_ws,
                start_time=start_iso,
                end_time=utc_now_iso(),
                duration_seconds=time.time() - start_t,
                exit_code=-1,
                stdout="",
                stderr=err_msg,
                timed_out=False,
                status=VerificationStatus.ERROR,
                error_message=err_msg,
            )


class EnterpriseContainerSandbox(ContainerSandboxRunner):
    """Commercial Tier-1 rootless OCI container sandbox with seccomp, read-only rootfs, and registry/egress controls."""

    def __init__(
        self,
        image: str = DEFAULT_SANDBOX_IMAGE,
        memory_limit: str = "2g",
        cpu_limit: str = "2",
        pids_limit: int = 128,
        network_mode: str = "none",
        seccomp_profile: str | None = None,
        read_only_rootfs: bool = True,
        egress_allowlist: tuple[str, ...] = (),
        registry_auth_config: str | None = None,
    ) -> None:
        super().__init__(
            image=image,
            memory_limit=memory_limit,
            cpu_limit=cpu_limit,
            pids_limit=pids_limit,
            network_mode=network_mode,
        )
        self.seccomp_profile = seccomp_profile
        self.read_only_rootfs = read_only_rootfs
        self.egress_allowlist = tuple(egress_allowlist)
        self.registry_auth_config = registry_auth_config

    def build_docker_run_args(
        self,
        command_argv: Sequence[str],
        workspace_path: str,
        docker_binary: str = "docker",
    ) -> List[str]:
        canon_ws = canonicalize_path(workspace_path)
        docker_mount = canon_ws.replace("\\", "/")
        args = [docker_binary]
        if self.registry_auth_config:
            args.extend(["--config", self.registry_auth_config])
        args.extend([
            "run",
            "--rm",
            "--init",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
        ])
        if self.seccomp_profile:
            args.append(f"--security-opt=seccomp={self.seccomp_profile}")
        if self.read_only_rootfs:
            args.extend(["--read-only", "--tmpfs", "/tmp:rw,noexec,nosuid,size=256m"])
        args.extend([
            f"--memory={self.memory_limit}",
            f"--cpus={self.cpu_limit}",
            f"--pids-limit={self.pids_limit}",
            f"--network={self.network_mode}",
            "-v",
            f"{docker_mount}:/workspace",
            "-w",
            "/workspace",
            "-e",
            "PYTHONDONTWRITEBYTECODE=1",
            "-e",
            "PYTHONPATH=/workspace",
        ])
        if self.egress_allowlist:
            args.extend(["-e", f"AEO_EGRESS_ALLOWLIST={','.join(self.egress_allowlist)}"])
        args.append(self.image)
        args.extend(command_argv)
        return args
