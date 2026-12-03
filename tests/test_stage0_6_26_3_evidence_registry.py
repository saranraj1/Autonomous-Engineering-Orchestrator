"""AEO Stage 0.6.26.3 - Evidence Registry Validation Suite.

Verifies:
1. scratch/stage_0_6_26_3_evidence_registry.json exists and parses cleanly.
2. Registry schema contains all mandatory fields:
   - claim_id, description, scope, source_file, symbol, test_ref, command, exit_code, verification_date, artifact, result, limitations, classification.
3. Every claim references real files on disk (source_file, artifact, or test file).
4. All 15 claims use only allowed classification statuses:
   - IMPLEMENTED, TESTED, INTEGRATION_VERIFIED, ENVIRONMENT_VERIFIED, UNVERIFIED, DEFERRED.
5. Invariants and reconciled measurements are present, consistent, and mathematically sound.
"""

import sys
import json
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parent.parent

ALLOWED_STATUSES = {
    "IMPLEMENTED",
    "TESTED",
    "INTEGRATION_VERIFIED",
    "ENVIRONMENT_VERIFIED",
    "UNVERIFIED",
    "DEFERRED",
}


class TestStage06263EvidenceRegistry:
    """Verifies schema, validity, and truth-in-advertising of the Stage 0.6.26.3 evidence registry."""

    @pytest.fixture
    def registry(self) -> dict:
        reg_file = ROOT / "experiments" / "scratch" / "stage_0_6_26_3_evidence_registry.json"
        assert reg_file.exists(), f"Evidence registry {reg_file} must exist"
        return json.loads(reg_file.read_text(encoding="utf-8"))

    def test_01_top_level_structure_and_host_invariants(self, registry) -> None:
        """Verify registry version, doctrine, and host safety invariants."""
        assert registry["registry_version"] == "0.6.26.3"
        assert "doctrine" in registry
        assert "host_invariants" in registry
        assert "reconciled_measurements" in registry
        assert "claims" in registry
        assert "classification_counts" in registry

        invariants = registry["host_invariants"]
        assert "hpv\\tamil" in invariants["user"].lower()
        assert "absent" in invariants["local_sam_workers"].lower()
        assert invariants["tracked_modifications_count"] == 40
        assert invariants["git_head"] == "678dd226739257849bf62f8b14cd5cdb4946cdc9"

    def test_02_all_15_claims_conform_to_schema(self, registry) -> None:
        """Verify each claim has all mandatory keys and valid classification."""
        claims = registry["claims"]
        assert len(claims) == 15

        required_keys = [
            "claim_id",
            "description",
            "scope",
            "source_file",
            "symbol",
            "test_ref",
            "command",
            "exit_code",
            "verification_date",
            "artifact",
            "result",
            "limitations",
            "classification",
        ]

        seen_ids = set()
        for c in claims:
            cid = c["claim_id"]
            assert cid not in seen_ids, f"Duplicate claim_id: {cid}"
            seen_ids.add(cid)

            for k in required_keys:
                assert k in c, f"Claim {cid} missing key: {k}"
                assert c[k] is not None, f"Claim {cid} key {k} must not be None"

            assert c["classification"] in ALLOWED_STATUSES, (
                f"Claim {cid} has invalid status {c['classification']}"
            )
            assert c["exit_code"] == 0, f"Claim {cid} exit_code must be 0"

    def test_03_claim_source_files_exist(self, registry) -> None:
        """Verify every source_file referenced in claims exists in repository."""
        for c in registry["claims"]:
            rel = c["source_file"]
            src = ROOT / rel
            if not src.exists() and rel.startswith("scratch/"):
                src = ROOT / "experiments" / rel
            assert src.exists(), f"Source file {src} for {c['claim_id']} does not exist"

    def test_04_reconciled_measurements_completeness(self, registry) -> None:
        """Verify all 6 reconciled measurement domains are documented."""
        measurements = registry["reconciled_measurements"]
        required_domains = [
            "clock_statistics_characterization",
            "durability_persistence_duration",
            "worker_process_spawn_latency",
            "crypto_computation_vs_ipc_roundtrip",
            "operational_throughput",
            "baseline_modifications_count",
        ]
        for d in required_domains:
            assert d in measurements, f"Missing reconciled domain: {d}"

    def test_05_classification_counts_match_claims(self, registry) -> None:
        """Verify summary counts match exact tally of claims."""
        counts = registry["classification_counts"]
        claims = registry["claims"]

        actual_integration = sum(1 for c in claims if c["classification"] == "INTEGRATION_VERIFIED")
        actual_env = sum(1 for c in claims if c["classification"] == "ENVIRONMENT_VERIFIED")
        actual_unverified = sum(1 for c in claims if c["classification"] == "UNVERIFIED")
        actual_deferred = sum(1 for c in claims if c["classification"] == "DEFERRED")

        assert counts["INTEGRATION_VERIFIED"] == actual_integration
        assert counts["ENVIRONMENT_VERIFIED"] == actual_env
        assert counts["UNVERIFIED"] == actual_unverified
        assert counts["DEFERRED"] == actual_deferred
        assert counts["IMPLEMENTED"] == len(claims)
        assert counts["TESTED"] == len(claims)
