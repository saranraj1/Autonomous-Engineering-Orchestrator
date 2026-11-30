"""Integration tests for Phase 4 Moat: Internal SWE-bench Harness & Org Constitution Packs."""

from __future__ import annotations

from src.benchmarking.swebench_runner import InternalBenchmarkHarness
from src.constitution.loader import ConstitutionLoader
from src.constitution.models import ConstitutionRule, InvariantCategory
from src.constitution.org_packs import OrgConstitutionPackStore


def test_internal_swebench_harness_generates_deterministic_scorecard():
    harness = InternalBenchmarkHarness()
    sc1 = harness.run_suite(provider="gemini", model="gemini-2.5-pro")
    sc2 = harness.run_suite(provider="gemini", model="gemini-2.5-pro")

    assert sc1.total_cases == 3
    assert sc1.passed_cases == 3
    assert sc1.accuracy == 1.0
    assert sc1.evidence_hash == sc2.evidence_hash
    assert len(sc1.evidence_hash) == 64


def test_org_constitution_pack_inheritance_into_workspace_spec(tmp_path):
    store = OrgConstitutionPackStore(base_dir=tmp_path / "org_packs")
    store.save_pack(
        org_id="acme-sec",
        pack_id="soc2-strict",
        version="v2.1",
        rules=[
            ConstitutionRule(
                id="ORG-SOC2-001",
                title="Mandatory SAST Gate",
                category=InvariantCategory.SYSTEM_SECURITY,
                precedence=InvariantCategory.SYSTEM_SECURITY.value,
                normative_text="No PR may merge without SAST and pytest verification.",
                source_file="org_pack:soc2-strict.md",
            )
        ],
    )

    ws = tmp_path / "project_repo"
    ws.mkdir()
    loader = ConstitutionLoader(root_dir=ws)
    effective = loader.load_effective_spec(workspace_path=ws, org_id="acme-sec", org_pack_store=store)
    rule_ids = [r.id for r in effective.rules]
    assert "ORG-SOC2-001" in rule_ids
    assert "org:soc2-strict@v2.1" in effective.provenance
