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

    # Subdirectory .gitattributes
    os.makedirs(os.path.join(tmp, 'subdir'), exist_ok=True)
    with open(os.path.join(tmp, 'subdir', '.gitattributes'), 'w') as f:
        f.write('*.txt filter=custom\n')

    with open(os.path.join(tmp, 'subdir', 'test.txt'), 'w') as f:
        f.write('hello\n')

    # Create a custom attributes file
    custom_attr = os.path.join(tmp, 'safe_attributes').replace('\\', '/')
    with open(custom_attr, 'w') as f:
        f.write('* -filter !diff !merge -textconv\n')

    # Test: core.attributesFile via GIT_CONFIG_PARAMETERS
    env = os.environ.copy()
    env['GIT_CONFIG_PARAMETERS'] = f"'core.attributesFile={custom_attr}'"
    subprocess.run(['git', 'add', 'subdir/test.txt'], cwd=tmp, env=env, capture_output=True)
    print('core.attributesFile suppresses subdir .gitattributes? marker exists?', os.path.exists(marker_clean))
