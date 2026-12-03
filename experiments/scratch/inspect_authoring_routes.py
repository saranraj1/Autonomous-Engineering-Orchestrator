#!/usr/bin/env python3
"""Inspect all candidate authoring and writing routes in the repository."""

import glob
import os
import re

files = sorted(glob.glob("scratch/phase8e_authoring/**/*.py", recursive=True))
print(f"Total Python files found in scratch/phase8e_authoring/: {len(files)}")

routes = []

for f in files:
    with open(f, "r", encoding="utf-8", errors="ignore") as fp:
        content = fp.read()
    
    # Check if file has candidate building logic
    has_candidate_package = "CandidateTaskPackage" in content
    has_save_candidate = "save_candidate_to_disk" in content or "write_candidate_packages" in content
    has_candidates_dir_write = "candidates" in content and ("os.makedirs" in content or "open(" in content)
    has_main = "__main__" in content
    
    if has_candidate_package or has_save_candidate or has_candidates_dir_write:
        # Extract main functions and write functions
        funcs = re.findall(r"def\s+([a-zA-Z0-9_]+)\s*\(", content)
        write_funcs = [fn for fn in funcs if any(k in fn.lower() for k in ["save", "write", "build", "main"])]
        routes.append({
            "file": f,
            "has_candidate_package": has_candidate_package,
            "has_save_candidate": has_save_candidate,
            "has_main": has_main,
            "write_funcs": write_funcs,
            "size": len(content)
        })

print("\n=== CANDIDATE AUTHORING & WRITING ROUTES ===")
for r in routes:
    print(f"File: {r['file']}")
    print(f"  Package Model: {r['has_candidate_package']} | Save Function: {r['has_save_candidate']} | Executable Main: {r['has_main']}")
    print(f"  Write/Build Functions: {', '.join(r['write_funcs'])}")
    print()
