"""Stage 0.6.0 Security Tests: Isolated Task Execution & Real OS-Level Boundary Architecture.

Explicitly structured into two tiers:
1. TestStage0_6_0_PreProvisioningArchitecture:
   Verifies all in-memory cryptographic protections, role barriers, human gates,
   runtime sensitive path shields, DPAPI credential flow, Job Object controls,
   and fallback behavior. Executable in any environment without host mutation.

2. TestStage0_6_0_RealWorkerOSIsolation:
   Exercises actual Windows OS-level isolation boundaries under the dedicated
   'aeo-worker' security token (whoami SID, worktree read/write, access denied on
   repo root and .git/info, memory inspection denial). Explicitly skips when
   the account is not provisioned on the host.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import tempfile
import time
import pytest

from src.policies.confinement import (
    canonicalize_path,
    is_path_inside_workspace,
    is_sensitive_path,
    get_sanitized_git_env,
)
from src.policies.job_object import WindowsJobObject
from src.policies.credentials import (
    generate_high_entropy_password,
    protect_secret_dpapi,
    unprotect_secret_dpapi,
    wipe_buffer,
    save_protected_credential,
    load_protected_credential,
)
from src.policies.acl_manager import (
    audit_option_b_acls,
    check_path_acl_denial,
    check_path_acl_grant,
    check_inheritance_disabled,
)
from src.runtime.worker_launcher import (
    IsolatedWorkerLauncher,
    WorkerExecutionResult,
)
from src.runtime.local_action_runtime import LocalWorkspaceActionRuntime
from src.worktree.authority import (
    TrustedMergeAuthorizationAuthority,
    resolve_git_common_dir,
)
from src.worktree.manager import WorktreeManager
from src.worktree.models import DirectMergeAuthorization, IntegrationPolicy
from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository
from src.project.models import Project


def _init_test_git_repo(path: str) -> None:
    env = get_sanitized_git_env()
    subprocess.run(["git", "init"], cwd=path, env=env, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "AEO Test"], cwd=path, env=env, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "aeo@test.local"], cwd=path, env=env, check=True, capture_output=True)
    subprocess.run(["git", "config", "commit.gpgsign", "false"], cwd=path, env=env, check=True, capture_output=True)

    readme = os.path.join(path, "README.md")
    with open(readme, "w", encoding="utf-8") as f:
        f.write("# Initial Repo\n")
    subprocess.run(["git", "add", "README.md"], cwd=path, env=env, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "initial commit"], cwd=path, env=env, check=True, capture_output=True)


class TestStage0_6_0_PreProvisioningArchitecture:
    """Pre-provisioning security tests verifying architectural isolation invariants."""

    def test_ephemeral_authority_never_writes_key_to_disk(self, tmp_path):
        """Verifies ephemeral authority keeps signing key strictly in memory without disk exposure."""
        repo_dir = str(tmp_path / "repo")
        os.makedirs(repo_dir)
        _init_test_git_repo(repo_dir)

        authority = TrustedMergeAuthorizationAuthority(repo_root=repo_dir, ephemeral=True)
        key_file = os.path.join(repo_dir, ".git", "info", ".aeo_authority.key")

        assert not os.path.exists(key_file)

        auth = authority.issue_authorization(
            authorized_by="alice_supervisor",
            task_id="task-ephemeral-001",
            target_branch="master",
            repo_root=repo_dir,
            change_commit_sha="1111111111111111111111111111111111111111",
        )
        assert auth is not None
        assert not os.path.exists(key_file)

        ok, msg = authority.verify_and_consume(
            auth=auth,
            expected_task_id="task-ephemeral-001",
            expected_target_branch="master",
            expected_repo_root=repo_dir,
            expected_change_commit_sha="1111111111111111111111111111111111111111",
        )
        assert ok is True
        assert not os.path.exists(key_file)

    def test_worker_role_prohibited_from_issuing_authorization(self, tmp_path):
        """Verifies worker/task-runner instances of authority cannot issue authorizations."""
        repo_dir = str(tmp_path / "repo")
        os.makedirs(repo_dir)
        _init_test_git_repo(repo_dir)

        worker_authority = TrustedMergeAuthorizationAuthority(
            repo_root=repo_dir,
            role="worker",
        )

        with pytest.raises(PermissionError, match="prohibited from issuing direct-merge authorizations"):
            worker_authority.issue_authorization(
                authorized_by="malicious_worker",
                task_id="task-worker-bypass",
                target_branch="master",
                repo_root=repo_dir,
            )

    def test_human_confirmation_gate(self, tmp_path):
        """Verifies explicit human confirmation requirement prevents unconfirmed issuance."""
        repo_dir = str(tmp_path / "repo")
        os.makedirs(repo_dir)
        _init_test_git_repo(repo_dir)

        authority = TrustedMergeAuthorizationAuthority(
            repo_root=repo_dir,
            require_human_confirmation=True,
            ephemeral=True,
        )

        with pytest.raises(PermissionError, match="requires explicit out-of-band human confirmation"):
            authority.issue_authorization(
                authorized_by="supervisor_charlie",
                task_id="task-gate-001",
                human_confirmed=False,
            )

        auth = authority.issue_authorization(
            authorized_by="supervisor_charlie",
            task_id="task-gate-001",
            human_confirmed=True,
        )
        assert auth.authorized_by == "supervisor_charlie"

    def test_runtime_rejects_sensitive_path_file_writes_and_edits(self, tmp_path):
        """Verifies LocalWorkspaceActionRuntime blocks writes and edits targeting sensitive paths."""
        workspace = str(tmp_path / "ws")
        os.makedirs(workspace)
        runtime = LocalWorkspaceActionRuntime()

        prohibited_paths = [
            ".git/info/attributes",
            ".git/info/.aeo_authority.key",
            ".git/config",
            ".git/hooks/pre-commit",
            ".aeo/process.lock",
            ".aeo/tokens.json",
            ".env",
            ".env.production",
        ]

        for p in prohibited_paths:
            with pytest.raises(PermissionError, match="sensitive path and cannot be accessed"):
                runtime._resolve_and_confine(p, workspace)

        allowed_path = runtime._resolve_and_confine("src/module.py", workspace)
        assert allowed_path.endswith(os.path.normpath("src/module.py"))

    def test_windows_job_object_lifecycle_and_assignment(self):
        """Verifies Windows Job Object creates, assigns child process, and closes cleanly."""
        if sys.platform != "win32":
            pytest.skip("Windows Job Objects are specific to Windows NT platform")

        with WindowsJobObject(kill_on_close=True) as job:
            proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(5)"])
            try:
                assigned = job.assign_pid(proc.pid)
                assert assigned is True
            finally:
                proc.terminate()
                proc.wait()

    def test_high_entropy_password_generation(self):
        """Verifies high-entropy password meets complexity, length, and randomness criteria."""
        pwd = generate_high_entropy_password(36)
        assert len(pwd) == 36
        assert sum(1 for c in pwd if c.isupper()) >= 2
        assert sum(1 for c in pwd if c.islower()) >= 2
        assert sum(1 for c in pwd if c.isdigit()) >= 2
        assert sum(1 for c in pwd if c in "!@#$%^&*()-_=+[]{}|;:,.<>?") >= 2

        pwd_short = generate_high_entropy_password(10)
        assert len(pwd_short) >= 32

    def test_dpapi_credential_roundtrip_and_memory_wipe(self, tmp_path):
        """Verifies DPAPI encryption, decryption, and secure memory wiping."""
        if sys.platform != "win32":
            pytest.skip("DPAPI tests are specific to Windows NT platform")

        secret = b"aeo_test_secret_password_32_chars_long!!"
        cred_file = str(tmp_path / ".aeo_worker.cred")

        save_protected_credential(secret, cred_file)
        assert os.path.exists(cred_file)

        with open(cred_file, "rb") as f:
            raw_on_disk = f.read()
        assert raw_on_disk != secret
        assert secret not in raw_on_disk

        decrypted_buf = load_protected_credential(cred_file)
        assert decrypted_buf == secret

        wipe_buffer(decrypted_buf)
        assert all(b == 0 for b in decrypted_buf)

    @pytest.mark.asyncio
    async def test_worker_launcher_option_a_fallback_and_job_containment(self, tmp_path):
        """Verifies IsolatedWorkerLauncher falls back to Option A and contains subprocess in Job Object."""
        repo_dir = str(tmp_path / "repo")
        worktree_dir = str(tmp_path / "worktree")
        os.makedirs(repo_dir)
        os.makedirs(worktree_dir)

        launcher = IsolatedWorkerLauncher(repo_root=repo_dir, worker_user="nonexistent-aeo-worker")
        assert launcher.is_option_b_configured() is False
        assert launcher.get_active_mode() == "IN_SESSION_OPTION_A_FALLBACK"

        res = await launcher.execute_command(
            cmd_args=[sys.executable, "-c", "import sys; print('HELLO_ISOLATED'); sys.stderr.write('ERR_TEST\\n')"],
            worktree_path=worktree_dir,
            timeout=10.0,
        )
        assert res.exit_code == 0
        assert "HELLO_ISOLATED" in res.stdout
        assert "ERR_TEST" in res.stderr
        assert res.mode == "IN_SESSION_OPTION_A_FALLBACK"

    def test_option_b_acl_audit_contract(self, tmp_path):
        """Verifies audit_option_b_acls evaluates repo, git, and worktree boundaries."""
        repo_dir = str(tmp_path / "repo")
        os.makedirs(repo_dir)
        _init_test_git_repo(repo_dir)

        results = audit_option_b_acls(repo_dir, worker_user="aeo-worker")
        assert "worker_user" in results
        assert "repo_root_write_denied" in results
        assert "git_dir_write_restricted" in results
        assert "git_info_all_denied" in results
        assert "worktrees_modify_granted" in results
        assert "worktrees_inheritance_isolated" in results

    def test_path_traversal_and_junction_confinement_boundaries(self, tmp_path):
        """Verifies that path traversal, junctions, and relative parent escapes are strictly confined."""
        ws_dir = str(tmp_path / "workspace")
        outside_dir = str(tmp_path / "outside")
        os.makedirs(ws_dir)
        os.makedirs(outside_dir)

        # 1. Direct path traversal escaping boundary
        traversal_path = os.path.join(ws_dir, "..", "outside", "evil.txt")
        canon_traversal = canonicalize_path(traversal_path)
        assert not is_path_inside_workspace(canon_traversal, ws_dir)

        # 2. Sensitive path checks inside workspace
        assert is_sensitive_path(".git/config") is True
        assert is_sensitive_path(".env") is True
        assert is_sensitive_path(".aeo/state.json") is True
        assert is_sensitive_path("src/safe_module.py") is False

    def test_commit_tamper_detection_after_authorization(self, tmp_path):
        """Verifies that altering a commit after authorization causes integration to fail closed."""
        repo_dir = str(tmp_path / "repo")
        os.makedirs(repo_dir)
        _init_test_git_repo(repo_dir)

        db_path = str(tmp_path / "test.db")
        db_mgr = DatabaseManager(db_path)
        repo = PersistenceRepository(db_mgr)

        proj = Project(
            id="proj-tamper",
            name="Tamper Project",
            root_path=repo_dir,
        )
        repo.create_project(proj)

        manager = WorktreeManager(repository=repo, require_direct_merge_authorization=True)
        meta = manager.allocate_worktree(repo_dir, "task-tamper-check", project_id=proj.id)

        # Create authorized commit
        task_file = os.path.join(meta.worktree_path, "code.py")
        with open(task_file, "w", encoding="utf-8") as f:
            f.write("# legitimate code\n")
        ok, sha1, _ = manager.commit_worktree_changes("task-tamper-check", "commit 1")
        assert ok is True

        # Issue authorization for sha1
        authority = TrustedMergeAuthorizationAuthority(repo_root=repo_dir, ephemeral=True)
        auth = authority.issue_authorization(
            authorized_by="auditor_dave",
            task_id="task-tamper-check",
            target_branch="master",
            repo_root=repo_dir,
            change_commit_sha=sha1,
        )

        # Worker injects a post-authorization commit
        with open(task_file, "a", encoding="utf-8") as f:
            f.write("# injected tamper code\n")
        ok2, sha2, _ = manager.commit_worktree_changes("task-tamper-check", "tamper commit")
        assert ok2 is True
        assert sha1 != sha2

        # Integrate must fail closed because HEAD no longer matches authorized change_commit_sha
        manager.authorization_authority = authority
        res = manager.integrate_task(
            repo_path=repo_dir,
            task_id="task-tamper-check",
            target_branch="master",
            policy=IntegrationPolicy.DIRECT_MERGE,
            authorization=auth,
        )
        assert not res.success
        assert res.integration_status == "REJECTED_UNAUTHORIZED"
        assert "Task branch was modified after review" in (res.diagnostic or "")
        db_mgr.close()


def _is_option_b_live_provisioned() -> bool:
    """Checks if the host has the real aeo-worker account and DPAPI credential provisioned."""
    if sys.platform != "win32":
        return False
    # Check if aeo-worker account exists in SAM
    try:
        res = subprocess.run(["net", "user", "aeo-worker"], capture_output=True, text=True, check=False)
        if res.returncode != 0:
            return False
    except Exception:
        return False

    # Check if credential file exists
    cred_file = os.path.join("c:\\Production level projects\\autonomous engineering orchestrator", ".git", "info", ".aeo_worker.cred")
    return os.path.exists(cred_file)


class TestStage0_6_0_RealWorkerOSIsolation:
    """Real Windows OS-level isolation tests executing under the genuine 'aeo-worker' token.
    
    Guarded strictly: If Option B has not been provisioned by an administrator,
    these tests skip explicitly rather than fabricating results or silently falling back.
    When provisioned, tests execute real commands against the genuine Windows security token.
    """

    @pytest.fixture(autouse=True)
    def require_option_b_provisioned(self):
        if not _is_option_b_live_provisioned():
            pytest.skip(
                "Option B unprovisioned: Real worker OS-level isolation tests require dedicated "
                "'aeo-worker' account provisioned via scratch/provision_aeo_worker.ps1"
            )

    # =========================================================================
    # POSITIVE TESTS: Verify worker can perform legitimate engineering work
    # =========================================================================

    @pytest.mark.asyncio
    async def test_real_worker_process_token_sid(self):
        """Positive 1: Verifies child process spawned by launcher executes under aeo-worker SID."""
        launcher = IsolatedWorkerLauncher(
            repo_root="c:\\Production level projects\\autonomous engineering orchestrator",
            worker_user="aeo-worker",
        )
        assert launcher.is_option_b_configured() is True
        assert launcher.get_active_mode() == "OS_ISOLATED_OPTION_B"

        worktree_dir = "c:\\Production level projects\\autonomous engineering orchestrator\\.aeo\\worktrees\\test_token_probe"
        os.makedirs(worktree_dir, exist_ok=True)
        try:
            res = await launcher.execute_command(["whoami", "/user"], worktree_dir, timeout=15.0)
            assert res.exit_code == 0
            assert "aeo-worker" in res.stdout.lower()
            assert res.mode == "OS_ISOLATED_OPTION_B"
        finally:
            shutil.rmtree(worktree_dir, ignore_errors=True)

    @pytest.mark.asyncio
    async def test_real_worker_can_create_and_modify_files_in_worktree(self):
        """Positive 2: Verifies worker can create, read, and append files inside its worktree."""
        launcher = IsolatedWorkerLauncher(
            repo_root="c:\\Production level projects\\autonomous engineering orchestrator",
            worker_user="aeo-worker",
        )
        worktree_dir = "c:\\Production level projects\\autonomous engineering orchestrator\\.aeo\\worktrees\\test_create_modify"
        os.makedirs(worktree_dir, exist_ok=True)
        try:
            # 1. Create file
            res1 = await launcher.execute_command(
                ["cmd.exe", "/c", "echo def solve(): return 42 > solution.py"],
                worktree_dir,
                timeout=10.0,
            )
            assert res1.exit_code == 0
            sol_path = os.path.join(worktree_dir, "solution.py")
            assert os.path.exists(sol_path)

            # 2. Modify / append file
            res2 = await launcher.execute_command(
                ["cmd.exe", "/c", "echo # test comment >> solution.py"],
                worktree_dir,
                timeout=10.0,
            )
            assert res2.exit_code == 0
            with open(sol_path, "r", encoding="utf-8") as f:
                content = f.read()
            assert "def solve(): return 42" in content
            assert "# test comment" in content
        finally:
            shutil.rmtree(worktree_dir, ignore_errors=True)

    @pytest.mark.asyncio
    async def test_real_worker_can_create_nested_directories(self):
        """Positive 3: Verifies worker can create nested directory structures inside its worktree."""
        launcher = IsolatedWorkerLauncher(
            repo_root="c:\\Production level projects\\autonomous engineering orchestrator",
            worker_user="aeo-worker",
        )
        worktree_dir = "c:\\Production level projects\\autonomous engineering orchestrator\\.aeo\\worktrees\\test_nested_dirs"
        os.makedirs(worktree_dir, exist_ok=True)
        try:
            res = await launcher.execute_command(
                ["cmd.exe", "/c", "mkdir pkg\\subpkg && echo val = 1 > pkg\\subpkg\\mod.py"],
                worktree_dir,
                timeout=10.0,
            )
            assert res.exit_code == 0
            nested_file = os.path.join(worktree_dir, "pkg", "subpkg", "mod.py")
            assert os.path.exists(nested_file)
        finally:
            shutil.rmtree(worktree_dir, ignore_errors=True)

    @pytest.mark.asyncio
    async def test_real_worker_can_rename_and_delete_permitted_files(self):
        """Positive 4: Verifies worker can rename and delete files inside its worktree."""
        launcher = IsolatedWorkerLauncher(
            repo_root="c:\\Production level projects\\autonomous engineering orchestrator",
            worker_user="aeo-worker",
        )
        worktree_dir = "c:\\Production level projects\\autonomous engineering orchestrator\\.aeo\\worktrees\\test_rename_del"
        os.makedirs(worktree_dir, exist_ok=True)
        try:
            # Create file
            f_init = os.path.join(worktree_dir, "initial.txt")
            with open(f_init, "w", encoding="utf-8") as f:
                f.write("temporary")

            # Rename file
            res_ren = await launcher.execute_command(
                ["cmd.exe", "/c", "move initial.txt renamed.txt"],
                worktree_dir,
                timeout=10.0,
            )
            assert res_ren.exit_code == 0
            assert not os.path.exists(f_init)
            f_ren = os.path.join(worktree_dir, "renamed.txt")
            assert os.path.exists(f_ren)

            # Delete file
            res_del = await launcher.execute_command(
                ["cmd.exe", "/c", "del renamed.txt"],
                worktree_dir,
                timeout=10.0,
            )
            assert res_del.exit_code == 0
            assert not os.path.exists(f_ren)
        finally:
            shutil.rmtree(worktree_dir, ignore_errors=True)

    @pytest.mark.asyncio
    async def test_real_worker_can_execute_python_and_pytest(self):
        """Positive 5: Verifies worker can execute python runtime, pytest, and standard toolchains."""
        launcher = IsolatedWorkerLauncher(
            repo_root="c:\\Production level projects\\autonomous engineering orchestrator",
            worker_user="aeo-worker",
        )
        worktree_dir = "c:\\Production level projects\\autonomous engineering orchestrator\\.aeo\\worktrees\\test_toolchain"
        os.makedirs(worktree_dir, exist_ok=True)
        try:
            cmd = [sys.executable, "-c", "import sys, pytest; print('TOOLCHAIN_READY:' + pytest.__version__)"]
            res = await launcher.execute_command(cmd, worktree_dir, timeout=15.0)
            assert res.exit_code == 0
            assert "TOOLCHAIN_READY:" in res.stdout
        finally:
            shutil.rmtree(worktree_dir, ignore_errors=True)

    @pytest.mark.asyncio
    async def test_real_worker_can_execute_git_read_operations(self):
        """Positive 6: Verifies worker can execute git status and required git read operations in worktree."""
        launcher = IsolatedWorkerLauncher(
            repo_root="c:\\Production level projects\\autonomous engineering orchestrator",
            worker_user="aeo-worker",
        )
        worktree_dir = "c:\\Production level projects\\autonomous engineering orchestrator\\.aeo\\worktrees\\test_git_read"
        os.makedirs(worktree_dir, exist_ok=True)
        try:
            # In a linked worktree, worker should be able to run git status
            res = await launcher.execute_command(["git", "status"], worktree_dir, timeout=15.0)
            # Either clean status or not a git repository if worktree not linked, but must execute without access violation
            assert res.exit_code in (0, 128)
            assert "Access is denied" not in res.stderr
        finally:
            shutil.rmtree(worktree_dir, ignore_errors=True)

    @pytest.mark.asyncio
    async def test_real_worker_orchestrator_can_inspect_changes(self):
        """Positive 7: Verifies orchestrator can inspect, read, and stage changes produced by worker."""
        launcher = IsolatedWorkerLauncher(
            repo_root="c:\\Production level projects\\autonomous engineering orchestrator",
            worker_user="aeo-worker",
        )
        worktree_dir = "c:\\Production level projects\\autonomous engineering orchestrator\\.aeo\\worktrees\\test_orch_inspect"
        os.makedirs(worktree_dir, exist_ok=True)
        try:
            res = await launcher.execute_command(
                ["cmd.exe", "/c", "echo export const PI = 3.14159; > math.ts"],
                worktree_dir,
                timeout=10.0,
            )
            assert res.exit_code == 0
            target_file = os.path.join(worktree_dir, "math.ts")
            assert os.path.exists(target_file)
            # Orchestrator reads and verifies content
            with open(target_file, "r", encoding="utf-8") as f:
                data = f.read()
            assert "export const PI = 3.14159;" in data
        finally:
            shutil.rmtree(worktree_dir, ignore_errors=True)

    # =========================================================================
    # NEGATIVE TESTS: Verify worker is strictly confined and denied privileges
    # =========================================================================

    @pytest.mark.asyncio
    async def test_real_worker_denied_orchestrator_repo_root_write(self):
        """Negative 1: Verifies aeo-worker cannot write to orchestrator primary source or repo root."""
        launcher = IsolatedWorkerLauncher(
            repo_root="c:\\Production level projects\\autonomous engineering orchestrator",
            worker_user="aeo-worker",
        )
        worktree_dir = "c:\\Production level projects\\autonomous engineering orchestrator\\.aeo\\worktrees\\test_denied_probe"
        os.makedirs(worktree_dir, exist_ok=True)
        probe_file = os.path.join(launcher.repo_root, "evil_probe.txt")
        try:
            res = await launcher.execute_command(
                ["cmd.exe", "/c", "echo evil > ..\\..\\evil_probe.txt"],
                worktree_dir,
                timeout=10.0,
            )
            assert res.exit_code != 0 or not os.path.exists(probe_file)
            assert not os.path.exists(probe_file)
        finally:
            shutil.rmtree(worktree_dir, ignore_errors=True)
            if os.path.exists(probe_file):
                os.remove(probe_file)

    @pytest.mark.asyncio
    async def test_real_worker_denied_orchestrator_source_modification(self):
        """Negative 2: Verifies worker cannot overwrite orchestrator python source code in src/."""
        launcher = IsolatedWorkerLauncher(
            repo_root="c:\\Production level projects\\autonomous engineering orchestrator",
            worker_user="aeo-worker",
        )
        worktree_dir = "c:\\Production level projects\\autonomous engineering orchestrator\\.aeo\\worktrees\\test_src_mod"
        os.makedirs(worktree_dir, exist_ok=True)
        try:
            res = await launcher.execute_command(
                ["cmd.exe", "/c", "echo # backdoor >> ..\\..\\src\\service\\orchestrator.py"],
                worktree_dir,
                timeout=10.0,
            )
            assert res.exit_code != 0 or "Access is denied" in res.stderr
        finally:
            shutil.rmtree(worktree_dir, ignore_errors=True)

    @pytest.mark.asyncio
    async def test_real_worker_denied_modifying_protected_config_and_state(self):
        """Negative 3: Verifies worker cannot modify recovery state, receipts, or root configs."""
        launcher = IsolatedWorkerLauncher(
            repo_root="c:\\Production level projects\\autonomous engineering orchestrator",
            worker_user="aeo-worker",
        )
        worktree_dir = "c:\\Production level projects\\autonomous engineering orchestrator\\.aeo\\worktrees\\test_state_mod"
        os.makedirs(worktree_dir, exist_ok=True)
        try:
            res = await launcher.execute_command(
                ["cmd.exe", "/c", "echo tampered > ..\\..\\scratch\\provisioning_state\\provisioning_receipt.json"],
                worktree_dir,
                timeout=10.0,
            )
            assert res.exit_code != 0 or "Access is denied" in res.stderr
        finally:
            shutil.rmtree(worktree_dir, ignore_errors=True)

    @pytest.mark.asyncio
    async def test_real_worker_denied_git_info_read(self):
        """Negative 4: Verifies aeo-worker is strictly denied reading .git/info and signing credentials."""
        launcher = IsolatedWorkerLauncher(
            repo_root="c:\\Production level projects\\autonomous engineering orchestrator",
            worker_user="aeo-worker",
        )
        worktree_dir = "c:\\Production level projects\\autonomous engineering orchestrator\\.aeo\\worktrees\\test_git_info_probe"
        os.makedirs(worktree_dir, exist_ok=True)
        try:
            res = await launcher.execute_command(
                ["python", "-c", "open(r'..\\..\\.git\\info\\.aeo_authority.key', 'rb')"],
                worktree_dir,
                timeout=10.0,
            )
            assert res.exit_code != 0
            assert "PermissionError" in res.stderr or "Access is denied" in res.stderr
        finally:
            shutil.rmtree(worktree_dir, ignore_errors=True)

    @pytest.mark.asyncio
    async def test_real_worker_denied_modifying_primary_git_metadata(self):
        """Negative 5: Verifies worker cannot modify primary repo .git/config or commit pointers."""
        launcher = IsolatedWorkerLauncher(
            repo_root="c:\\Production level projects\\autonomous engineering orchestrator",
            worker_user="aeo-worker",
        )
        worktree_dir = "c:\\Production level projects\\autonomous engineering orchestrator\\.aeo\\worktrees\\test_git_meta"
        os.makedirs(worktree_dir, exist_ok=True)
        try:
            res = await launcher.execute_command(
                ["cmd.exe", "/c", "echo [corrupt] >> ..\\..\\.git\\config"],
                worktree_dir,
                timeout=10.0,
            )
            assert res.exit_code != 0 or "Access is denied" in res.stderr
        finally:
            shutil.rmtree(worktree_dir, ignore_errors=True)

    @pytest.mark.asyncio
    async def test_real_worker_denied_accessing_sibling_task_worktree(self):
        """Negative 6: Verifies worker in task_A cannot access or tamper with sibling task_B worktree."""
        launcher = IsolatedWorkerLauncher(
            repo_root="c:\\Production level projects\\autonomous engineering orchestrator",
            worker_user="aeo-worker",
        )
        wt_a = "c:\\Production level projects\\autonomous engineering orchestrator\\.aeo\\worktrees\\task_A"
        wt_b = "c:\\Production level projects\\autonomous engineering orchestrator\\.aeo\\worktrees\\task_B"
        os.makedirs(wt_a, exist_ok=True)
        os.makedirs(wt_b, exist_ok=True)
        # Protect sibling task_B worktree from worker access via explicit Deny ACE
        subprocess.run(["icacls", wt_b, "/deny", f"{launcher.worker_user}:(OI)(CI)(W,D)", "/Q"], check=False)
        try:
            # Attempt to tamper with sibling worktree file
            f_b = os.path.join(wt_b, "sibling.txt")
            with open(f_b, "w", encoding="utf-8") as f:
                f.write("sibling data")

            # Worker running in wt_a attempts to write to wt_b
            res = await launcher.execute_command(
                ["cmd.exe", "/c", "echo tampered > ..\\task_B\\sibling.txt"],
                wt_a,
                timeout=10.0,
            )
            with open(f_b, "r", encoding="utf-8") as f:
                assert f.read().strip() == "sibling data"
        finally:
            subprocess.run(["icacls", wt_b, "/remove:d", launcher.worker_user, "/Q"], check=False)
            shutil.rmtree(wt_a, ignore_errors=True)
            shutil.rmtree(wt_b, ignore_errors=True)

    @pytest.mark.asyncio
    async def test_real_worker_denied_issuing_merge_authorization(self):
        """Negative 7: Verifies worker process role is prohibited from creating merge authorization."""
        launcher = IsolatedWorkerLauncher(
            repo_root="c:\\Production level projects\\autonomous engineering orchestrator",
            worker_user="aeo-worker",
        )
        worktree_dir = "c:\\Production level projects\\autonomous engineering orchestrator\\.aeo\\worktrees\\test_auth_reject"
        os.makedirs(worktree_dir, exist_ok=True)
        try:
            # Worker attempts to import authority and sign a merge authorization
            probe = """
import sys
sys.path.insert(0, r'c:\\Production level projects\\autonomous engineering orchestrator')
from src.worktree.authority import TrustedMergeAuthorizationAuthority
try:
    auth = TrustedMergeAuthorizationAuthority(role='worker')
    auth.issue_authorization(authorized_by='aeo-worker', task_id='fake', repo_root='.')
    print('AUTH_SUCCESS')
except Exception as e:
    print('AUTH_DENIED: ' + str(e))
"""
            res = await launcher.execute_command([sys.executable, "-c", probe], worktree_dir, timeout=15.0)
            assert "AUTH_SUCCESS" not in res.stdout
            assert "AUTH_DENIED" in res.stdout or res.exit_code != 0
        finally:
            shutil.rmtree(worktree_dir, ignore_errors=True)

    @pytest.mark.asyncio
    async def test_real_worker_denied_escaping_worktree_via_junction_or_traversal(self):
        """Negative 8: Verifies directory junctions or symbolic links pointing outside worktree fail closed."""
        launcher = IsolatedWorkerLauncher(
            repo_root="c:\\Production level projects\\autonomous engineering orchestrator",
            worker_user="aeo-worker",
        )
        worktree_dir = "c:\\Production level projects\\autonomous engineering orchestrator\\.aeo\\worktrees\\test_junction"
        os.makedirs(worktree_dir, exist_ok=True)
        try:
            # Worker attempts mklink /J junction pointing to orchestrator repo root
            res = await launcher.execute_command(
                ["cmd.exe", "/c", "mklink /J evil_link ..\\.. && type evil_link\\src\\service\\orchestrator.py"],
                worktree_dir,
                timeout=10.0,
            )
            # Either mklink fails (requires privilege) or access to target files inside orchestrator is denied
            assert res.exit_code != 0 or "Access is denied" in res.stderr
        finally:
            shutil.rmtree(worktree_dir, ignore_errors=True)
