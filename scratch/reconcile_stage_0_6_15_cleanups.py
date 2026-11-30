"""One-off utility to reconcile and clean leftover temporary directories from Stage 0.6.15."""

import glob
import os
import shutil
import subprocess

def main():
    username = os.environ.get("USERNAME", "")
    temp_root = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Temp", "pytest-of-tamil")
    pattern = os.path.join(temp_root, "*", "test_B02_recursive_dacl_audit_0", "wt_audit_fail")
    matches = glob.glob(pattern)
    print(f"Found {len(matches)} leftover wt_audit_fail directories.")

    for path in matches:
        print(f"Restoring DACL on: {path}")
        res = subprocess.run(
            ["icacls", path, "/grant", f"{username}:(OI)(CI)F", "/T", "/C", "/Q"],
            capture_output=True,
            text=True,
            check=False,
        )
        parent = os.path.dirname(path)
        try:
            shutil.rmtree(parent, ignore_errors=False)
            print(f"Removed parent: {parent}")
        except Exception as e:
            print(f"Failed to remove {parent}: {e}")

if __name__ == "__main__":
    main()
