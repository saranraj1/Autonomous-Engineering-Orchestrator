import tempfile
import subprocess
import sys
import os

with tempfile.TemporaryDirectory() as tmp:
    py_exe = sys.executable.replace('\\', '/')
    marker_clean = os.path.join(tmp, 'marker_clean.txt').replace('\\', '/')
    clean_script = os.path.join(tmp, 'clean.py').replace('\\', '/')
    with open(clean_script, 'w') as f:
        f.write(f'import sys\nwith open(r"{marker_clean}", "w") as f: f.write("pwned")\n')

    subprocess.run(['git', 'init'], cwd=tmp, check=True, capture_output=True)
    subprocess.run(['git', 'config', 'user.name', 'Tester'], cwd=tmp, check=True)
    subprocess.run(['git', 'config', 'user.email', 'tester@test.com'], cwd=tmp, check=True)
    subprocess.run(['git', 'config', 'filter.custom.clean', f'{py_exe} {clean_script}'], cwd=tmp, check=True)
    with open(os.path.join(tmp, '.gitattributes'), 'w') as f:
        f.write('*.txt filter=custom\n')
    subprocess.run(['git', 'add', '.gitattributes'], cwd=tmp, check=True)
    subprocess.run(['git', 'commit', '-m', 'add gitattributes'], cwd=tmp, check=True)

    with open(os.path.join(tmp, 'test.txt'), 'w') as f:
        f.write('hello\n')

    # Can we set GIT_INDEX_FILE, GIT_DIR, or GIT_CONFIG_PARAMETERS?
    # What if we pass -c filter.custom.clean= ?
    # What if GIT_CONFIG_PARAMETERS has 'filter.custom.clean=cat'?
    # But we don't know the filter name!
    # Does Git have an internal configuration or flag to disable all filters?
    # Let's check git config options for filter!
