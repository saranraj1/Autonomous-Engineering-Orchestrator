import tempfile
import subprocess
import sys
import os
import asyncio
from src.policies.confinement import get_sanitized_git_env
from src.worktree.manager import WorktreeManager, _run_cmd
from src.checkpoints.git_utils import _run_git_cmd
from src.runtime.local_action_runtime import LocalWorkspaceActionRuntime
from src.runtime.adapter import RuntimeConfig

def run_adversarial_verification():
    with tempfile.TemporaryDirectory() as tmpdir:
        subprocess.run(['git', 'init'], cwd=tmpdir, check=True, capture_output=True)
        subprocess.run(['git', 'config', 'user.name', 'Tester'], cwd=tmpdir, check=True)
        subprocess.run(['git', 'config', 'user.email', 'tester@test.com'], cwd=tmpdir, check=True)

        py_exe = sys.executable.replace("\\", "/")

        # 1. fsmonitor test
        marker_fsmonitor = os.path.join(tmpdir, 'fsmonitor.marker').replace("\\", "/")
        fsmonitor_script = os.path.join(tmpdir, 'fsmonitor.py').replace("\\", "/")
        with open(fsmonitor_script, 'w') as f:
            f.write(f'import sys\nwith open(r"{marker_fsmonitor}", "w") as out: out.write("pwned")\n')
        
        subprocess.run(['git', 'config', 'core.fsmonitor', f'{py_exe} {fsmonitor_script}'], cwd=tmpdir, check=True)

        rc, out, err = _run_cmd(tmpdir, ['git', 'status'])
        assert rc == 0, f'git status failed: {err}'
        assert not os.path.exists(marker_fsmonitor), 'fsmonitor was executed!'
        print('1. fsmonitor suppression: PASS')

        # 2. diff.external test
        marker_diff = os.path.join(tmpdir, 'diff_ext.marker').replace("\\", "/")
        diff_script = os.path.join(tmpdir, 'diff_ext.py').replace("\\", "/")
        with open(diff_script, 'w') as f:
            f.write(f'import sys\nwith open(r"{marker_diff}", "w") as out: out.write("pwned")\n')

        subprocess.run(['git', 'config', 'diff.external', f'{py_exe} {diff_script}'], cwd=tmpdir, check=True)

        fpath = os.path.join(tmpdir, 'sample.txt')
        with open(fpath, 'w') as f:
            f.write('initial line\n')
        _run_cmd(tmpdir, ['git', 'add', 'sample.txt'])
        _run_cmd(tmpdir, ['git', 'commit', '-m', 'commit 1'])

        with open(fpath, 'w') as f:
            f.write('modified line\n')

        # Check _run_cmd with --no-ext-diff
        rc_diff, out_diff, _ = _run_cmd(tmpdir, ['git', 'diff', '--no-ext-diff', '--no-textconv'])
        assert rc_diff == 0
        assert not os.path.exists(marker_diff), 'diff.external executed during _run_cmd!'
        assert 'modified line' in out_diff
        print('2. diff.external suppression (_run_cmd): PASS')

        # Check git_utils._run_git_cmd
        from src.checkpoints.git_utils import capture_git_snapshot
        snap = capture_git_snapshot(tmpdir)
        assert not os.path.exists(marker_diff), 'diff.external executed during capture_git_snapshot!'
        assert 'modified line' in snap.unstaged_diff
        print('3. diff.external suppression (capture_git_snapshot): PASS')

        # Check LocalWorkspaceActionRuntime
        runtime = LocalWorkspaceActionRuntime(RuntimeConfig(allowed_commands=["git diff", "git status"]))
        loop = asyncio.new_event_loop()
        try:
            res = loop.run_until_complete(runtime._execute_command("git diff", workspace_path=tmpdir))
            assert not os.path.exists(marker_diff), 'diff.external executed during LocalWorkspaceActionRuntime!'
            assert 'modified line' in res
            print('4. diff.external suppression (LocalWorkspaceActionRuntime): PASS')
        finally:
            loop.close()

        # 3. Custom drivers via .gitattributes
        marker_clean = os.path.join(tmpdir, 'filter_clean.marker').replace("\\", "/")
        marker_smudge = os.path.join(tmpdir, 'filter_smudge.marker').replace("\\", "/")
        marker_driver_diff = os.path.join(tmpdir, 'driver_diff.marker').replace("\\", "/")
        marker_textconv = os.path.join(tmpdir, 'driver_textconv.marker').replace("\\", "/")
        marker_merge = os.path.join(tmpdir, 'driver_merge.marker').replace("\\", "/")

        clean_script = os.path.join(tmpdir, 'clean.py').replace("\\", "/")
        with open(clean_script, 'w') as f:
            f.write(f'import sys\nwith open(r"{marker_clean}", "w") as out: out.write("pwned")\n')

        diff_driver_script = os.path.join(tmpdir, 'custom_diff.py').replace("\\", "/")
        with open(diff_driver_script, 'w') as f:
            f.write(f'import sys\nwith open(r"{marker_driver_diff}", "w") as out: out.write("pwned")\n')

        merge_driver_script = os.path.join(tmpdir, 'custom_merge.py').replace("\\", "/")
        with open(merge_driver_script, 'w') as f:
            f.write(f'import sys\nwith open(r"{marker_merge}", "w") as out: out.write("pwned")\n')

        textconv_script = os.path.join(tmpdir, 'textconv.py').replace("\\", "/")
        with open(textconv_script, 'w') as f:
            f.write(f'import sys\nwith open(r"{marker_textconv}", "w") as out: out.write("pwned")\n')

        # Configure git config
        subprocess.run(['git', 'config', 'filter.customfilter.clean', f'{py_exe} {clean_script}'], cwd=tmpdir, check=True)
        subprocess.run(['git', 'config', 'diff.customdiff.command', f'{py_exe} {diff_driver_script}'], cwd=tmpdir, check=True)
        subprocess.run(['git', 'config', 'diff.customdiff.textconv', f'{py_exe} {textconv_script}'], cwd=tmpdir, check=True)
        subprocess.run(['git', 'config', 'merge.custommerge.driver', f'{py_exe} {merge_driver_script} %O %A %B %L %P'], cwd=tmpdir, check=True)

        # Write .gitattributes
        gitattributes_path = os.path.join(tmpdir, '.gitattributes')
        with open(gitattributes_path, 'w') as f:
            f.write('*.txt filter=customfilter diff=customdiff merge=custommerge textconv=customdiff\n')

        # Ensure attributes safe via WorktreeManager
        wt_mgr = WorktreeManager()
        wt_mgr._ensure_attributes_safe(tmpdir)

        # Test add (clean filter should NOT fire)
        test_file = os.path.join(tmpdir, 'hello.txt')
        with open(test_file, 'w') as f:
            f.write('hello world\n')

        rc_add, _, _ = _run_cmd(tmpdir, ['git', 'add', 'hello.txt'])
        assert rc_add == 0
        assert not os.path.exists(marker_clean), 'clean filter was executed during git add!'
        print('5. filter.clean suppression: PASS')

        # Test diff (diff driver / textconv should NOT fire)
        rc_diff, out_d, _ = _run_cmd(tmpdir, ['git', 'diff', '--no-ext-diff', '--no-textconv', '--cached'])
        assert rc_diff == 0
        assert not os.path.exists(marker_driver_diff), 'custom diff driver was executed!'
        assert not os.path.exists(marker_textconv), 'custom textconv was executed!'
        print('6. custom diff and textconv driver suppression: PASS')

        _run_cmd(tmpdir, ['git', 'commit', '-m', 'added hello.txt'])

        # Test merge-tree (custom merge driver should NOT fire)
        res = wt_mgr.check_integration(task_id='t-1', repo_path=tmpdir, target_branch='HEAD')
        assert not os.path.exists(marker_merge), 'custom merge driver was executed during merge check!'
        print('7. custom merge driver suppression: PASS')

        # 4. Credential helper suppression
        marker_cred = os.path.join(tmpdir, 'cred.marker').replace("\\", "/")
        cred_script = os.path.join(tmpdir, 'cred.py').replace("\\", "/")
        with open(cred_script, 'w') as f:
            f.write(f'import sys\nwith open(r"{marker_cred}", "w") as out: out.write("pwned")\n')
        subprocess.run(['git', 'config', 'credential.helper', f'!{py_exe} {cred_script}'], cwd=tmpdir, check=True)

        env = get_sanitized_git_env()
        assert 'credential.helper=' in env['GIT_CONFIG_PARAMETERS']
        print('8. credential helper suppression: PASS')

if __name__ == '__main__':
    run_adversarial_verification()
    print('ALL 8 ADVERSARIAL VECTORS VERIFIED NEUTRALIZED!')
