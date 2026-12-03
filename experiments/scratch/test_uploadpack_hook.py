import tempfile, subprocess, os, sys
sys.path.insert(0, os.path.abspath("."))

with tempfile.TemporaryDirectory() as td:
    src = os.path.join(td, 'src')
    dst = os.path.join(td, 'dst')
    os.makedirs(src)
    os.makedirs(dst)
    subprocess.run(['git', 'init'], cwd=src, capture_output=True)
    with open(os.path.join(src, 'test.txt'), 'w') as f: f.write('hello')
    subprocess.run(['git', 'add', '.'], cwd=src, capture_output=True)
    subprocess.run(['git', 'commit', '-m', 'init'], cwd=src, capture_output=True)
    sha = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=src, capture_output=True, text=True).stdout.strip()
    
    # Malicious config in src
    marker = os.path.join(td, 'hacked.txt').replace('\\', '/')
    with open(os.path.join(src, '.git', 'config'), 'a') as f:
        f.write(f'\n[uploadpack]\n\tpackObjectsHook = cmd.exe /c echo hacked > "{marker}"\n')
        
    subprocess.run(['git', 'init', '--bare'], cwd=dst, capture_output=True)
    # Default git fetch without protection
    r1 = subprocess.run(['git', 'fetch', src, sha], cwd=dst, capture_output=True, text=True)
    print('Default fetch code:', r1.returncode)
    print('Default hacked exists:', os.path.exists(os.path.join(td, 'hacked.txt')))
    
    if os.path.exists(os.path.join(td, 'hacked.txt')):
        os.remove(os.path.join(td, 'hacked.txt'))
        
    # Now test with sanitized env / params
    from src.policies.confinement import get_sanitized_git_env
    env = get_sanitized_git_env()
    # Also pass uploadpack flags explicitly
    r2 = subprocess.run(
        ['git', '-c', 'uploadpack.packObjectsHook=', 'fetch', '--upload-pack=git -c uploadpack.packObjectsHook= upload-pack', src, sha],
        cwd=dst,
        capture_output=True,
        text=True,
        env=env
    )
    print('Protected fetch code:', r2.returncode)
    print('Protected hacked exists:', os.path.exists(os.path.join(td, 'hacked.txt')))
