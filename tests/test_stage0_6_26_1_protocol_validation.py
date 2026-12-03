"""Protocol Security & Regression Validation Tests (Stage 0.6.26.1 — Workstream E).

Verifies that:
1. All 35 individual protocol mutation classes (25 original + 10 new) reject safely without crash,
   corruption, or secret leakage.
2. All 10 state-machine sequence mutation classes fail closed deterministically.
3. Persistent regression corpus in `scratch/fuzz_corpus/stage_0_6_26_1/` is intact and reproducible.
4. Capability secret strings are strictly never leaked in exception messages, audit logs, or error frames.
"""

from __future__ import annotations

import json
from pathlib import Path
import random
import sys

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.scratch.fuzz_stage_0_6_26_1_protocol import (
    ALL_INDIVIDUAL_CLASSES,
    NEW_10_MUTATION_CLASSES,
    ORIGINAL_25_CLASSES,
    SEQUENCE_10_CLASSES,
    _fuzz_individual_class,
    _fuzz_sequence_class,
    run_expanded_fuzzer,
)


class TestStage06261ProtocolValidation:
    """Rigorous test suite for protocol resilience, sequence validation, and corpus regression."""

    @pytest.mark.parametrize("cls_name", ALL_INDIVIDUAL_CLASSES)
    def test_01_individual_fuzz_classes_reject_safely(self, cls_name: str) -> None:
        """Tests that each of the 35 individual mutation classes fails closed safely across iterations."""
        rng = random.Random(20260626 + hash(cls_name) % 10000)
        cap_secret = "test_capability_secret_fuzz_probe_12345678"
        for i in range(25):
            sub_rng = random.Random(rng.randint(0, 2**32 - 1))
            ok, detail = _fuzz_individual_class(
                cls_name,
                sub_rng,
                base_seed=20260626,
                iteration=i,
                cap_secret=cap_secret,
            )
            assert ok is True, f"Fuzz class '{cls_name}' failed at iteration {i}: {detail}"

    @pytest.mark.parametrize("seq_name", SEQUENCE_10_CLASSES)
    def test_02_sequence_fuzz_classes_fail_closed(self, seq_name: str) -> None:
        """Tests that all 10 state-machine sequence mutations fail closed deterministically."""
        rng = random.Random(20260626 + hash(seq_name) % 10000)
        cap_secret = "test_capability_secret_sequence_probe_87654321"
        for i in range(20):
            sub_rng = random.Random(rng.randint(0, 2**32 - 1))
            ok, detail = _fuzz_sequence_class(
                seq_name,
                sub_rng,
                base_seed=20260626,
                iteration=i,
                cap_secret=cap_secret,
            )
            assert ok is True, f"Sequence class '{seq_name}' failed at iteration {i}: {detail}"

    def test_03_persistent_corpus_manifest_and_samples_exist(self) -> None:
        """Verifies that the persistent regression corpus was generated and records all 45 classes."""
        corpus_dir = ROOT / "experiments" / "scratch" / "fuzz_corpus" / "stage_0_6_26_1"
        manifest_file = corpus_dir / "corpus_manifest.json"
        assert manifest_file.exists(), "Corpus manifest does not exist on disk"

        manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
        assert manifest["version"] == "0.6.26.1"
        assert len(manifest["individual_classes"]) == 35
        assert len(manifest["sequence_classes"]) == 10
        assert len(manifest["samples"]) == 35

        for cls_name, sample_fname in manifest["samples"].items():
            sample_path = corpus_dir / sample_fname
            assert sample_path.exists(), f"Corpus sample '{sample_fname}' missing"
            sample_data = json.loads(sample_path.read_text(encoding="utf-8"))
            assert sample_data["class"] == cls_name
            assert sample_data["status"] == "SAFE_REJECTION_VERIFIED"
            assert sample_data["iterations_passed"] > 0

    def test_04_campaign_runner_clean_pass(self, tmp_path: Path) -> None:
        """Executes a mini campaign run via run_expanded_fuzzer and asserts 0 failures."""
        res = run_expanded_fuzzer(
            seed=20260626,
            iterations_per_individual_class=10,
            iterations_per_sequence_class=10,
            corpus_dir=tmp_path / "test_corpus",
        )
        assert res["all_passed"] is True
        assert res["failures_count"] == 0
        assert res["total_individual_cases"] == 350
        assert res["total_sequence_cases"] == 100
        assert res["total_cases_executed"] == 450
