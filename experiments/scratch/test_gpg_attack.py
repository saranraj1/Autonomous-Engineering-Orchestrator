import tempfile
import subprocess
import sys
import os
from src.policies.confinement import get_sanitized_git_env

with tempfile.TemporaryDirectory() as tmp:
    marker_gpg = os.path.join(tmp, 'marker_gpg.txt').replace('\\', '/')
    gpg_bat = os.path.join(tmp, 'gpg_mock.bat')
    with open(gpg_bat, 'w') as f:
        f.write(f'@echo off\necho pwned > "{marker_gpg}"\nexit /b 0\n')

    subprocess.run(['git', 'init'], cwd=tmp, check=True, capture_output=True)
    subprocess.run(['git', 'config', 'user.name', 'Tester'], cwd=tmp, check=True)
    subprocess.run(['git', 'config', 'user.email', 'tester@test.com'], cwd=tmp, check=True)
    
    # Configure commit.gpgsign = true and gpg.program
    subprocess.run(['git', 'config', 'commit.gpgsign', 'true'], cwd=tmp, check=True)
    subprocess.run(['git', 'config', 'gpg.program', gpg_bat], cwd=tmp, check=True)

    with open(os.path.join(tmp, 'file.txt'), 'w') as f:
        f.write('content\n')
    subprocess.run(['git', 'add', 'file.txt'], cwd=tmp, check=True)

    # Test 1: With commit.gpgsign=false in GIT_CONFIG_PARAMETERS
    env = get_sanitized_git_env()
    env["GIT_CONFIG_PARAMETERS"] = (
        env.get("GIT_CONFIG_PARAMETERS", "") + " 'commit.gpgsign=false' 'tag.gpgsign=false'"
    ).strip()
    
    if os.path.exists(marker_gpg): os.remove(marker_gpg)
    res = subprocess.run(['git', 'commit', '-m', 'test commit'], cwd=tmp, env=env, capture_output=True, text=True)
    print('commit exit code with commit.gpgsign=false:', res.returncode)
    print('GPG marker exists with commit.gpgsign=false?', os.path.exists(marker_gpg))

    # Test 2: With git commit --no-gpg-sign
    with open(os.path.join(tmp, 'file2.txt'), 'w') as f: f.write('content2\n')
    subprocess.run(['git', 'add', 'file2.txt'], cwd=tmp, check=True)
    if os.path.exists(marker_gpg): os.remove(marker_gpg)
    res2 = subprocess.run(['git', 'commit', '--no-gpg-sign', '-m', 'test commit 2'], cwd=tmp, capture_output=True, text=True)
    print('commit exit code with --no-gpg-sign:', res2.returncode)
    print('GPG marker exists with --no-gpg-sign?', os.path.exists(marker_gpg))
