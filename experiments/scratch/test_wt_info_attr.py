import tempfile
import subprocess
import sys
import os

with tempfile.TemporaryDirectory() as tmp1, tempfile.TemporaryDirectory() as tmp2:
    py_exe = sys.executable.replace('\\', '/')
    marker_clean = os.path.join(tmp1, 'marker_clean.txt').replace('\\', '/')
    clean_script = os.path.join(tmp1, 'clean.py').replace('\\', '/')
    with open(clean_script, 'w') as f:
        f.write(f'import sys\nwith open(r"{marker_clean}", "w") as f: f.write("pwned")\n')

    subprocess.run(['git', 'init'], cwd=tmp1, check=True, capture_output=True)
    subprocess.run(['git', 'config', 'user.name', 'Tester'], cwd=tmp1, check=True)
    subprocess.run(['git', 'config', 'user.email', 'tester@test.com'], cwd=tmp1, check=True)
    subprocess.run(['git', 'config', 'filter.custom.clean', f'{py_exe} {clean_script}'], cwd=tmp1, check=True)
    with open(os.path.join(tmp1, '.gitattributes'), 'w') as f:
        f.write('*.txt filter=custom\n')
    subprocess.run(['git', 'add', '.gitattributes'], cwd=tmp1, check=True)
    subprocess.run(['git', 'commit', '-m', 'add gitattributes'], cwd=tmp1, check=True)

    wt_path = os.path.join(tmp2, 'wt')
    subprocess.run(['git', 'worktree', 'add', '-b', 'task-1', wt_path], cwd=tmp1, check=True, capture_output=True)

    gitdir = subprocess.run(['git', 'rev-parse', '--git-dir'], cwd=wt_path, capture_output=True, text=True).stdout.strip()

    # Case 1: WITHOUT wt_info_attr
    if os.path.exists(marker_clean): os.remove(marker_clean)
    with open(os.path.join(wt_path, 'test1.txt'), 'w') as f: f.write('hello 1\n')
    subprocess.run(['git', 'add', 'test1.txt'], cwd=wt_path, capture_output=True)
    print('WITHOUT wt_info_attr: marker exists?', os.path.exists(marker_clean))

    # Case 2: WITH wt_info_attr in .git/worktrees/wt/info/attributes
    if os.path.exists(marker_clean): os.remove(marker_clean)
    wt_info_attr = os.path.join(gitdir, 'info', 'attributes')
    os.makedirs(os.path.dirname(wt_info_attr), exist_ok=True)
    with open(wt_info_attr, 'w') as f:
        f.write('* -filter !diff !merge -textconv\n')

    with open(os.path.join(wt_path, 'test2.txt'), 'w') as f: f.write('hello 2\n')
    subprocess.run(['git', 'add', 'test2.txt'], cwd=wt_path, capture_output=True)
    print('WITH wt_info_attr in gitdir: marker exists?', os.path.exists(marker_clean))
