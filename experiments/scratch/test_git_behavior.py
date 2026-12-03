import tempfile
import subprocess
import sys
import os

with tempfile.TemporaryDirectory() as tmp:
    subprocess.run(['git', 'init'], cwd=tmp, check=True, capture_output=True)
    subprocess.run(['git', 'config', 'user.name', 'Tester'], cwd=tmp, check=True)
    subprocess.run(['git', 'config', 'user.email', 'tester@test.com'], cwd=tmp, check=True)
    
    # Configure custom diff driver in .git/config
    marker_diff = os.path.join(tmp, 'marker_diff.txt').replace('\\', '/')
    py_exe = sys.executable.replace('\\', '/')
    diff_script = os.path.join(tmp, 'diff.py').replace('\\', '/')
    with open(diff_script, 'w') as f:
        f.write(f'import sys\nwith open(r"{marker_diff}", "w") as f: f.write("pwned")\n')
    
    subprocess.run(['git', 'config', 'diff.custom.command', f'{py_exe} {diff_script}'], cwd=tmp, check=True)
    with open(os.path.join(tmp, '.gitattributes'), 'w') as f:
        f.write('*.txt diff=custom\n')
    
    with open(os.path.join(tmp, 'test.txt'), 'w') as f:
        f.write('line1\n')
    subprocess.run(['git', 'add', 'test.txt'], cwd=tmp, check=True, capture_output=True)
    subprocess.run(['git', 'commit', '-m', 'c1'], cwd=tmp, check=True, capture_output=True)
    
    with open(os.path.join(tmp, 'test.txt'), 'w') as f:
        f.write('line2\n')
    
    # Test 1: git diff without flags -> should trigger marker
    res1 = subprocess.run(['git', 'diff'], cwd=tmp, capture_output=True, text=True)
    print('1. git diff (no flags): marker exists?', os.path.exists(marker_diff))
    if os.path.exists(marker_diff): os.remove(marker_diff)
    
    # Test 2: git diff --no-ext-diff
    res2 = subprocess.run(['git', 'diff', '--no-ext-diff'], cwd=tmp, capture_output=True, text=True)
    print('2. git diff --no-ext-diff: marker exists?', os.path.exists(marker_diff))
    if os.path.exists(marker_diff): os.remove(marker_diff)

    # Test 3: textconv
    marker_conv = os.path.join(tmp, 'marker_conv.txt').replace('\\', '/')
    conv_script = os.path.join(tmp, 'conv.py').replace('\\', '/')
    with open(conv_script, 'w') as f:
        f.write(f'import sys\nwith open(r"{marker_conv}", "w") as f: f.write("pwned")\n')
    subprocess.run(['git', 'config', 'diff.custom.textconv', f'{py_exe} {conv_script}'], cwd=tmp, check=True)

    # Test without flags -> should trigger textconv
    res3 = subprocess.run(['git', 'diff'], cwd=tmp, capture_output=True, text=True)
    print('3. git diff (no flags) with textconv: marker exists?', os.path.exists(marker_conv))
    if os.path.exists(marker_conv): os.remove(marker_conv)

    # Test with --no-textconv
    res4 = subprocess.run(['git', 'diff', '--no-textconv'], cwd=tmp, capture_output=True, text=True)
    print('4. git diff --no-textconv: marker exists?', os.path.exists(marker_conv))
    if os.path.exists(marker_conv): os.remove(marker_conv)
