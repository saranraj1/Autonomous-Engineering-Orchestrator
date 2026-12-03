"""
Comprehensive empirical test of NTFS filesystem behavior and permissions.
Tests all 14 operations under disposable directory structures.
"""

import os
import shutil
import subprocess
import tempfile
from pathlib import Path


def run_cmd(cmd: list[str]) -> tuple[str, str, int]:
    res = subprocess.run(cmd, capture_output=True, text=True)
    return res.stdout.strip(), res.stderr.strip(), res.returncode


def apply_icacls_deny(path: Path, rights_str: str, inherit: bool = True):
    flags = "(OI)(CI)" if inherit else ""
    cmd = ["icacls", str(path), "/deny", f"*S-1-1-0:{flags}{rights_str}"]
    run_cmd(cmd)


def remove_icacls_deny(path: Path):
    cmd = ["icacls", str(path), "/remove:d", "*S-1-1-0"]
    run_cmd(cmd)


def test_14_operations(target_dir: Path, description: str) -> dict:
    results = {}

    # Target files already prepared before deny was applied
    test_file = target_dir / "existing_file.txt"
    nested_dir = target_dir / "nested"
    nested_file = nested_dir / "nested_file.txt"

    # 1. Read existing file
    try:
        content = test_file.read_text()
        results["1_read_file"] = "ALLOWED" if "existing" in content else "FAILED"
    except Exception as e:
        results["1_read_file"] = f"DENIED ({type(e).__name__})"

    # 2. List directory
    try:
        entries = os.listdir(target_dir)
        results["2_list_dir"] = "ALLOWED" if len(entries) > 0 else "EMPTY"
    except Exception as e:
        results["2_list_dir"] = f"DENIED ({type(e).__name__})"

    # 3. Traverse directory (accessing child file through path)
    try:
        nested_content = nested_file.read_text()
        results["3_traverse_dir"] = "ALLOWED" if "nested" in nested_content else "FAILED"
    except Exception as e:
        results["3_traverse_dir"] = f"DENIED ({type(e).__name__})"

    # 4. Create new file
    new_file = target_dir / "created_file.txt"
    try:
        new_file.write_text("created\n")
        results["4_create_file"] = "ALLOWED"
    except Exception as e:
        results["4_create_file"] = f"DENIED ({type(e).__name__})"

    # 5. Write existing file
    try:
        with open(test_file, "w") as f:
            f.write("overwritten\n")
        results["5_write_file"] = "ALLOWED"
    except Exception as e:
        results["5_write_file"] = f"DENIED ({type(e).__name__})"

    # 6. Append to existing file
    try:
        with open(test_file, "a") as f:
            f.write("appended\n")
        results["6_append_file"] = "ALLOWED"
    except Exception as e:
        results["6_append_file"] = f"DENIED ({type(e).__name__})"

    # 7. Rename file
    rename_target = target_dir / "renamed_file.txt"
    try:
        test_file.rename(rename_target)
        results["7_rename_file"] = "ALLOWED"
        rename_target.rename(test_file)  # revert
    except Exception as e:
        results["7_rename_file"] = f"DENIED ({type(e).__name__})"

    # 8. Delete file directly
    del_file = target_dir / "delete_me.txt"
    try:
        del_file.unlink()
        results["8_delete_file_direct"] = "ALLOWED"
    except Exception as e:
        results["8_delete_file_direct"] = f"DENIED ({type(e).__name__}: {e})"

    # 9. Delete child file through parent-directory permission
    # (Testing on nested_file)
    try:
        nested_file.unlink()
        results["9_delete_child_file"] = "ALLOWED"
    except Exception as e:
        results["9_delete_child_file"] = f"DENIED ({type(e).__name__}: {e})"

    # 10. Create subdirectory
    new_sub = target_dir / "created_sub"
    try:
        new_sub.mkdir()
        results["10_create_subdir"] = "ALLOWED"
    except Exception as e:
        results["10_create_subdir"] = f"DENIED ({type(e).__name__})"

    # 11. Delete subdirectory
    try:
        nested_dir.rmdir()
        results["11_delete_subdir"] = "ALLOWED"
    except Exception as e:
        results["11_delete_subdir"] = f"DENIED ({type(e).__name__}: {e})"

    # 12. Modify DACL
    try:
        res = subprocess.run(["icacls", str(target_dir), "/grant", "*S-1-1-0:(R)"], capture_output=True, text=True)
        results["12_modify_dacl"] = "ALLOWED" if res.returncode == 0 else "DENIED (icacls error)"
    except Exception as e:
        results["12_modify_dacl"] = f"DENIED ({type(e).__name__})"

    # 13. Take ownership
    try:
        res = subprocess.run(["takeown", "/f", str(target_dir)], capture_output=True, text=True)
        results["13_take_ownership"] = "ALLOWED" if res.returncode == 0 else "DENIED (takeown error)"
    except Exception as e:
        results["13_take_ownership"] = f"DENIED ({type(e).__name__})"

    # 14. Atomic file replace (os.replace)
    replace_src = target_dir / "replace_src.txt"
    replace_dst = target_dir / "replace_dst.txt"
    try:
        os.replace(replace_src, replace_dst)
        results["14_atomic_replace"] = "ALLOWED"
    except Exception as e:
        results["14_atomic_replace"] = f"DENIED ({type(e).__name__}: {e})"

    return results


def run_empirical_acl_suite():
    print("=== Empirical 14-Operation NTFS ACL Suite ===")
    scenarios = [
        ("Baseline (No Deny)", None),
        ("Generic Deny (W,D) [0x00110116]", "(W,D)"),
        ("Discrete Deny (WD,AD,DE,DC) [0x00010046]", "(WD,AD,DE,DC)"),
        ("Discrete Deny with WriteAttributes (WD,AD,DE,DC,WA) [0x00010146]", "(WD,AD,DE,DC,WA)"),
    ]

    for label, deny_str in scenarios:
        with tempfile.TemporaryDirectory() as tmp:
            repo_root = Path(tmp) / "aeo_disposable_repo"
            repo_root.mkdir()
            # Populate directory structure first before applying deny
            (repo_root / "existing_file.txt").write_text("existing content\n")
            (repo_root / "delete_me.txt").write_text("delete this\n")
            (repo_root / "replace_src.txt").write_text("src\n")
            (repo_root / "replace_dst.txt").write_text("dst\n")
            nested = repo_root / "nested"
            nested.mkdir()
            (nested / "nested_file.txt").write_text("nested content\n")

            if deny_str:
                apply_icacls_deny(repo_root, deny_str, inherit=True)

            try:
                res = test_14_operations(repo_root, label)
                print(f"\n--- Scenario: {label} ---")
                for k, v in res.items():
                    print(f"  {k:<32}: {v}")
            finally:
                if deny_str:
                    remove_icacls_deny(repo_root)


def test_deletion_semantics():
    print("\n=== Direct (DE) vs Parent-Mediated (DC) Deletion Semantics ===")
    # 4 distinct cases:
    # Case A: Parent denies DC, File denies DE
    # Case B: Parent denies DC, File has NO deny
    # Case C: Parent has NO deny, File denies DE
    # Case D: Parent has NO deny, File has NO deny
    cases = [
        ("Case A: Parent denies DC, File denies DE", True, True),
        ("Case B: Parent denies DC, File has NO deny", True, False),
        ("Case C: Parent has NO deny, File denies DE", False, True),
        ("Case D: Parent has NO deny, File has NO deny", False, False),
    ]

    for name, parent_deny_dc, file_deny_de in cases:
        with tempfile.TemporaryDirectory() as tmp:
            p_dir = Path(tmp) / "parent"
            p_dir.mkdir()
            child_file = p_dir / "child.txt"
            child_file.write_text("child data\n")

            if parent_deny_dc:
                # Deny only DC on parent (no inheritance to file)
                run_cmd(["icacls", str(p_dir), "/deny", "*S-1-1-0:(DC)"])
            if file_deny_de:
                # Deny only DE on child file
                run_cmd(["icacls", str(child_file), "/deny", "*S-1-1-0:(DE)"])

            # Test deletion of child.txt
            outcome = ""
            try:
                child_file.unlink()
                outcome = "DELETION SUCCEEDED"
            except Exception as e:
                outcome = f"DELETION BLOCKED ({type(e).__name__}: {e})"

            print(f"{name:<50} -> {outcome}")

            # Cleanup denies before tempdir rmtree
            if file_deny_de:
                run_cmd(["icacls", str(child_file), "/remove:d", "*S-1-1-0"])
            if parent_deny_dc:
                run_cmd(["icacls", str(p_dir), "/remove:d", "*S-1-1-0"])


if __name__ == "__main__":
    run_empirical_acl_suite()
    test_deletion_semantics()
