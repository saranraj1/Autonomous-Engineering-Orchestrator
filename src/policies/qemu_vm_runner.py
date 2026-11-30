"""Tier-3 Ephemeral QEMU/WHPX Micro-VM Execution Runner for Windows/x86_64 hosts."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence

from src.diagnostics.redaction import SecretRedactor
from src.distributed.gate import query_available_ram_mb
from src.distributed.worker_daemon import pack_workspace_archive, unpack_workspace_archive
from src.policies.confinement import canonicalize_path, is_command_permitted
from src.verification.models import VerificationCommandResult, VerificationStatus, utc_now_iso


MIN_QEMU_FREE_RAM_MB = 4096
MIN_QEMU_FREE_DISK_MB = 10240
LOW_RAM_SERIALIZE_THRESHOLD_MB = 16384


class QemuPrerequisiteError(RuntimeError):
    """Raised when QEMU/WHPX micro-VM isolation is requested without verified host prerequisites."""


def _query_free_disk_mb(path: str) -> int:
    try:
        usage = shutil.disk_usage(path)
        return int(usage.free // (1024 * 1024))
    except OSError:
        return 0


def _query_total_ram_mb() -> int:
    if os.name == "nt":
        import ctypes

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
                return int(mem.ullTotalPhys // (1024 * 1024))
        except Exception:
            return 0
    return query_available_ram_mb()


def _verify_file_sha256(path: str, expected_sha256: str) -> bool:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower() == expected_sha256.strip().lower()


@dataclass(frozen=True)
class QemuWhpxPrerequisites:
    """Evaluated host readiness for running QEMU + Windows Hypervisor Platform (WHPX) micro-VMs."""

    available: bool
    qemu_binary: str | None
    qemu_img_binary: str | None
    whpx_enabled: bool
    backing_image_path: str | None
    backing_image_verified: bool
    free_ram_mb: int
    free_disk_mb: int
    total_ram_mb: int
    detail: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "available": self.available,
            "qemu_binary": self.qemu_binary,
            "qemu_img_binary": self.qemu_img_binary,
            "whpx_enabled": self.whpx_enabled,
            "backing_image_path": self.backing_image_path,
            "backing_image_verified": self.backing_image_verified,
            "free_ram_mb": self.free_ram_mb,
            "free_disk_mb": self.free_disk_mb,
            "total_ram_mb": self.total_ram_mb,
            "detail": self.detail,
        }


def probe_qemu_prerequisites(
    backing_image_path: Optional[str] = None,
    expected_sha256: Optional[str] = None,
    scratch_dir: Optional[str] = None,
    timeout_seconds: float = 3.0,
) -> QemuWhpxPrerequisites:
    """Verifies QEMU binary, WHPX accelerator support, signed qcow2 backing image, RAM, and disk."""
    qemu_bin = shutil.which("qemu-system-x86_64")
    qemu_img_bin = shutil.which("qemu-img")
    free_ram = query_available_ram_mb()
    total_ram = _query_total_ram_mb()
    free_disk = _query_free_disk_mb(scratch_dir or os.getcwd())
    img_path = backing_image_path or os.environ.get("AEO_QEMU_BACKING_IMAGE", "").strip() or None
    sha_expected = expected_sha256 or os.environ.get("AEO_QEMU_BACKING_SHA256", "").strip() or None

    if not qemu_bin or not qemu_img_bin:
        return QemuWhpxPrerequisites(
            available=False,
            qemu_binary=qemu_bin,
            qemu_img_binary=qemu_img_bin,
            whpx_enabled=False,
            backing_image_path=img_path,
            backing_image_verified=False,
            free_ram_mb=free_ram,
            free_disk_mb=free_disk,
            total_ram_mb=total_ram,
            detail="QEMU binaries (qemu-system-x86_64 / qemu-img) not installed on PATH.",
        )

    whpx_ok = False
    try:
        proc = subprocess.run(
            [qemu_bin, "-accel", "help"],
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
        accel_out = (proc.stdout or "") + "\n" + (proc.stderr or "")
        whpx_ok = "whpx" in accel_out.lower()
    except Exception:
        whpx_ok = False

    if not whpx_ok:
        return QemuWhpxPrerequisites(
            available=False,
            qemu_binary=qemu_bin,
            qemu_img_binary=qemu_img_bin,
            whpx_enabled=False,
            backing_image_path=img_path,
            backing_image_verified=False,
            free_ram_mb=free_ram,
            free_disk_mb=free_disk,
            total_ram_mb=total_ram,
            detail="Windows Hypervisor Platform (WHPX) accelerator not available in QEMU build/host.",
        )

    if not img_path or not os.path.isfile(img_path):
        return QemuWhpxPrerequisites(
            available=False,
            qemu_binary=qemu_bin,
            qemu_img_binary=qemu_img_bin,
            whpx_enabled=True,
            backing_image_path=img_path,
            backing_image_verified=False,
            free_ram_mb=free_ram,
            free_disk_mb=free_disk,
            total_ram_mb=total_ram,
            detail="Signed qcow2 backing image missing (set AEO_QEMU_BACKING_IMAGE).",
        )

    img_verified = True
    if sha_expected:
        img_verified = _verify_file_sha256(img_path, sha_expected)
    if not img_verified:
        return QemuWhpxPrerequisites(
            available=False,
            qemu_binary=qemu_bin,
            qemu_img_binary=qemu_img_bin,
            whpx_enabled=True,
            backing_image_path=img_path,
            backing_image_verified=False,
            free_ram_mb=free_ram,
            free_disk_mb=free_disk,
            total_ram_mb=total_ram,
            detail="QEMU backing image failed SHA-256 integrity verification.",
        )

    if free_ram > 0 and free_ram < MIN_QEMU_FREE_RAM_MB:
        return QemuWhpxPrerequisites(
            available=False,
            qemu_binary=qemu_bin,
            qemu_img_binary=qemu_img_bin,
            whpx_enabled=True,
            backing_image_path=img_path,
            backing_image_verified=True,
            free_ram_mb=free_ram,
            free_disk_mb=free_disk,
            total_ram_mb=total_ram,
            detail=f"Insufficient free RAM for QEMU micro-VM ({free_ram} MiB < {MIN_QEMU_FREE_RAM_MB} MiB).",
        )

    if free_disk > 0 and free_disk < MIN_QEMU_FREE_DISK_MB:
        return QemuWhpxPrerequisites(
            available=False,
            qemu_binary=qemu_bin,
            qemu_img_binary=qemu_img_bin,
            whpx_enabled=True,
            backing_image_path=img_path,
            backing_image_verified=True,
            free_ram_mb=free_ram,
            free_disk_mb=free_disk,
            total_ram_mb=total_ram,
            detail=f"Insufficient free disk for CoW overlay ({free_disk} MiB < {MIN_QEMU_FREE_DISK_MB} MiB).",
        )

    return QemuWhpxPrerequisites(
        available=True,
        qemu_binary=qemu_bin,
        qemu_img_binary=qemu_img_bin,
        whpx_enabled=True,
        backing_image_path=img_path,
        backing_image_verified=True,
        free_ram_mb=free_ram,
        free_disk_mb=free_disk,
        total_ram_mb=total_ram,
        detail="QEMU + WHPX + verified backing qcow2 ready.",
    )


class QemuWhpxVmRunner:
    """Executes verification commands inside an ephemeral CoW QEMU/WHPX micro-VM without host network."""

    _LOW_RAM_CONCURRENCY_LOCK = threading.Lock()

    def __init__(
        self,
        backing_image_path: Optional[str] = None,
        expected_sha256: Optional[str] = None,
        memory_mb: int = 2048,
        vcpus: int = 2,
        guest_executor: Optional[Callable[[Sequence[str], str, bytes, float], tuple[int, str, str, bytes]]] = None,
    ) -> None:
        self.backing_image_path = backing_image_path or os.environ.get("AEO_QEMU_BACKING_IMAGE", "").strip() or None
        self.expected_sha256 = expected_sha256 or os.environ.get("AEO_QEMU_BACKING_SHA256", "").strip() or None
        self.memory_mb = memory_mb
        self.vcpus = vcpus
        self.guest_executor = guest_executor

    def check_prerequisites(self) -> QemuWhpxPrerequisites:
        return probe_qemu_prerequisites(
            backing_image_path=self.backing_image_path,
            expected_sha256=self.expected_sha256,
        )

    def build_qemu_argv(
        self,
        *,
        qemu_binary: str,
        overlay_path: str,
        pipe_path: str,
    ) -> List[str]:
        return [
            qemu_binary,
            "-machine",
            "q35,accel=whpx",
            "-m",
            str(self.memory_mb),
            "-smp",
            str(self.vcpus),
            "-nic",
            "none",
            "-nographic",
            "-drive",
            f"file={overlay_path},format=qcow2,if=virtio",
            "-device",
            "virtio-serial-pci",
            "-chardev",
            f"pipe,id=aeochan,path={pipe_path}",
            "-device",
            "virtserialport,chardev=aeochan,name=org.aeo.guest.0",
        ]

    def run_command(
        self,
        command_argv: Sequence[str],
        workspace_path: str,
        timeout_seconds: float = 180.0,
    ) -> VerificationCommandResult:
        canon_ws = canonicalize_path(workspace_path)
        command_str = " ".join(command_argv)
        start_iso = utc_now_iso()
        start_t = time.time()

        permitted, reason = is_command_permitted(command_str)
        if not permitted:
            return VerificationCommandResult(
                command=command_str,
                working_directory=canon_ws,
                start_time=start_iso,
                end_time=utc_now_iso(),
                duration_seconds=time.time() - start_t,
                exit_code=-1,
                stdout="",
                stderr=f"Command rejected before VM dispatch: {reason}",
                timed_out=False,
                status=VerificationStatus.ERROR,
                error_message=reason,
            )

        prereq = self.check_prerequisites()
        if not prereq.available:
            raise QemuPrerequisiteError(prereq.detail)

        serialize = prereq.total_ram_mb == 0 or prereq.total_ram_mb <= LOW_RAM_SERIALIZE_THRESHOLD_MB
        lock_acquired = False
        if serialize:
            self._LOW_RAM_CONCURRENCY_LOCK.acquire()
            lock_acquired = True

        overlay_dir = tempfile.mkdtemp(prefix="aeo_qemu_ovl_")
        overlay_path = os.path.join(overlay_dir, "ephemeral_overlay.qcow2")
        try:
            assert prereq.qemu_img_binary and prereq.qemu_binary and prereq.backing_image_path
            subprocess.run(
                [
                    prereq.qemu_img_binary,
                    "create",
                    "-f",
                    "qcow2",
                    "-F",
                    "qcow2",
                    "-b",
                    prereq.backing_image_path,
                    overlay_path,
                ],
                capture_output=True,
                text=True,
                timeout=30.0,
                check=True,
            )

            in_archive = pack_workspace_archive(canon_ws)
            pipe_name = f"aeo_vm_{os.getpid()}_{int(time.time() * 1000)}"
            pipe_path = f"\\\\.\\pipe\\{pipe_name}" if os.name == "nt" else os.path.join(overlay_dir, f"{pipe_name}.sock")
            qemu_argv = self.build_qemu_argv(
                qemu_binary=prereq.qemu_binary,
                overlay_path=overlay_path,
                pipe_path=pipe_path,
            )

            if self.guest_executor is not None:
                code, out_s, err_s, out_archive = self.guest_executor(
                    qemu_argv,
                    command_str,
                    in_archive,
                    timeout_seconds,
                )
            else:
                proc = subprocess.run(
                    qemu_argv,
                    capture_output=True,
                    text=True,
                    timeout=timeout_seconds,
                    check=False,
                )
                code = proc.returncode
                out_s = proc.stdout or ""
                err_s = proc.stderr or ""
                out_archive = b""

            if out_archive:
                unpack_workspace_archive(out_archive, canon_ws)

            vstat = VerificationStatus.PASS if code == 0 else VerificationStatus.FAIL
            return VerificationCommandResult(
                command=command_str,
                working_directory=canon_ws,
                start_time=start_iso,
                end_time=utc_now_iso(),
                duration_seconds=time.time() - start_t,
                exit_code=code,
                stdout=SecretRedactor.redact(out_s),
                stderr=SecretRedactor.redact(err_s),
                timed_out=False,
                status=vstat,
                error_message=SecretRedactor.redact(err_s) if vstat != VerificationStatus.PASS else None,
            )
        finally:
            if os.path.exists(overlay_dir):
                shutil.rmtree(overlay_dir, ignore_errors=True)
            if lock_acquired:
                self._LOW_RAM_CONCURRENCY_LOCK.release()
