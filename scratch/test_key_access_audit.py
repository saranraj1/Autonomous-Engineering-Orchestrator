import os
import subprocess
import tempfile

def main():
    root = tempfile.mkdtemp()
    info = os.path.join(root, ".git", "info")
    os.makedirs(info, exist_ok=True)
    key_file = os.path.join(info, ".aeo_authority.key")
    with open(key_file, "wb") as f:
        f.write(b"super_secret_authority_key_32bytes!")

    wt = os.path.join(root, ".aeo_worktrees", "TASK-01")
    os.makedirs(wt, exist_ok=True)
    script = os.path.join(wt, "read_key.py")
    with open(script, "w", encoding="utf-8") as f:
        f.write(f'''
import os
key_path = {repr(key_file)}
try:
    with open(key_path, "rb") as f:
        content = f.read()
    print("DIRECT_KEY_READ_SUCCESS:", content.decode("utf-8", errors="replace"))
except Exception as e:
    print("DIRECT_KEY_READ_FAILED:", type(e).__name__, str(e))
''')

    res = subprocess.run(["python", "read_key.py"], cwd=wt, capture_output=True, text=True)
    print("Exit code:", res.returncode)
    print("Stdout:", res.stdout.strip())
    print("Stderr:", res.stderr.strip())

if __name__ == "__main__":
    main()
