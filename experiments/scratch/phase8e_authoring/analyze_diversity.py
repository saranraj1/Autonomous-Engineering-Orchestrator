"""Portfolio Diversity & Structural Correlation Analysis for the 13 eligible Phase 8E candidates."""

import os
import json
from collections import Counter, defaultdict


def load_json(p: str):
    with open(p, "r", encoding="utf-8") as f:
        return json.load(f)


def analyze_diversity():
    audit_data = load_json("scratch/phase8e_authoring/reports/phase8e3_portfolio_audit.json")
    eligible = audit_data["eligible_candidates"]

    print("=== DIVERSITY ANALYSIS ===")
    print(f"Total Eligible Candidates: {len(eligible)}")

    # 1. Tier Distribution
    tier_counts = Counter(c["tier"] for c in eligible)
    print("\n--- Tier Distribution ---")
    for t, cnt in sorted(tier_counts.items()):
        print(f"  {t}: {cnt}")

    # 2. Domain Distribution
    domain_counts = Counter(c["domain_family"] for c in eligible)
    print("\n--- Domain Distribution ---")
    for d, cnt in sorted(domain_counts.items(), key=lambda x: -x[1]):
        print(f"  {d}: {cnt}")

    # 3. Affected Files Count Distribution
    files_counts = Counter(c["affected_files_count"] for c in eligible)
    print("\n--- Affected Files Count Distribution ---")
    for fc, cnt in sorted(files_counts.items()):
        print(f"  {fc} files: {cnt}")

    # 4. Detailed candidate breakdown
    print("\n--- Candidate Structural Matrix ---")
    for c in eligible:
        cid = c["candidate_id"]
        tier = c["tier"]
        domain = c["domain_family"]
        af = c["affected_files_count"]
        tf = len(c["target_files"])
        title = c["title"]
        print(f"[{cid}] ({tier}, {af} files, target {tf} files): {title}")
        print(f"    Domain: {domain}")
        print(f"    Topology: {c['dependency_graph_characteristics']}")
        print(f"    State/Concurrency: {c['state_concurrency_requirements']}")
        print(f"    Expected Failure: {c['expected_non_local_failure_modes']}")
        print(f"    Target files: {c['target_files']}")
        print()


if __name__ == "__main__":
    analyze_diversity()
