with open("scratch/phase8e_authoring/run_phase8e9_portfolio_audit.py", "r", encoding="utf-8") as f:
    code = f.read()

# Add Batch 7 rejections to HISTORICAL_REJECTIONS
old_rejections_end = '''        "governance_action": "PRESERVED_REJECTED",
        "details": "Hermetic workspace reconstruction did not deterministically match expected verification outcomes during automated qualification.",
    },
]'''

new_rejections_end = '''        "governance_action": "PRESERVED_REJECTED",
        "details": "Hermetic workspace reconstruction did not deterministically match expected verification outcomes during automated qualification.",
    },
    {
        "candidate_id": "p8e-calibration-40",
        "tier": "Tier 2",
        "batch": "Batch 7",
        "title": "Bounded Work-Stealing Task Scheduler with Thief Contention Arbitration",
        "failed_gate": "GATE_1",
        "failure_class": "ORACLE_TEST_FAILURE",
        "candidate_defect_vs_harness": "CANDIDATE_DEFECT",
        "governance_action": "PRESERVED_REJECTED",
        "details": "In test_acceptance.py, work stealing distribution assertion failed due to concurrent execution timing where worker 0 drained deque before worker 1 thief probe.",
    },
    {
        "candidate_id": "p8e-calibration-41",
        "tier": "Tier 3",
        "batch": "Batch 7",
        "title": "Raft Consensus State Machine with AppendEntries RPC & Leader Heartbeats",
        "failed_gate": "GATE_1",
        "failure_class": "ORACLE_TEST_FAILURE",
        "candidate_defect_vs_harness": "CANDIDATE_DEFECT",
        "governance_action": "PRESERVED_REJECTED",
        "details": "In test_acceptance.py, follower node state machine did not observe committed command because follower commit index advancement occurs on subsequent heartbeat.",
    },
]'''

assert old_rejections_end in code, "old_rejections_end not found"
code = code.replace(old_rejections_end, new_rejections_end)

# Fix benchmark_freeze_status line
code = code.replace(
    '"benchmark_freeze_status": "UNFROZEN (N=36 eligible, target N=60)"',
    '"benchmark_freeze_status": f"UNFROZEN (N={total_eligible} eligible, target N={target_total})"',
)

with open("scratch/phase8e_authoring/run_phase8e9_portfolio_audit.py", "w", encoding="utf-8") as f:
    f.write(code)

print("Updated run_phase8e9_portfolio_audit.py successfully!")
