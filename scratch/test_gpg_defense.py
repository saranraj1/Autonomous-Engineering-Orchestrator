import tempfile
import subprocess
import sys
import os

with tempfile.TemporaryDirectory() as tmp:
    marker_gpg = os.path.join(tmp, 'marker_gpg.txt').replace('\\', '/')
    gpg_bat = os.path.join(tmp, 'gpg_mock.bat')
    with open(gpg_bat, 'w') as f:
        f.write(f'@echo off\necho pwned > "{marker_gpg}"\nexit /b 0\n')

    subprocess.run(['git', 'init'], cwd=tmp, check=True, capture_output=True)
    subprocess.run(['git', 'config', 'user.name', 'Tester'], cwd=tmp, check=True)
    subprocess.run(['git', 'config', 'user.email', 'tester@test.com'], cwd=tmp, check=True)
    subprocess.run(['git', 'config', 'commit.gpgsign', 'true'], cwd=tmp, check=True)
    subprocess.run(['git', 'config', 'gpg.program', gpg_bat], cwd=tmp, check=True)

    with open(os.path.join(tmp, 'file.txt'), 'w') as f: f.write('1\n')
    subprocess.run(['git', 'add', 'file.txt'], cwd=tmp, check=True)

    env = os.environ.copy()
    env["GIT_CONFIG_PARAMETERS"] = "'commit.gpgsign=false' 'tag.gpgsign=false' 'gpg.program=true'"
    res = subprocess.run(['git', 'commit', '-m', 'test'], cwd=tmp, env=env, capture_output=True, text=True)
    print('commit exit code:', res.returncode)
    print('marker exists?', os.path.exists(marker_gpg))
