import tempfile
import subprocess
import sys
import os
from contextlib import contextmanager
import json

AEO_HEADER = "# [AEO-TEMPORARY-SAFE-ATTRIBUTES]"
AEO_FOOTER = "# [/AEO-TEMPORARY-SAFE-ATTRIBUTES]"
SAFE_RULE = "* -filter !diff !merge -textconv"

def _strip_aeo_block(content: str) -> str:
    lines = content.splitlines(keepends=True)
    out = []
    in_block = False
    for line in lines:
        if AEO_HEADER in line:
            in_block = True
            continue
        if AEO_FOOTER in line:
            in_block = False
            continue
        if not in_block and line.strip() != SAFE_RULE:
            out.append(line)
    return "".join(out)

@contextmanager
def scoped_safe_git_attributes(repo_root: str):
    attr_path = os.path.join(repo_root, ".git", "info", "attributes")
    existed_before = os.path.exists(attr_path)
    original_content = None
    if existed_before:
        with open(attr_path, "r", encoding="utf-8", errors="replace") as f:
            original_content = f.read()

    modified_by_aeo = False
    new_content = ""
    if original_content is not None and SAFE_RULE in original_content:
        # Already safe
        pass
    else:
        modified_by_aeo = True
        os.makedirs(os.path.dirname(attr_path), exist_ok=True)
        block = f"\n{AEO_HEADER}\n{SAFE_RULE}\n{AEO_FOOTER}\n"
        if existed_before:
            new_content = (original_content or "") + block
        else:
            new_content = f"{AEO_HEADER}\n{SAFE_RULE}\n{AEO_FOOTER}\n"
        with open(attr_path, "w", encoding="utf-8") as f:
            f.write(new_content)

    try:
        yield attr_path
    finally:
        if modified_by_aeo and os.path.exists(attr_path):
            with open(attr_path, "r", encoding="utf-8", errors="replace") as f:
                curr = f.read()
            if not existed_before:
                cleaned = _strip_aeo_block(curr)
                if not cleaned.strip():
                    try: os.remove(attr_path)
                    except OSError: pass
                else:
                    with open(attr_path, "w", encoding="utf-8") as f: f.write(cleaned)
            else:
                if curr == new_content:
                    with open(attr_path, "w", encoding="utf-8") as f: f.write(original_content)
                else:
                    cleaned = _strip_aeo_block(curr)
                    with open(attr_path, "w", encoding="utf-8") as f: f.write(cleaned)

# Tests
with tempfile.TemporaryDirectory() as tmp:
    subprocess.run(['git', 'init'], cwd=tmp, check=True, capture_output=True)
    attr = os.path.join(tmp, '.git', 'info', 'attributes')
    
    # 1. No pre-existing file
    assert not os.path.exists(attr)
    with scoped_safe_git_attributes(tmp) as p:
        assert os.path.exists(attr)
        with open(attr) as f: assert SAFE_RULE in f.read()
    assert not os.path.exists(attr), "Failed test 1: attr file was not removed!"
    print("Test 1 (No pre-existing file): PASS")

    # 2. Pre-existing file with custom rules
    with open(attr, "w") as f: f.write("*.pdf diff=pdf\n")
    with scoped_safe_git_attributes(tmp) as p:
        assert os.path.exists(attr)
        with open(attr) as f:
            c = f.read()
            assert "*.pdf diff=pdf" in c
            assert SAFE_RULE in c
    with open(attr) as f:
        assert f.read() == "*.pdf diff=pdf\n", "Failed test 2: original rules not restored!"
    print("Test 2 (Pre-existing file with custom rules): PASS")

    # 3. Pre-existing empty file
    with open(attr, "w") as f: f.write("")
    with scoped_safe_git_attributes(tmp) as p:
        assert os.path.exists(attr)
        with open(attr) as f: assert SAFE_RULE in f.read()
    with open(attr) as f:
        assert f.read() == "", "Failed test 3: empty file not restored!"
    print("Test 3 (Pre-existing empty file): PASS")

    # 4. Injected exception
    try:
        with scoped_safe_git_attributes(tmp) as p:
            raise RuntimeError("Injected crash!")
    except RuntimeError:
        pass
    with open(attr) as f:
        assert f.read() == "", "Failed test 4: cleanup failed after exception!"
    print("Test 4 (Injected exception): PASS")

    # 5. Concurrent modification
    with open(attr, "w") as f: f.write("line1\n")
    with scoped_safe_git_attributes(tmp) as p:
        # Simulate user concurrently appending a line
        with open(attr, "a") as f: f.write("user_concurrent_line\n")
    with open(attr) as f:
        content = f.read()
        assert "line1" in content
        assert "user_concurrent_line" in content
        assert SAFE_RULE not in content
    print("Test 5 (Concurrent modification): PASS")
