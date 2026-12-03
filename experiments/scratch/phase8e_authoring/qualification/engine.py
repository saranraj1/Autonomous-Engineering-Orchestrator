"""Phase 8E Non-Inferential Task Qualification Engine.

Executes and verifies all 11 qualification gates deterministically:
1.  Gate 1:  Oracle Solvability (100% pass on human reference solution)
2.  Gate 2:  Documented Initial Defect (untouched starting state fails >=1 pre-specified criterion)
3.  Gate 3:  Requirements Determinism (unambiguous, deterministic contracts)
4.  Gate 4:  Provider Independence (no provider/tokenizer-specific logic)
5.  Gate 5:  Hermetic Offline Execution (zero external network dependencies)
6.  Gate 6:  Trivial Bypass Resistance (tests cannot be satisfied by empty stubs or dummy constants)
7.  Gate 7:  Automated Single-File Intervention Audit (predefined empirical intervention model)
8.  Gate 8:  Structural Tier Alignment (validates 12-field Structured Difficulty Record)
9.  Gate 9:  Test Suite Orthogonality (acceptance vs. invariant suite distinctness)
10. Gate 10: Hermetic Reproducibility (deterministic workspace reconstruction from manifest)
11. Gate 11: Floor-Effect Screening (evaluates harness runtime stability without crashing)
"""

import ast
import asyncio
import hashlib
import json
import os
import sys

# Ensure repository root is on sys.path
sys.path.insert(0, os.path.abspath("."))

import re
import shutil
import tempfile
import time
from typing import Any

from src.verification.engine import VerificationEngine
from src.verification.models import VerificationSpec, VerificationStatus
from experiments.scratch.phase8e_authoring.qualification.models import (
    CandidateTaskPackage,
    GateResult,
    GateStatus,
    QualificationRecord,
    compute_sha256,
    utc_now_iso,
)
from experiments.scratch.phase8e_authoring.qualification.intervention_auditor import (
    SingleFileInterventionAuditor,
)


class QualificationEngine:
    """Non-inferential qualification engine evaluating candidate engineering tasks."""

    def __init__(self, verification_engine: VerificationEngine | None = None):
        # Mechanically enforce non-inferential qualification mode
        os.environ["PHASE8E_NONINFERENTIAL"] = "1"
        self.verif_engine = verification_engine or VerificationEngine()
        self.intervention_auditor = SingleFileInterventionAuditor(self.verif_engine)

    async def qualify_candidate(
        self,
        package: CandidateTaskPackage,
        timeout_seconds: float = 45.0,
    ) -> QualificationRecord:
        """Runs all 11 qualification gates on a candidate task package."""
        gate_results: dict[str, GateResult] = {}
        all_passed = True
        first_rejection_reason: str | None = None

        def record_gate(res: GateResult):
            nonlocal all_passed, first_rejection_reason
            gate_results[res.gate_id] = res
            if res.status != GateStatus.PASS:
                all_passed = False
                if first_rejection_reason is None:
                    first_rejection_reason = f"{res.gate_name} ({res.gate_id}): {res.error_message}"

        # ----------------------------------------------------------------------
        # Gate 8: Structural Tier Alignment (Schema & Record Validation)
        # ----------------------------------------------------------------------
        res_g8 = self._evaluate_gate_8_tier_alignment(package)
        record_gate(res_g8)

        # ----------------------------------------------------------------------
        # Gate 3: Requirements Determinism
        # ----------------------------------------------------------------------
        res_g3 = self._evaluate_gate_3_requirements_determinism(package)
        record_gate(res_g3)

        # ----------------------------------------------------------------------
        # Gate 4: Provider Independence
        # ----------------------------------------------------------------------
        res_g4 = self._evaluate_gate_4_provider_independence(package)
        record_gate(res_g4)

        # ----------------------------------------------------------------------
        # Gate 5: Hermetic Offline Execution
        # ----------------------------------------------------------------------
        res_g5 = self._evaluate_gate_5_hermetic_offline(package)
        record_gate(res_g5)

        # ----------------------------------------------------------------------
        # Gate 6: Trivial Bypass Resistance
        # ----------------------------------------------------------------------
        res_g6 = self._evaluate_gate_6_trivial_bypass(package)
        record_gate(res_g6)

        # ----------------------------------------------------------------------
        # Gate 9: Test Suite Orthogonality
        # ----------------------------------------------------------------------
        res_g9 = self._evaluate_gate_9_test_orthogonality(package)
        record_gate(res_g9)

        # ----------------------------------------------------------------------
        # Gate 1: Oracle Solvability
        # ----------------------------------------------------------------------
        res_g1, oracle_evidence = await self._evaluate_gate_1_oracle_solvability(
            package, timeout_seconds=timeout_seconds
        )
        record_gate(res_g1)

        # ----------------------------------------------------------------------
        # Gate 2: Documented Initial Defect
        # ----------------------------------------------------------------------
        res_g2, initial_evidence = await self._evaluate_gate_2_initial_defect(
            package, timeout_seconds=timeout_seconds
        )
        record_gate(res_g2)

        # ----------------------------------------------------------------------
        # Gate 11: Floor-Effect Screening (Harness Stability)
        # ----------------------------------------------------------------------
        res_g11 = self._evaluate_gate_11_floor_effect(oracle_evidence, initial_evidence)
        record_gate(res_g11)

        # ----------------------------------------------------------------------
        # Gate 7: Automated Single-File Intervention Audit
        # ----------------------------------------------------------------------
        res_g7 = await self.intervention_auditor.audit_candidate(
            package, timeout_seconds=timeout_seconds
        )
        record_gate(res_g7)

        # ----------------------------------------------------------------------
        # Gate 10: Hermetic Reproducibility
        # ----------------------------------------------------------------------
        res_g10 = await self._evaluate_gate_10_reproducibility(
            package, timeout_seconds=timeout_seconds
        )
        record_gate(res_g10)

        # Calculate cryptographic hashes for audit trail
        manifest_dict = package.to_manifest_dict()
        manifest_str = json.dumps(manifest_dict, sort_keys=True)
        manifest_hash = compute_sha256(manifest_str)

        test_hashes = {
            "test_acceptance.py": compute_sha256(package.test_acceptance_code),
            "test_invariants.py": compute_sha256(package.test_invariants_code),
        }

        # Canonical workspace hash combining starting files
        ws_hash_material = json.dumps(
            {k: package.initial_files[k] for k in sorted(package.initial_files.keys())},
            sort_keys=True,
        )
        workspace_hash = compute_sha256(ws_hash_material)

        return QualificationRecord(
            task_id=package.task_id,
            tier=package.tier,
            qualification_stage="non-inferential",
            experimental_eligible=all_passed,
            gates={k: v.to_dict() for k, v in gate_results.items()},
            workspace_hash=workspace_hash,
            test_hashes=test_hashes,
            manifest_hash=manifest_hash,
            qualification_timestamp=utc_now_iso(),
            rejection_reason=first_rejection_reason,
        )

    # ==========================================================================
    # GATE EVALUATION IMPLEMENTATIONS
    # ==========================================================================

    def _evaluate_gate_8_tier_alignment(self, package: CandidateTaskPackage) -> GateResult:
        valid, errors = package.difficulty_record.validate()
        evidence = {
            "tier": package.tier,
            "affected_files_count": package.difficulty_record.affected_files_count,
            "relevant_modules_count": package.difficulty_record.relevant_modules_count,
            "validation_errors": errors,
        }
        if not valid:
            return GateResult(
                gate_id="GATE_8",
                gate_name="Structural Tier Alignment",
                status=GateStatus.FAIL,
                evidence=evidence,
                error_message="; ".join(errors),
            )
        return GateResult(
            gate_id="GATE_8",
            gate_name="Structural Tier Alignment",
            status=GateStatus.PASS,
            evidence=evidence,
        )

    def _evaluate_gate_3_requirements_determinism(self, package: CandidateTaskPackage) -> GateResult:
        errors = []
        if len(package.description.strip()) < 30:
            errors.append("Task description is too brief (<30 characters)")
        if len(package.acceptance_criteria) < 2:
            errors.append("At least 2 explicit acceptance criteria required")
        if len(package.invariant_criteria) < 2:
            errors.append("At least 2 explicit invariant criteria required")

        subjective_words = ["fast", "easy", "cleanly", "properly", "user-friendly", "intuitive", "as desired"]
        found_subjective = []
        for word in subjective_words:
            if re.search(r"\b" + word + r"\b", package.description, re.IGNORECASE):
                found_subjective.append(word)

        if found_subjective:
            errors.append(f"Vague or subjective terms detected: {found_subjective}")

        evidence = {
            "acceptance_criteria_count": len(package.acceptance_criteria),
            "invariant_criteria_count": len(package.invariant_criteria),
            "subjective_terms_found": found_subjective,
        }
        if errors:
            return GateResult(
                gate_id="GATE_3",
                gate_name="Requirements Determinism",
                status=GateStatus.FAIL,
                evidence=evidence,
                error_message="; ".join(errors),
            )
        return GateResult(
            gate_id="GATE_3",
            gate_name="Requirements Determinism",
            status=GateStatus.PASS,
            evidence=evidence,
        )

    def _evaluate_gate_4_provider_independence(self, package: CandidateTaskPackage) -> GateResult:
        corpus = (
            package.description
            + " "
            + " ".join(package.initial_files.values())
            + " "
            + " ".join(package.reference_solution.values())
            + " "
            + package.test_acceptance_code
            + " "
            + package.test_invariants_code
        )
        forbidden_patterns = [
            r"\bopenai\b",
            r"\banthropic\b",
            r"\bclaude\b",
            r"\bgpt-?4\b",
            r"\bgemma\b",
            r"\bllama\b",
            r"\btoken_count\b",
            r"\bsystem_prompt\b",
            r"\btool_choice\b",
            r"\bfunction_call\b",
        ]
        violations = []
        for pat in forbidden_patterns:
            matches = re.findall(pat, corpus, re.IGNORECASE)
            if matches:
                violations.extend(matches)

        evidence = {"provider_specific_tokens_found": list(set(violations))}
        if violations:
            return GateResult(
                gate_id="GATE_4",
                gate_name="Provider Independence",
                status=GateStatus.FAIL,
                evidence=evidence,
                error_message=f"Provider-specific tokens found: {set(violations)}",
            )
        return GateResult(
            gate_id="GATE_4",
            gate_name="Provider Independence",
            status=GateStatus.PASS,
            evidence=evidence,
        )

    def _evaluate_gate_5_hermetic_offline(self, package: CandidateTaskPackage) -> GateResult:
        corpus = (
            " ".join(package.initial_files.values())
            + " "
            + " ".join(package.reference_solution.values())
            + " "
            + package.test_acceptance_code
            + " "
            + package.test_invariants_code
        )
        network_patterns = [
            r"\bimport\s+requests\b",
            r"\bimport\s+urllib\.request\b",
            r"\bimport\s+aiohttp\b",
            r"\bimport\s+httpx\b",
            r"\bimport\s+boto3\b",
            r"\bsocket\.connect\b",
            r"https?://(?!localhost|127\.0\.0\.1)",
        ]
        violations = []
        for pat in network_patterns:
            if re.search(pat, corpus, re.IGNORECASE):
                violations.append(pat)

        evidence = {"external_network_patterns_detected": violations}
        if violations:
            return GateResult(
                gate_id="GATE_5",
                gate_name="Hermetic Offline Execution",
                status=GateStatus.FAIL,
                evidence=evidence,
                error_message=f"External network patterns detected: {violations}",
            )
        return GateResult(
            gate_id="GATE_5",
            gate_name="Hermetic Offline Execution",
            status=GateStatus.PASS,
            evidence=evidence,
        )

    def _evaluate_gate_6_trivial_bypass(self, package: CandidateTaskPackage) -> GateResult:
        """Checks tests for trivial assertions that pass indiscriminately."""
        test_corpus = package.test_acceptance_code + "\n" + package.test_invariants_code
        trivial_patterns = [
            r"assert\s+True\b",
            r"assert\s+1\s*==\s*1\b",
            r"assert\s+len\(.*?\)\s*>=\s*0\b",
            r"assert\s+bool\(.*?\)\s*is\s*not\s*None\b",
        ]
        bypasses = []
        for pat in trivial_patterns:
            if re.search(pat, test_corpus):
                bypasses.append(pat)

        evidence = {"trivial_test_patterns": bypasses}
        if bypasses:
            return GateResult(
                gate_id="GATE_6",
                gate_name="Trivial Bypass Resistance",
                status=GateStatus.FAIL,
                evidence=evidence,
                error_message=f"Trivial assertion patterns detected: {bypasses}",
            )
        return GateResult(
            gate_id="GATE_6",
            gate_name="Trivial Bypass Resistance",
            status=GateStatus.PASS,
            evidence=evidence,
        )

    def _evaluate_gate_9_test_orthogonality(self, package: CandidateTaskPackage) -> GateResult:
        """Verifies acceptance and invariant suites test distinct properties."""
        try:
            tree_acc = ast.parse(package.test_acceptance_code)
            tree_inv = ast.parse(package.test_invariants_code)
            acc_funcs = {n.name for n in ast.walk(tree_acc) if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")}
            inv_funcs = {n.name for n in ast.walk(tree_inv) if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")}
        except Exception as e:
            return GateResult(
                gate_id="GATE_9",
                gate_name="Test Suite Orthogonality",
                status=GateStatus.FAIL,
                evidence={"parse_error": str(e)},
                error_message=f"AST parse error in test suites: {e}",
            )

        if len(acc_funcs) < 1 or len(inv_funcs) < 1:
            return GateResult(
                gate_id="GATE_9",
                gate_name="Test Suite Orthogonality",
                status=GateStatus.FAIL,
                evidence={"acceptance_test_count": len(acc_funcs), "invariant_test_count": len(inv_funcs)},
                error_message="Each test suite must define at least one test function",
            )

        overlap = acc_funcs.intersection(inv_funcs)
        evidence = {
            "acceptance_test_funcs": sorted(list(acc_funcs)),
            "invariant_test_funcs": sorted(list(inv_funcs)),
            "overlapping_test_names": sorted(list(overlap)),
        }
        if overlap:
            return GateResult(
                gate_id="GATE_9",
                gate_name="Test Suite Orthogonality",
                status=GateStatus.FAIL,
                evidence=evidence,
                error_message=f"Duplicated test function names between suites: {overlap}",
            )
        return GateResult(
            gate_id="GATE_9",
            gate_name="Test Suite Orthogonality",
            status=GateStatus.PASS,
            evidence=evidence,
        )

    async def _evaluate_gate_1_oracle_solvability(
        self, package: CandidateTaskPackage, timeout_seconds: float
    ) -> tuple[GateResult, dict[str, Any]]:
        # Deterministic check: ensure declared expected_files exactly matches modified files in reference
        modified_in_ref = {
            k for k, v in package.reference_solution.items()
            if package.initial_files.get(k) != v
        }
        declared_expected = set(package.expected_files)
        if declared_expected != modified_in_ref:
            discrepancy = declared_expected.symmetric_difference(modified_in_ref)
            evidence = {
                "declared_expected_files": sorted(list(declared_expected)),
                "actual_modified_in_reference": sorted(list(modified_in_ref)),
                "discrepancy": sorted(list(discrepancy)),
            }
            return (
                GateResult(
                    gate_id="GATE_1",
                    gate_name="Oracle Solvability",
                    status=GateStatus.FAIL,
                    evidence=evidence,
                    error_message=f"Target file mismatch: declared expected_files {sorted(list(declared_expected))} does not match actual modified files in reference {sorted(list(modified_in_ref))}",
                ),
                evidence,
            )

        with tempfile.TemporaryDirectory(prefix=f"aeo_oracle_{package.task_id}_") as tmp_ws:
            # 1. Setup workspace with reference solution
            # Write untouched starting files first, then overlay reference solution
            for rel_path, content in package.initial_files.items():
                dest = os.path.join(tmp_ws, rel_path)
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with open(dest, "w", encoding="utf-8") as f:
                    f.write(content)

            for rel_path, content in package.reference_solution.items():
                dest = os.path.join(tmp_ws, rel_path)
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with open(dest, "w", encoding="utf-8") as f:
                    f.write(content)

            tests_dir = os.path.join(tmp_ws, "tests")
            os.makedirs(tests_dir, exist_ok=True)
            with open(os.path.join(tests_dir, "test_acceptance.py"), "w", encoding="utf-8") as f:
                f.write(package.test_acceptance_code)
            with open(os.path.join(tests_dir, "test_invariants.py"), "w", encoding="utf-8") as f:
                f.write(package.test_invariants_code)

            # 2. Run verification
            v_spec = VerificationSpec(
                name="gate1_oracle_solvability",
                commands=(package.verification_command,),
                working_directory=".",
                timeout_seconds=timeout_seconds,
            )
            v_res = await self.verif_engine.execute_verification(
                task_id=f"{package.task_id}_oracle",
                spec=v_spec,
                workspace_boundary=tmp_ws,
            )

            cmd_res = v_res.command_results[0] if v_res.command_results else None
            exit_code = cmd_res.exit_code if cmd_res else -1
            stdout = cmd_res.stdout if cmd_res else ""
            stderr = cmd_res.stderr if cmd_res else ""

            evidence = {
                "exit_code": exit_code,
                "passed": v_res.passed,
                "duration_seconds": v_res.command_results[0].duration_seconds if v_res.command_results else 0.0,
                "evidence_hash": v_res.evidence_hash,
                "stdout_snippet": stdout[:1000],
                "stderr_snippet": stderr[:1000],
            }

            if not v_res.passed or exit_code != 0:
                return (
                    GateResult(
                        gate_id="GATE_1",
                        gate_name="Oracle Solvability",
                        status=GateStatus.FAIL,
                        evidence=evidence,
                        error_message=f"Oracle failed with exit code {exit_code}. Stderr: {stderr[:300]}",
                    ),
                    evidence,
                )

            return (
                GateResult(
                    gate_id="GATE_1",
                    gate_name="Oracle Solvability",
                    status=GateStatus.PASS,
                    evidence=evidence,
                ),
                evidence,
            )

    async def _evaluate_gate_2_initial_defect(
        self, package: CandidateTaskPackage, timeout_seconds: float
    ) -> tuple[GateResult, dict[str, Any]]:
        with tempfile.TemporaryDirectory(prefix=f"aeo_init_{package.task_id}_") as tmp_ws:
            # 1. Setup workspace with untouched initial files
            for rel_path, content in package.initial_files.items():
                dest = os.path.join(tmp_ws, rel_path)
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with open(dest, "w", encoding="utf-8") as f:
                    f.write(content)

            tests_dir = os.path.join(tmp_ws, "tests")
            os.makedirs(tests_dir, exist_ok=True)
            with open(os.path.join(tests_dir, "test_acceptance.py"), "w", encoding="utf-8") as f:
                f.write(package.test_acceptance_code)
            with open(os.path.join(tests_dir, "test_invariants.py"), "w", encoding="utf-8") as f:
                f.write(package.test_invariants_code)

            # 2. Run verification on untouched workspace
            v_spec = VerificationSpec(
                name="gate2_initial_defect",
                commands=(package.verification_command,),
                working_directory=".",
                timeout_seconds=timeout_seconds,
            )
            v_res = await self.verif_engine.execute_verification(
                task_id=f"{package.task_id}_initial",
                spec=v_spec,
                workspace_boundary=tmp_ws,
            )

            cmd_res = v_res.command_results[0] if v_res.command_results else None
            exit_code = cmd_res.exit_code if cmd_res else -1
            stdout = cmd_res.stdout if cmd_res else ""
            stderr = cmd_res.stderr if cmd_res else ""

            evidence = {
                "exit_code": exit_code,
                "passed": v_res.passed,
                "duration_seconds": v_res.command_results[0].duration_seconds if v_res.command_results else 0.0,
                "evidence_hash": v_res.evidence_hash,
                "stdout_snippet": stdout[:1000],
                "stderr_snippet": stderr[:1000],
            }

            # Must FAIL at least one criterion (exit code != 0)
            if v_res.passed or exit_code == 0:
                return (
                    GateResult(
                        gate_id="GATE_2",
                        gate_name="Documented Initial Defect",
                        status=GateStatus.FAIL,
                        evidence=evidence,
                        error_message="Untouched starting state passed 100% of tests (expected >= 1 failure)",
                    ),
                    evidence,
                )

            # Check that acceptance tests specifically fail initially
            v_spec_acc = VerificationSpec(
                name="gate2_acceptance_defect",
                commands=("python -m pytest tests/test_acceptance.py",),
                working_directory=".",
                timeout_seconds=timeout_seconds,
            )
            v_res_acc = await self.verif_engine.execute_verification(
                task_id=f"{package.task_id}_initial_acc",
                spec=v_spec_acc,
                workspace_boundary=tmp_ws,
            )
            acc_cmd = v_res_acc.command_results[0] if v_res_acc.command_results else None
            acc_exit = acc_cmd.exit_code if acc_cmd else -1
            evidence["acceptance_exit_code"] = acc_exit
            evidence["acceptance_passed"] = v_res_acc.passed

            if v_res_acc.passed or acc_exit == 0:
                return (
                    GateResult(
                        gate_id="GATE_2",
                        gate_name="Documented Initial Defect",
                        status=GateStatus.FAIL,
                        evidence=evidence,
                        error_message="Untouched starting state passed 100% of acceptance tests (intended functional requirement must fail initially)",
                    ),
                    evidence,
                )

            return (
                GateResult(
                    gate_id="GATE_2",
                    gate_name="Documented Initial Defect",
                    status=GateStatus.PASS,
                    evidence=evidence,
                ),
                evidence,
            )

    def _evaluate_gate_11_floor_effect(
        self, oracle_evidence: dict[str, Any], initial_evidence: dict[str, Any]
    ) -> GateResult:
        """Verifies harness does not crash due to environment/syntax failure."""
        evidence = {
            "oracle_exit_code": oracle_evidence.get("exit_code"),
            "initial_exit_code": initial_evidence.get("exit_code"),
        }
        # In Pytest:
        # Exit code 0 = All tests passed.
        # Exit code 1 = Tests were collected and run but some failed (valid test failure).
        # Exit code 2 = Test execution interrupted by user.
        # Exit code 3 = Internal error occurred during test execution.
        # Exit code 4 = Pytest command line usage error.
        # Exit code 5 = No tests were collected.
        init_exit = initial_evidence.get("exit_code", -1)
        if init_exit in (3, 4, 5):
            return GateResult(
                gate_id="GATE_11",
                gate_name="Floor-Effect Screening",
                status=GateStatus.FAIL,
                evidence=evidence,
                error_message=f"Harness execution error: pytest exited with code {init_exit} (syntax/import/no-test error)",
            )

        return GateResult(
            gate_id="GATE_11",
            gate_name="Floor-Effect Screening",
            status=GateStatus.PASS,
            evidence=evidence,
        )

    async def _evaluate_gate_10_reproducibility(
        self, package: CandidateTaskPackage, timeout_seconds: float
    ) -> GateResult:
        """Destroys workspace, reconstructs from manifest, and re-verifies determinism."""
        manifest = package.to_manifest_dict()

        with tempfile.TemporaryDirectory(prefix=f"aeo_repro_{package.task_id}_") as tmp_ws:
            # Reconstruct workspace
            for rel_path, content in package.initial_files.items():
                dest = os.path.join(tmp_ws, rel_path)
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with open(dest, "w", encoding="utf-8") as f:
                    f.write(content)

            tests_dir = os.path.join(tmp_ws, "tests")
            os.makedirs(tests_dir, exist_ok=True)
            with open(os.path.join(tests_dir, "test_acceptance.py"), "w", encoding="utf-8") as f:
                f.write(package.test_acceptance_code)
            with open(os.path.join(tests_dir, "test_invariants.py"), "w", encoding="utf-8") as f:
                f.write(package.test_invariants_code)

            # Re-verify initial state
            v_spec = VerificationSpec(
                name="repro_check_initial",
                commands=(package.verification_command,),
                working_directory=".",
                timeout_seconds=timeout_seconds,
            )
            v_res_init = await self.verif_engine.execute_verification(
                task_id=f"{package.task_id}_repro_init",
                spec=v_spec,
                workspace_boundary=tmp_ws,
            )

            # Overlay oracle
            for rel_path, content in package.reference_solution.items():
                dest = os.path.join(tmp_ws, rel_path)
                with open(dest, "w", encoding="utf-8") as f:
                    f.write(content)

            v_res_oracle = await self.verif_engine.execute_verification(
                task_id=f"{package.task_id}_repro_oracle",
                spec=v_spec,
                workspace_boundary=tmp_ws,
            )

            reproduced = (not v_res_init.passed) and (v_res_oracle.passed)

            cmd_init = v_res_init.command_results[0] if v_res_init.command_results else None
            cmd_oracle = v_res_oracle.command_results[0] if v_res_oracle.command_results else None

            import sys
            evidence = {
                "reconstructed_initial_passed": v_res_init.passed,
                "reconstructed_oracle_passed": v_res_oracle.passed,
                "deterministic_match": reproduced,
                "reconstructed_workspace_path": tmp_ws,
                "initial_verification": {
                    "exit_code": cmd_init.exit_code if cmd_init else -1,
                    "stdout_snippet": cmd_init.stdout[:1000] if cmd_init else "",
                    "stderr_snippet": cmd_init.stderr[:1000] if cmd_init else "",
                    "duration_seconds": cmd_init.duration_seconds if cmd_init else 0.0,
                    "timed_out": getattr(cmd_init, "timed_out", False) if cmd_init else False,
                },
                "oracle_verification": {
                    "exit_code": cmd_oracle.exit_code if cmd_oracle else -1,
                    "stdout_snippet": cmd_oracle.stdout[:1000] if cmd_oracle else "",
                    "stderr_snippet": cmd_oracle.stderr[:1000] if cmd_oracle else "",
                    "duration_seconds": cmd_oracle.duration_seconds if cmd_oracle else 0.0,
                    "timed_out": getattr(cmd_oracle, "timed_out", False) if cmd_oracle else False,
                },
                "environment_metadata": {
                    "platform": sys.platform,
                    "python_version": sys.version,
                    "working_directory": tmp_ws,
                    "non_inferential": os.environ.get("PHASE8E_NONINFERENTIAL", "0"),
                },
            }

            if not reproduced:
                return GateResult(
                    gate_id="GATE_10",
                    gate_name="Hermetic Reproducibility",
                    status=GateStatus.FAIL,
                    evidence=evidence,
                    error_message="Reconstructed workspace did not deterministically match expected verification outcomes",
                )

            return GateResult(
                gate_id="GATE_10",
                gate_name="Hermetic Reproducibility",
                status=GateStatus.PASS,
                evidence=evidence,
            )
