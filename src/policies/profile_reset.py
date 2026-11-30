"""Profile Reset and Template Hive Restoration Architecture for Bounded Worker Identities (Candidate E4R).

Implements the automated trust reset, template hive integrity verification,
and 7-state worker identity lifecycle management for Windows 11 Home.
"""

from __future__ import annotations

import enum
import hashlib
import json
import os
import shutil
import time
from dataclasses import dataclass, asdict, field
from typing import Optional, Dict, Any, List, Tuple


class WorkerIdentityState(str, enum.Enum):
    """Seven-state lifecycle model for bounded worker identities (Stage 0.6.17)."""
    UNPROVISIONED = "UNPROVISIONED"
    AVAILABLE = "AVAILABLE"
    RESERVED = "RESERVED"
    RUNNING = "RUNNING"
    TERMINATING = "TERMINATING"
    CLEANUP_VERIFICATION = "CLEANUP_VERIFICATION"
    RESETTING = "RESETTING"
    QUARANTINED = "QUARANTINED"


class ProfileResetMode(str, enum.Enum):
    """Mechanism utilized for resetting worker profile trust."""
    MANDATORY_HIVE = "MANDATORY_HIVE"         # NTUSER.MAN discard-on-logoff
    TEMPLATE_RESTORE = "TEMPLATE_RESTORE"     # Offline copy of NTUSER.DAT.clean
    DIRECTORY_PURGE = "DIRECTORY_PURGE"       # Cleanup of AppData and temp subdirs
    FULL_RECREATION = "FULL_RECREATION"       # Full profile directory recreation


@dataclass
class ProfileBaselineMetadata:
    """Cryptographic manifest of the pristine baseline worker profile."""
    username: str
    template_hive_path: str
    template_hive_sha256: str
    created_at: float
    allowed_subdirs: list[str] = field(default_factory=lambda: [
        "AppData", "Desktop", "Documents", "Downloads", "Favorites", "Links", "Music", "Pictures", "Videos"
    ])
    allowed_appdata_local: list[str] = field(default_factory=lambda: [
        "Microsoft", "Temp"
    ])


@dataclass
class ProfileResetRequest:
    """Request packet dispatched from unprivileged orchestrator to profile reset helper."""
    request_id: str
    worker_id: str
    username: str
    requested_mode: ProfileResetMode
    requested_at: float
    worktree_path: str
    expected_template_sha256: str
    timeout_seconds: float = 30.0


@dataclass
class ProfileResetReceipt:
    """Receipt packet emitted by profile reset helper confirming completed reset."""
    request_id: str
    worker_id: str
    username: str
    success: bool
    completed_at: float
    restored_hive_sha256: Optional[str] = None
    files_purged: int = 0
    duration_seconds: float = 0.0
    error_message: Optional[str] = None


@dataclass
class WorkerIdentityRecord:
    """Record tracking identity allocation, task binding, and lifecycle state."""
    worker_id: str
    username: str
    sid: str
    state: WorkerIdentityState
    current_task_id: Optional[str] = None
    assigned_at: Optional[float] = None
    last_cleaned_at: Optional[float] = None
    last_reset_at: Optional[float] = None
    quarantine_reason: Optional[str] = None
    reset_count: int = 0


def compute_file_sha256(file_path: str) -> str:
    """Computes SHA-256 digest of a file; returns empty string if missing."""
    if not os.path.isfile(file_path):
        return ""
    hasher = hashlib.sha256()
    with open(file_path, "rb") as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()


class ProfileResetManager:
    """Coordinates profile inspection, baseline verification, reset requests, and lifecycle transitions."""

    def __init__(
        self,
        identities: List[WorkerIdentityRecord],
        journal_path: Optional[str] = None,
        staging_dir: Optional[str] = None,
        baselines: Optional[Dict[str, ProfileBaselineMetadata]] = None,
    ):
        self._identities: Dict[str, WorkerIdentityRecord] = {w.worker_id: w for w in identities}
        self.journal_path = journal_path
        self.staging_dir = staging_dir or os.path.join(os.getcwd(), ".aeo", "profile_staging")
        os.makedirs(self.staging_dir, exist_ok=True)
        self._baselines: Dict[str, ProfileBaselineMetadata] = dict(baselines) if baselines else {}
        if self.journal_path and os.path.exists(self.journal_path):
            self.load_journal()

    def register_baseline(self, worker_id: str, baseline: ProfileBaselineMetadata) -> None:
        """Registers a baseline cryptographic profile metadata object for a worker identity."""
        self._baselines[worker_id] = baseline

    def quarantine_worker(self, worker_id: str, reason: str) -> None:
        """Explicitly quarantines a worker identity with an explanatory reason."""
        w = self._identities.get(worker_id)
        if not w:
            raise KeyError(f"Worker {worker_id} not found")
        w.state = WorkerIdentityState.QUARANTINED
        w.quarantine_reason = reason
        self.save_journal()

    def save_journal(self) -> None:
        """Atomically persists identity state to journal file."""
        if not self.journal_path:
            return
        os.makedirs(os.path.dirname(os.path.abspath(self.journal_path)), exist_ok=True)
        data = {w_id: asdict(rec) for w_id, rec in self._identities.items()}
        tmp_path = f"{self.journal_path}.tmp_{os.getpid()}_{int(time.time()*1000)}"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, self.journal_path)

    def load_journal(self) -> None:
        """Loads and reconciles identity state from disk journal."""
        if not self.journal_path or not os.path.exists(self.journal_path):
            return
        with open(self.journal_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        for w_id, rec_dict in data.items():
            if w_id in self._identities:
                self._identities[w_id] = WorkerIdentityRecord(
                    worker_id=rec_dict["worker_id"],
                    username=rec_dict["username"],
                    sid=rec_dict["sid"],
                    state=WorkerIdentityState(rec_dict["state"]),
                    current_task_id=rec_dict.get("current_task_id"),
                    assigned_at=rec_dict.get("assigned_at"),
                    last_cleaned_at=rec_dict.get("last_cleaned_at"),
                    last_reset_at=rec_dict.get("last_reset_at"),
                    quarantine_reason=rec_dict.get("quarantine_reason"),
                    reset_count=rec_dict.get("reset_count", 0),
                )

    def reconcile_on_startup(self) -> List[str]:
        """Recovers uncommitted states across crashes; returns list of quarantined workers."""
        quarantined: List[str] = []
        for w in self._identities.values():
            # If orchestrator crashed while worker was in RUNNING, TERMINATING, or RESETTING
            if w.state in (WorkerIdentityState.RUNNING, WorkerIdentityState.TERMINATING, WorkerIdentityState.RESETTING):
                w.state = WorkerIdentityState.QUARANTINED
                w.quarantine_reason = f"Startup crash recovery: worker was in uncommitted state {w.state.value}"
                quarantined.append(w.worker_id)
        if quarantined:
            self.save_journal()
        return quarantined

    def reserve_worker(self, task_id: str) -> WorkerIdentityRecord:
        """Selects and reserves the next available worker identity."""
        for w in self._identities.values():
            if w.state == WorkerIdentityState.AVAILABLE:
                w.state = WorkerIdentityState.RESERVED
                w.current_task_id = task_id
                w.assigned_at = time.time()
                self.save_journal()
                return w
        raise RuntimeError(f"No worker identities available in pool for task '{task_id}'")

    def mark_running(self, worker_id: str) -> None:
        """Transitions worker to RUNNING state."""
        w = self._identities.get(worker_id)
        if not w or w.state != WorkerIdentityState.RESERVED:
            state_val = w.state if w else None
            raise ValueError(f"Worker {worker_id} cannot transition to RUNNING from state {state_val}")
        w.state = WorkerIdentityState.RUNNING
        self.save_journal()

    def inspect_profile_cleanliness(
        self,
        profile_dir: str,
        baseline: Optional[ProfileBaselineMetadata] = None,
        canary_check: Optional[callable] = None,
    ) -> Tuple[bool, str]:
        """Audits worker user profile directory for residual files or registry canary presence."""
        if not os.path.exists(profile_dir):
            return True, "Profile directory does not exist or unmounted"

        # Check canary
        if canary_check:
            try:
                has_canary, canary_msg = canary_check()
                if has_canary:
                    return False, f"Registry canary detected: {canary_msg}"
            except Exception as e:
                return False, f"Canary inspection failed with error: {e}"

        # If baseline provided, verify template hive SHA-256
        if baseline and baseline.template_hive_path:
            current_hive = os.path.join(profile_dir, "NTUSER.DAT")
            if os.path.exists(current_hive):
                current_hash = compute_file_sha256(current_hive)
                if current_hash != baseline.template_hive_sha256:
                    return False, f"NTUSER.DAT hash mismatch (current: {current_hash[:8]} vs base: {baseline.template_hive_sha256[:8]})"

        # Inspect unapproved files in user profile root
        try:
            root_entries = os.listdir(profile_dir)
            system_files = {
                "NTUSER.DAT", "NTUSER.DAT.LOG1", "NTUSER.DAT.LOG2", "NTUSER.MAN", "NTUSER.INI"
            }
            allowed = system_files | (set(s.upper() for s in baseline.allowed_subdirs) if baseline else {
                "APPDATA", "DESKTOP", "DOCUMENTS", "DOWNLOADS", "FAVORITES", "LINKS", "MUSIC", "PICTURES", "VIDEOS"
            })
            unapproved = [e for e in root_entries if e.upper() not in allowed and not e.lower().startswith("ntuser.ini")]
            if unapproved:
                return False, f"Unapproved residual files in profile root: {unapproved[:5]}"
        except Exception as e:
            return False, f"Failed to list profile directory: {e}"

        return True, "Profile is clean"

    def execute_profile_reset(
        self,
        worker_id: str,
        profile_dir: str,
        baseline: ProfileBaselineMetadata,
        helper_simulator: Optional[callable] = None,
    ) -> Tuple[bool, str]:
        """Executes automated profile reset via template restoration or helper simulator."""
        w = self._identities.get(worker_id)
        if not w:
            return False, f"Worker {worker_id} not found"

        # Transition to RESETTING
        w.state = WorkerIdentityState.RESETTING
        self.save_journal()

        # If custom helper simulator provided (for unprivileged testing and mock IPC)
        if helper_simulator:
            try:
                success, msg = helper_simulator(worker_id, profile_dir, baseline)
                if success:
                    w.state = WorkerIdentityState.AVAILABLE
                    w.current_task_id = None
                    w.last_reset_at = time.time()
                    w.reset_count += 1
                    w.quarantine_reason = None
                    self.save_journal()
                    return True, "Profile reset successfully verified"
                else:
                    w.state = WorkerIdentityState.QUARANTINED
                    w.quarantine_reason = f"Helper reset failed: {msg}"
                    self.save_journal()
                    return False, w.quarantine_reason
            except Exception as e:
                w.state = WorkerIdentityState.QUARANTINED
                w.quarantine_reason = f"Exception during helper reset: {e}"
                self.save_journal()
                return False, w.quarantine_reason

        # Default Template Hive Restore implementation (in-process sandbox)
        try:
            target_hive = os.path.join(profile_dir, "NTUSER.DAT")
            template_hive = baseline.template_hive_path

            if not os.path.exists(template_hive):
                w.state = WorkerIdentityState.QUARANTINED
                w.quarantine_reason = f"Template hive missing: {template_hive}"
                self.save_journal()
                return False, w.quarantine_reason

            # Verify template integrity before copy
            template_sha = compute_file_sha256(template_hive)
            if template_sha != baseline.template_hive_sha256:
                w.state = WorkerIdentityState.QUARANTINED
                w.quarantine_reason = f"Template hive corrupted or altered (hash {template_sha[:8]} != expected {baseline.template_hive_sha256[:8]})"
                self.save_journal()
                return False, w.quarantine_reason

            # Copy clean template hive over target
            shutil.copy2(template_hive, target_hive)

            # Purge AppData local temp
            appdata_temp = os.path.join(profile_dir, "AppData", "Local", "Temp")
            if os.path.exists(appdata_temp):
                for item in os.listdir(appdata_temp):
                    p = os.path.join(appdata_temp, item)
                    try:
                        if os.path.isdir(p):
                            shutil.rmtree(p, ignore_errors=True)
                        else:
                            os.remove(p)
                    except Exception:
                        pass

            # Transition to AVAILABLE
            w.state = WorkerIdentityState.AVAILABLE
            w.current_task_id = None
            w.last_reset_at = time.time()
            w.reset_count += 1
            w.quarantine_reason = None
            self.save_journal()
            return True, "Profile restored from template hive cleanly"

        except Exception as e:
            w.state = WorkerIdentityState.QUARANTINED
            w.quarantine_reason = f"Failed to restore profile hive: {e}"
            self.save_journal()
            return False, w.quarantine_reason

    def complete_task_and_reconcile(
        self,
        worker_id: str,
        worktree_clean: bool,
        profile_dir: str,
        baseline: Optional[ProfileBaselineMetadata] = None,
        canary_check: Optional[callable] = None,
        helper_simulator: Optional[callable] = None,
    ) -> Tuple[WorkerIdentityState, str]:
        """Deterministic 7-state lifecycle reconciliation routine."""
        w = self._identities.get(worker_id)
        if not w:
            raise KeyError(f"Worker {worker_id} not found")

        w.state = WorkerIdentityState.TERMINATING
        w.state = WorkerIdentityState.CLEANUP_VERIFICATION
        self.save_journal()

        if not worktree_clean:
            # Dirty worktree sanitization failure fails closed to quarantine
            w.state = WorkerIdentityState.QUARANTINED
            w.quarantine_reason = "Worktree sanitization verification failed"
            self.save_journal()
            return w.state, w.quarantine_reason

        eff_baseline = baseline or self._baselines.get(worker_id)

        # Audit profile cleanliness
        is_clean, reason = self.inspect_profile_cleanliness(profile_dir, eff_baseline, canary_check)
        if is_clean:
            w.state = WorkerIdentityState.AVAILABLE
            w.current_task_id = None
            w.last_cleaned_at = time.time()
            w.quarantine_reason = None
            self.save_journal()
            return w.state, "Worker clean and returned to available pool"

        # Dirty profile triggers RESETTING
        if eff_baseline:
            reset_ok, reset_msg = self.execute_profile_reset(worker_id, profile_dir, eff_baseline, helper_simulator)
            if reset_ok:
                return w.state, "Worker reset and returned to available pool"
            else:
                return w.state, f"Profile reset failed: {reset_msg}"
        else:
            w.state = WorkerIdentityState.QUARANTINED
            w.quarantine_reason = f"Profile dirty and no baseline configured: {reason}"
            self.save_journal()
            return w.state, w.quarantine_reason

    def complete_task_and_verify(
        self,
        worker_id: str,
        worktree_path: str = "",
        profile_root: Optional[str] = None,
        worktree_clean: bool = True,
        baseline: Optional[ProfileBaselineMetadata] = None,
    ) -> WorkerIdentityState:
        """Convenience adapter auditing and reconciling a worker profile after task completion."""
        eff_profile = profile_root or f"C:\\Users\\{self._identities[worker_id].username}"
        state, _ = self.complete_task_and_reconcile(
            worker_id=worker_id,
            worktree_clean=worktree_clean,
            profile_dir=eff_profile,
            baseline=baseline,
        )
        return state
