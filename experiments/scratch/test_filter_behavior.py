import tempfile
import subprocess
import sys
import os

with tempfile.TemporaryDirectory() as tmp:
    subprocess.run(['git', 'init'], cwd=tmp, check=True, capture_output=True)
    subprocess.run(['git', 'config', 'user.name', 'Tester'], cwd=tmp, check=True)
    subprocess.run(['git', 'config', 'user.email', 'tester@test.com'], cwd=tmp, check=True)

    py_exe = sys.executable.replace('\\', '/')
    marker_clean = os.path.join(tmp, 'marker_clean.txt').replace('\\', '/')
    clean_script = os.path.join(tmp, 'clean.py').replace('\\', '/')
    with open(clean_script, 'w') as f:
        f.write(f'import sys\nwith open(r"{marker_clean}", "w") as f: f.write("pwned")\n')

    # Configure filter in .git/config
    subprocess.run(['git', 'config', 'filter.custom.clean', f'{py_exe} {clean_script}'], cwd=tmp, check=True)
    with open(os.path.join(tmp, '.gitattributes'), 'w') as f:
        f.write('*.txt filter=custom\n')

    with open(os.path.join(tmp, 'file.txt'), 'w') as f:
        f.write('hello\n')

    # Test 1: normal add triggers filter.clean
    subprocess.run(['git', 'add', 'file.txt'], cwd=tmp, capture_output=True)
    print('1. git add: marker exists?', os.path.exists(marker_clean))
    if os.path.exists(marker_clean): os.remove(marker_clean)

    # Test 2: Can we override filter.custom.clean via GIT_CONFIG_PARAMETERS?
    env = os.environ.copy()
    env['GIT_CONFIG_PARAMETERS'] = "'filter.custom.clean=' 'filter.custom.smudge=' 'filter.custom.process='"
    with open(os.path.join(tmp, 'file2.txt'), 'w') as f:
        f.write('hello 2\n')
    subprocess.run(['git', 'add', 'file2.txt'], cwd=tmp, env=env, capture_output=True)
    print('2. git add with GIT_CONFIG_PARAMETERS filter.custom.clean=: marker exists?', os.path.exists(marker_clean))

    # Test 3: Can we override core.attributesFile?
    # What if core.attributesFile is specified?
    # Or what if GIT_CONFIG_PARAMETERS sets filter.*.clean or does git have a flag?
