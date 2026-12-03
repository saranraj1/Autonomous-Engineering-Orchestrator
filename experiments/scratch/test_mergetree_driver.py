import tempfile
import subprocess
import sys
import os

with tempfile.TemporaryDirectory() as tmp:
    py_exe = sys.executable.replace('\\', '/')
    marker_merge = os.path.join(tmp, 'marker_merge.txt').replace('\\', '/')
    merge_script = os.path.join(tmp, 'merge.py').replace('\\', '/')
    with open(merge_script, 'w') as f:
        f.write(f'import sys\nwith open(r"{marker_merge}", "w") as f: f.write("pwned")\n')

    subprocess.run(['git', 'init'], cwd=tmp, check=True, capture_output=True)
    subprocess.run(['git', 'config', 'user.name', 'Tester'], cwd=tmp, check=True)
    subprocess.run(['git', 'config', 'user.email', 'tester@test.com'], cwd=tmp, check=True)
    subprocess.run(['git', 'config', 'merge.custom.driver', f'{py_exe} {merge_script} %O %A %B %L %P'], cwd=tmp, check=True)
    with open(os.path.join(tmp, '.gitattributes'), 'w') as f:
        f.write('*.txt merge=custom\n')

    with open(os.path.join(tmp, 'file.txt'), 'w') as f:
        f.write('initial\n')
    subprocess.run(['git', 'add', 'file.txt'], cwd=tmp, check=True)
    subprocess.run(['git', 'commit', '-m', 'base'], cwd=tmp, check=True)

    # Branch 1
    subprocess.run(['git', 'checkout', '-b', 'br1'], cwd=tmp, check=True)
    with open(os.path.join(tmp, 'file.txt'), 'w') as f:
        f.write('br1 change\n')
    subprocess.run(['git', 'commit', '-am', 'br1'], cwd=tmp, check=True)

    # Branch 2
    subprocess.run(['git', 'checkout', 'master'], cwd=tmp, check=True)
    subprocess.run(['git', 'checkout', '-b', 'br2'], cwd=tmp, check=True)
    with open(os.path.join(tmp, 'file.txt'), 'w') as f:
        f.write('br2 change\n')
    subprocess.run(['git', 'commit', '-am', 'br2'], cwd=tmp, check=True)

    # Run git merge-tree --write-tree
    res = subprocess.run(['git', 'merge-tree', '--write-tree', 'br1', 'br2'], cwd=tmp, capture_output=True, text=True)
    print('merge-tree exit code:', res.returncode)
    print('merge-tree output:', res.stdout)
    print('merge marker exists after merge-tree?', os.path.exists(marker_merge))

    # Test with GIT_CONFIG_PARAMETERS overriding merge.custom.driver
    if os.path.exists(marker_merge): os.remove(marker_merge)
    env = os.environ.copy()
    env['GIT_CONFIG_PARAMETERS'] = "'merge.custom.driver=' 'merge.custom.name='"
    res2 = subprocess.run(['git', 'merge-tree', '--write-tree', 'br1', 'br2'], cwd=tmp, env=env, capture_output=True, text=True)
    print('merge marker with GIT_CONFIG_PARAMETERS exists?', os.path.exists(marker_merge))
