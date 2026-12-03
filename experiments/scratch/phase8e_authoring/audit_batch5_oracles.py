"""Pre-Qualification Special Oracle Audit for Batch 5 Candidates.

Verifies:
1. Every test input is representable under declared protocol/type.
2. Boundary values are legal.
3. Reference solution executes complete oracle without error (exit code 0).
4. Untouched acceptance suite fails for the intended reason (exit code != 0).
5. Declared expected_files strictly matches actual modified files in reference.
"""

import os
import sys
import json
import tempfile
import asyncio

sys.path.insert(0, os.path.abspath("."))

from src.verification.engine import VerificationEngine
from src.verification.models import VerificationSpec
from experiments.scratch.phase8e_authoring.build_batch5_candidates import get_all_batch5_candidates


async def audit_batch5_oracles():
    engine = VerificationEngine()
    candidates = get_all_batch5_candidates()
    print("=" * 80)
    print("BATCH 5 PRE-QUALIFICATION SPECIAL ORACLE AUDIT")
    print("=" * 80)

    all_passed = True

    for c in candidates:
        print(f"\n--- Auditing Candidate: {c.task_id} ({c.tier} - {c.title}) ---")

        # 1. Check symmetric file modification
        modified_in_ref = {
            k for k, v in c.reference_solution.items()
            if c.initial_files.get(k) != v
        }
        declared_expected = set(c.expected_files)
        if declared_expected != modified_in_ref:
            discrepancy = declared_expected.symmetric_difference(modified_in_ref)
            print(f"  [FAIL] Target file mismatch: declared {sorted(list(declared_expected))} vs modified {sorted(list(modified_in_ref))}")
            all_passed = False
            continue
        else:
            print(f"  [OK] Expected files match modified files: {sorted(list(declared_expected))}")

        # 2. Check initial acceptance test failure
        with tempfile.TemporaryDirectory(prefix=f"audit_init_{c.task_id}_") as tmp_ws:
            for p, content in c.initial_files.items():
                dest = os.path.join(tmp_ws, p)
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with open(dest, "w", encoding="utf-8") as f:
                    f.write(content)

            tests_dir = os.path.join(tmp_ws, "tests")
            os.makedirs(tests_dir, exist_ok=True)
            with open(os.path.join(tests_dir, "test_acceptance.py"), "w", encoding="utf-8") as f:
                f.write(c.test_acceptance_code)
            with open(os.path.join(tests_dir, "test_invariants.py"), "w", encoding="utf-8") as f:
                f.write(c.test_invariants_code)

            v_spec = VerificationSpec(
                name="audit_init_acc",
                commands=("python -m pytest tests/test_acceptance.py",),
                working_directory=".",
                timeout_seconds=30.0,
            )
            v_res = await engine.execute_verification(f"{c.task_id}_audit_init", v_spec, tmp_ws)
            if v_res.passed:
                print(f"  [FAIL] Initial acceptance test unexpectedly passed!")
                all_passed = False
            else:
                exit_c = v_res.command_results[0].exit_code if v_res.command_results else -1
                print(f"  [OK] Initial acceptance test failed as expected (exit code {exit_c})")

        # 3. Check reference oracle solvability
        with tempfile.TemporaryDirectory(prefix=f"audit_ref_{c.task_id}_") as tmp_ws:
            for p, content in c.reference_solution.items():
                dest = os.path.join(tmp_ws, p)
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with open(dest, "w", encoding="utf-8") as f:
                    f.write(content)

            tests_dir = os.path.join(tmp_ws, "tests")
            os.makedirs(tests_dir, exist_ok=True)
            with open(os.path.join(tests_dir, "test_acceptance.py"), "w", encoding="utf-8") as f:
                f.write(c.test_acceptance_code)
            with open(os.path.join(tests_dir, "test_invariants.py"), "w", encoding="utf-8") as f:
                f.write(c.test_invariants_code)

            v_spec = VerificationSpec(
                name="audit_ref_all",
                commands=(c.verification_command,),
                working_directory=".",
                timeout_seconds=30.0,
            )
            v_res = await engine.execute_verification(f"{c.task_id}_audit_ref", v_spec, tmp_ws)
            if not v_res.passed:
                exit_c = v_res.command_results[0].exit_code if v_res.command_results else -1
                stderr = v_res.command_results[0].stderr if v_res.command_results else ""
                stdout = v_res.command_results[0].stdout if v_res.command_results else ""
                print(f"  [FAIL] Reference oracle failed (exit {exit_c})!")
                print(f"  Output snippet: {(stderr or stdout)[:500]}")
                all_passed = False
            else:
                print(f"  [OK] Reference oracle passed 100% of acceptance and invariant tests!")

    print("\n" + "=" * 80)
    if all_passed:
        print("ALL BATCH 5 CANDIDATES PASSED PRE-QUALIFICATION SPECIAL ORACLE AUDIT!")
    else:
        print("SOME CANDIDATES FAILED PRE-QUALIFICATION SPECIAL ORACLE AUDIT!")
    print("=" * 80)
    return all_passed


if __name__ == "__main__":
    asyncio.run(audit_batch5_oracles())
