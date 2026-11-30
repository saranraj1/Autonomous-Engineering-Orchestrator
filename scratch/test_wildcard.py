import tempfile
import subprocess
import sys
import os

with tempfile.TemporaryDirectory() as tmp:
    py_exe = sys.executable.replace('\\', '/')
    marker = os.path.join(tmp, 'marker.txt').replace('\\', '/')
    script = os.path.join(tmp, 'clean.py').replace('\\', '/')
    with open(script, 'w') as f: f.write(f'import sys\nwith open(r"{marker}", "w") as f: f.write("pwned")\n')
    subprocess.run(['git', 'init'], cwd=tmp, check=True, capture_output=True)
    subprocess.run(['git', 'config', 'filter.arbitraryname.clean', f'{py_exe} {script}'], cwd=tmp, check=True)
    with open(os.path.join(tmp, '.gitattributes'), 'w') as f: f.write('*.txt filter=arbitraryname\n')
    with open(os.path.join(tmp, 'file.txt'), 'w') as f: f.write('hi\n')
    env = os.environ.copy()
    env['GIT_CONFIG_PARAMETERS'] = "'filter.*.clean='"
    subprocess.run(['git', 'add', 'file.txt'], cwd=tmp, env=env, capture_output=True)
    print('filter.* wildcard marker exists?', os.path.exists(marker))
