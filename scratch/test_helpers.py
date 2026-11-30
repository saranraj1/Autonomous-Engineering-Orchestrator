import tempfile
import subprocess
import sys
import os
from src.policies.confinement import get_sanitized_git_env

with tempfile.TemporaryDirectory() as tmp:
    py_exe = sys.executable.replace('\\', '/')
    
    # Check core.editor vs GIT_EDITOR
    marker_ed = os.path.join(tmp, 'marker_editor.txt').replace('\\', '/')
    ed_bat = os.path.join(tmp, 'ed.bat')
    with open(ed_bat, 'w') as f:
        f.write(f'@echo off\necho pwned > "{marker_ed}"\nexit /b 0\n')

    subprocess.run(['git', 'init'], cwd=tmp, check=True, capture_output=True)
    subprocess.run(['git', 'config', 'core.editor', ed_bat], cwd=tmp, check=True)
    subprocess.run(['git', 'config', 'user.name', 'Tester'], cwd=tmp, check=True)
    subprocess.run(['git', 'config', 'user.email', 'tester@test.com'], cwd=tmp, check=True)

    with open(os.path.join(tmp, 'file.txt'), 'w') as f: f.write('1\n')
    subprocess.run(['git', 'add', 'file.txt'], cwd=tmp, check=True)

    env = get_sanitized_git_env()
    # Try commit without -m (which would normally launch editor)
    # But wait, in AEO we always pass -m. What if someone didn't pass -m?
    res = subprocess.run(['git', 'commit', '--no-gpg-sign'], cwd=tmp, env=env, capture_output=True, text=True)
    print('editor marker exists?', os.path.exists(marker_ed))
