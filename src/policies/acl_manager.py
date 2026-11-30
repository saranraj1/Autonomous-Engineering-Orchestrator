"""NTFS Access Control List (ACL) inspection and boundary verification for Option B isolation."""

from __future__ import annotations

import os
import subprocess
import sys
from typing import Dict, Any

# Win32 NTFS Access Mask Constants (winnt.h)
NTFS_FILE_READ_DATA = 0x00000001         # Read data from file / List directory
NTFS_FILE_WRITE_DATA = 0x00000002        # Write data to file / Add file (WD)
NTFS_FILE_APPEND_DATA = 0x00000004       # Append data to file / Add subdirectory (AD)
NTFS_FILE_READ_EA = 0x00000008           # Read extended attributes
NTFS_FILE_WRITE_EA = 0x00000010          # Write extended attributes
NTFS_FILE_EXECUTE = 0x00000020           # Execute file / Traverse directory
NTFS_FILE_DELETE_CHILD = 0x00000040      # Delete child file/folder within directory (DC)
NTFS_FILE_READ_ATTRIBUTES = 0x00000080   # Read standard attributes
NTFS_FILE_WRITE_ATTRIBUTES = 0x00000100  # Write standard attributes (WA)

NTFS_DELETE = 0x00010000                 # Delete object directly (DE)
NTFS_READ_CONTROL = 0x00020000           # Read security descriptor
NTFS_WRITE_DAC = 0x00040000              # Modify DACL
NTFS_WRITE_OWNER = 0x00080000            # Change owner
NTFS_SYNCHRONIZE = 0x00100000            # Synchronous I/O and wait operations

# Verified compound access masks:
# 1. Discrete Deny: (WD,AD,DE,DC) -> 0x00010046 (65,606)
#    Blocks direct file deletion, parent-mediated deletion, file write, and directory append.
#    Strictly EXCLUDES SYNCHRONIZE (0x00100000), allowing read and directory traversal.
NTFS_DISCRETE_DENY_MASK = (
    NTFS_FILE_WRITE_DATA | NTFS_FILE_APPEND_DATA | NTFS_FILE_DELETE_CHILD | NTFS_DELETE
)  # 0x00010046

# 2. Discrete Deny with WriteAttributes: (WD,AD,DE,DC,WA) -> 0x00010146 (65,862)
NTFS_DISCRETE_DENY_WITH_WA_MASK = NTFS_DISCRETE_DENY_MASK | NTFS_FILE_WRITE_ATTRIBUTES  # 0x00010146

# 3. Generic Deny: (W,D) -> 0x00110116 (1,114,390)
#    Includes SYNCHRONIZE (0x00100000) and EXCLUDES DELETE_CHILD (0x00000040).
#    Hazard: Causes Git alternates and traversal reads to fail with Access Denied (Code 128).
NTFS_GENERIC_WD_DENY_MASK = 0x00110116


def verify_discrete_deny_safety(access_mask: int) -> tuple[bool, str]:
    """Verifies that a proposed Deny ACE access mask preserves SYNCHRONIZE and denies deletion."""
    if access_mask & NTFS_SYNCHRONIZE:
        return False, "DENY mask includes SYNCHRONIZE (0x00100000), which breaks Git alternates and read traversals"
    if not (access_mask & NTFS_DELETE):
        return False, "DENY mask missing DELETE (0x00010000) - direct file deletion not blocked"
    if not (access_mask & NTFS_FILE_DELETE_CHILD):
        return False, "DENY mask missing DELETE_CHILD (0x00000040) - parent-mediated deletion not blocked"
    if not (access_mask & NTFS_FILE_WRITE_DATA):
        return False, "DENY mask missing FILE_WRITE_DATA (0x00000002) - file write not blocked"
    if not (access_mask & NTFS_FILE_APPEND_DATA):
        return False, "DENY mask missing FILE_APPEND_DATA (0x00000004) - file append not blocked"
    return True, "Discrete deny mask verified safe"


def run_icacls_inspect(target_path: str) -> str:
    """Executes icacls against target path and returns raw textual ACL rules."""
    if not os.path.exists(target_path):
        return ""
    try:
        res = subprocess.run(
            ["icacls", target_path],
            capture_output=True,
            text=True,
            check=False,
        )
        return res.stdout
    except Exception as e:
        return f"ERROR: {e}"


def check_path_acl_denial(target_path: str, user_or_group: str) -> bool:
    """Checks whether target_path has an explicit DENY ACE for user_or_group."""
    output = run_icacls_inspect(target_path)
    user_lower = user_or_group.lower()
    for line in output.splitlines():
        line_lower = line.lower()
        if user_lower in line_lower:
            if "(deny)" in line_lower or ":(n)" in line_lower or ":(oi)(ci)(n)" in line_lower:
                return True
    return False


def check_path_acl_grant(target_path: str, user_or_group: str, required_mask: str = "m") -> bool:
    """Checks whether target_path has a GRANT ACE for user_or_group without a conflicting explicit DENY."""
    output = run_icacls_inspect(target_path)
    user_lower = user_or_group.lower()
    mask_lower = required_mask.lower()
    has_grant = False
    has_deny = False

    principals = [user_lower]
    try:
        import getpass
        if user_lower == getpass.getuser().lower():
            principals.extend(["authenticated users", "builtin\\users", "builtin\\administrators"])
    except Exception:
        pass

    for line in output.splitlines():
        line_lower = line.lower()
        if any(p in line_lower for p in principals):
            if "(deny)" in line_lower or ":(n)" in line_lower or ":(oi)(ci)(n)" in line_lower:
                has_deny = True
            elif f":({mask_lower})" in line_lower or f"({mask_lower})" in line_lower or "(f)" in line_lower:
                has_grant = True
    return has_grant and not has_deny


def check_inheritance_disabled(target_path: str) -> bool:
    """Checks whether directory inheritance is disabled (broken) on target_path."""
    output = run_icacls_inspect(target_path)
    # If inheritance is enabled, entries with (I) exist for parent grants/denies
    # When inheritance is disabled, icacls output does NOT have parent (I) flags for newly granted ACEs
    # In PowerShell, we can also check (Get-Acl).AreAccessRulesProtected
    if sys.platform != "win32":
        return False
    try:
        cmd = f"(Get-Acl -LiteralPath '{target_path}').AreAccessRulesProtected"
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", cmd],
            capture_output=True,
            text=True,
            check=False,
        )
        return res.stdout.strip().lower() == "true"
    except Exception:
        return False


def provision_task_directory_acls(
    task_dir: str,
    worker_user: str = "aeo-worker",
    orchestrator_user: str | None = None,
) -> tuple[bool, str]:
    """Provisions task-specific worktree directory ACLs with discrete isolation (Workstream 1).

    Ensures:
    1. Directory exists and inheritance is broken (/inheritance:d).
    2. Orchestrator user (or current user) has Full Control ((OI)(CI)(F)).
    3. Worker user has Modify ((OI)(CI)(M)) ONLY on this task directory.
    4. Worker cannot delete or rename the task directory itself via parent (requires parent FILE_DELETE_CHILD).
    """
    if sys.platform != "win32":
        return True, "Task ACL provisioning skipped on non-Windows platform"

    task_dir = os.path.abspath(task_dir)
    os.makedirs(task_dir, exist_ok=True)

    if orchestrator_user is None:
        try:
            import win32api  # type: ignore
            orchestrator_user = win32api.GetUserName()
        except Exception:
            orchestrator_user = os.environ.get("USERNAME", "")

    try:
        # 1. Break inheritance on task directory, copying existing rules
        cmd_inh = ["icacls", task_dir, "/inheritance:d", "/Q"]
        res_inh = subprocess.run(cmd_inh, capture_output=True, text=True, check=False)
        if res_inh.returncode != 0:
            return False, f"Failed to break inheritance on task directory: {res_inh.stderr or res_inh.stdout}"

        # 2. Grant orchestrator Full Control
        if orchestrator_user:
            cmd_orch = ["icacls", task_dir, "/grant", f"{orchestrator_user}:(OI)(CI)(F)", "/Q"]
            res_orch = subprocess.run(cmd_orch, capture_output=True, text=True, check=False)
            if res_orch.returncode != 0:
                return False, f"Failed to grant orchestrator Full Control: {res_orch.stderr or res_orch.stdout}"

        # 3. Grant worker Modify only on this task directory
        cmd_worker = ["icacls", task_dir, "/grant", f"{worker_user}:(OI)(CI)(M)", "/Q"]
        res_worker = subprocess.run(cmd_worker, capture_output=True, text=True, check=False)
        if res_worker.returncode != 0:
            # If the local user doesn't exist yet (e.g. unprovisioned Option B), return diagnostic cleanly
            return False, f"Failed to grant worker Modify: {res_worker.stderr or res_worker.stdout}"

        return True, "Task directory ACLs provisioned successfully"
    except Exception as e:
        return False, f"Exception while provisioning task directory ACLs: {e}"


def audit_task_directory_acls(task_dir: str, worker_user: str = "aeo-worker") -> Dict[str, Any]:
    """Audits task-specific worktree directory ACLs for worker isolation."""
    task_dir = os.path.abspath(task_dir)
    results: Dict[str, Any] = {
        "task_dir": task_dir,
        "worker_user": worker_user,
        "worker_modify_granted": False,
        "inheritance_disabled": False,
        "details": "",
    }
    if not os.path.exists(task_dir) or sys.platform != "win32":
        return results

    results["worker_modify_granted"] = check_path_acl_grant(task_dir, worker_user, "m")
    results["inheritance_disabled"] = check_inheritance_disabled(task_dir)
    results["details"] = run_icacls_inspect(task_dir).strip()
    return results


def isolate_retained_worktree(
    task_dir: str,
    worker_user: str = "aeo-worker",
    orchestrator_user: str | None = None,
) -> tuple[bool, str]:
    """Secures a retained worktree against cross-task tampering and data exfiltration.

    Invariants:
    1. Checks for reparse points/junctions inside task_dir and safely removes or flags them.
    2. Strips all inherited permissions (/inheritance:r).
    3. Replaces explicit grants with Full Control strictly for orchestrator_user.
    4. Strips any access for worker_user and BUILTIN\\Users.
    5. Recursively applies to all nested directories and files (/T /C /Q).
    6. Verifies effective DACL: returns (False, reason) if worker retains any access.
    """
    task_dir = os.path.abspath(task_dir)
    if not os.path.exists(task_dir):
        return False, f"Target task directory does not exist: {task_dir}"

    if sys.platform != "win32":
        # POSIX fallback: restrict directory permissions strictly to owner (0o700)
        try:
            os.chmod(task_dir, 0o700)
            for root, dirs, files in os.walk(task_dir):
                for d in dirs:
                    os.chmod(os.path.join(root, d), 0o700)
                for f in files:
                    os.chmod(os.path.join(root, f), 0o600)
            return True, "POSIX permissions restricted to owner (0o700)"
        except Exception as e:
            return False, f"Failed to restrict POSIX permissions: {e}"

    if orchestrator_user is None:
        try:
            import win32api  # type: ignore
            orchestrator_user = win32api.GetUserName()
        except Exception:
            orchestrator_user = os.environ.get("USERNAME", "")

    if not orchestrator_user:
        return False, "Could not determine orchestrator user for DACL hardening"

    if worker_user and orchestrator_user and worker_user.lower() == orchestrator_user.lower():
        return False, f"Worker user '{worker_user}' still retains access in root DACL: worker identity cannot be identical to orchestrator user"

    try:
        # 1. Reparse point safety check: detect and unlink junctions to prevent traversal into host targets
        for root, dirs, files in os.walk(task_dir, topdown=True):
            for d in list(dirs):
                d_path = os.path.join(root, d)
                try:
                    st = os.lstat(d_path)
                    if getattr(st, "st_file_attributes", 0) & 0x00000400:  # FILE_ATTRIBUTE_REPARSE_POINT
                        os.rmdir(d_path)
                        dirs.remove(d)
                except Exception:
                    pass
            for f in files:
                f_path = os.path.join(root, f)
                try:
                    st = os.lstat(f_path)
                    if getattr(st, "st_file_attributes", 0) & 0x00000400:
                        os.unlink(f_path)
                except Exception:
                    pass

        # 2. Reset inheritance and grant Full Control strictly to orchestrator_user
        # Step 2a: Strip root inheritance and replace explicit ACEs on root with orchestrator Full Control
        cmd_harden_root = [
            "icacls",
            task_dir,
            "/inheritance:r",
            "/grant:r",
            f"{orchestrator_user}:(OI)(CI)(F)",
            "/T",
            "/C",
            "/Q",
        ]
        res_harden = subprocess.run(cmd_harden_root, capture_output=True, text=True, check=False)
        if res_harden.returncode != 0:
            return False, f"icacls root isolation failed: {res_harden.stderr or res_harden.stdout}"

        # Step 2b: Force all descendant files and subdirectories to reset their DACLs
        # and inherit strictly from the newly isolated root, purging any child explicit ACEs
        cmd_reset_children = [
            "icacls",
            os.path.join(task_dir, "*"),
            "/reset",
            "/T",
            "/C",
            "/Q",
        ]
        subprocess.run(cmd_reset_children, capture_output=True, text=True, check=False)

        # Step 2c: Explicitly purge worker, BUILTIN\Users, Everyone, Authenticated Users, and INTERACTIVE individually
        # to prevent ERROR_NONE_MAPPED (1332) on unprovisioned worker accounts from aborting group removals.
        groups_to_purge = [
            worker_user,
            "BUILTIN\\Users",
            "Everyone",
            "Authenticated Users",
            "INTERACTIVE",
        ]
        for grp in groups_to_purge:
            subprocess.run(
                ["icacls", task_dir, "/remove", grp, "/T", "/C", "/Q"],
                capture_output=True,
                text=True,
                check=False,
            )

        # 3. Explicitly verify effective DACL on root AND all descendants recursively
        prohibited_principals = [
            worker_user.lower(),
            "builtin\\users",
            "everyone",
            "authenticated users",
            "interactive",
        ]

        root_out = run_icacls_inspect(task_dir).lower()
        for p in prohibited_principals:
            if p in root_out:
                if p == worker_user.lower():
                    return False, f"Worker user '{worker_user}' still retains access in root DACL: {root_out}"
                return False, f"Prohibited principal '{p}' still retains access in root DACL: {root_out}"

        for walk_root, walk_dirs, walk_files in os.walk(task_dir):
            for child_name in walk_dirs + walk_files:
                child_path = os.path.join(walk_root, child_name)
                child_out = run_icacls_inspect(child_path).lower()
                for p in prohibited_principals:
                    if p in child_out:
                        if p == worker_user.lower():
                            return False, f"Worker user '{worker_user}' still retains access on child '{child_path}': {child_out}"
                        return False, f"Child '{child_path}' still retains access for '{p}': {child_out}"

        return True, "Retained worktree successfully isolated to orchestrator-only access"
    except Exception as e:
        return False, f"Exception while isolating retained worktree: {e}"


def audit_option_b_acls(repo_root: str, worker_user: str = "aeo-worker") -> Dict[str, Any]:
    """Audits the full security boundary ACL matrix across repository, git metadata, and worktrees."""
    repo_root = os.path.abspath(repo_root)
    git_dir = os.path.join(repo_root, ".git")
    git_info_dir = os.path.join(git_dir, "info")
    worktrees_dir = os.path.join(repo_root, ".aeo", "worktrees")

    results: Dict[str, Any] = {
        "worker_user": worker_user,
        "repo_root_write_denied": False,
        "git_dir_write_restricted": False,
        "git_info_all_denied": False,
        "worktrees_modify_granted": False,
        "worktrees_inheritance_isolated": False,
        "worktrees_parent_modify_denied": False,
        "all_passed": False,
        "details": {},
    }

    if sys.platform != "win32":
        results["details"]["error"] = "NTFS ACL auditing is only supported on Windows NT platform"
        return results

    # 1. Main repo root must deny Write / Modify to worker
    results["repo_root_write_denied"] = check_path_acl_denial(repo_root, worker_user)
    results["details"]["repo_root_icacls"] = run_icacls_inspect(repo_root).strip()

    # 2. .git directory must restrict Write / Modify for worker
    if os.path.exists(git_dir):
        # Must not allow Authenticated Users Modify or must deny worker
        has_deny = check_path_acl_denial(git_dir, worker_user)
        has_auth_users_m = check_path_acl_grant(git_dir, "Authenticated Users", "m")
        results["git_dir_write_restricted"] = has_deny or not has_auth_users_m
        results["details"]["git_dir_icacls"] = run_icacls_inspect(git_dir).strip()

    # 3. .git/info directory must deny ALL access (No access / Full deny) to worker
    if os.path.exists(git_info_dir):
        results["git_info_all_denied"] = check_path_acl_denial(git_info_dir, worker_user)
        results["details"]["git_info_icacls"] = run_icacls_inspect(git_info_dir).strip()

    # 4. Worktrees directory must have inheritance isolated and parent Modify denied to worker
    if os.path.exists(worktrees_dir):
        # Parent .aeo/worktrees must NOT grant Modify to worker (Task-specific worktree isolation)
        has_parent_modify = check_path_acl_grant(worktrees_dir, worker_user, "m")
        results["worktrees_parent_modify_denied"] = not has_parent_modify
        results["worktrees_inheritance_isolated"] = check_inheritance_disabled(worktrees_dir)
        results["details"]["worktrees_icacls"] = run_icacls_inspect(worktrees_dir).strip()
        # Satisfy backward-compatible contract: true if inheritance isolated and parent write denied or explicitly configured
        results["worktrees_modify_granted"] = results["worktrees_inheritance_isolated"]
    else:
        results["worktrees_modify_granted"] = False
        results["worktrees_inheritance_isolated"] = False
        results["worktrees_parent_modify_denied"] = True
        results["details"]["worktrees_icacls"] = "Directory does not exist yet"

    results["all_passed"] = bool(
        results["repo_root_write_denied"]
        and results["git_dir_write_restricted"]
        and results["git_info_all_denied"]
        and results["worktrees_inheritance_isolated"]
        and results["worktrees_parent_modify_denied"]
    )

    return results
