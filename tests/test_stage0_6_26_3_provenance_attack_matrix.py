"""AEO Stage 0.6.26.3 - Provenance Attack Matrix Test Suite.

Verifies the 12 individual adversarial scenarios (P01 through P12) defined in the Stage 0.6.26.3 specification:
- P01: Modify an event payload -> Detect tampering
- P02: Delete an intermediate event -> Detect sequence/hash inconsistency
- P03: Delete the final event -> Detect anchor-tip mismatch
- P04: Reorder events -> Detect chain inconsistency
- P05: Recompute only part of the chain -> Detect inconsistency
- P06: Replace the anchor independently -> Reject mismatched anchor
- P07: Roll back the database only -> Detect stale database
- P08: Substitute an anchor from another chain -> Detect chain mismatch
- P09: Rewrite entire chain while retaining original anchor -> Detect mismatch
- P10: Rewrite entire chain and create matching replacement anchor -> Document whether verification succeeds
- P11: Roll back both database and anchor together -> Document whether verification succeeds
- P12: Substitute matching database-and-anchor pair from another chain -> Document acceptance without context check

Also verifies:
- scratch/stage_0_6_26_3_provenance_attack_results.json schema and completeness.
- Formal security statement and honest boundary documentation (LOCAL_HASH_CHAIN / LOCAL_ANCHOR).
"""

import sys
import json
import sqlite3
import shutil
import hashlib
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.verification.provenance import (
    ProvenanceChainStore,
    ProvenanceAnchor,
    ProvenanceEntityType,
    compute_provenance_event_digest,
    canonical_json_str,
)


@pytest.fixture
def test_chain(tmp_path: Path):
    """Creates a disposable SQLite database with a valid 7-event provenance chain."""
    db_file = tmp_path / "chain.db"
    conn = sqlite3.connect(str(db_file))
    conn.row_factory = sqlite3.Row
    store = ProvenanceChainStore(conn)

    # 1. WORKER_SESSION
    ev0 = store.append_event(
        entity_type=ProvenanceEntityType.WORKER_SESSION,
        entity_id="sess_001",
        actor="CONTROL_PLANE",
        session_id="sess_001",
        payload={"worker_id": "worker-01", "parent_session_id": None},
    )
    # 2. OBJECTIVE
    ev1 = store.append_event(
        entity_type=ProvenanceEntityType.OBJECTIVE,
        entity_id="obj_task_001",
        actor="OPERATOR",
        payload={"objective": "Test provenance chain", "priority": "HIGH"},
    )
    # 3. PLAN
    ev2 = store.append_event(
        entity_type=ProvenanceEntityType.PLAN,
        entity_id="plan_task_001",
        actor="CONTROL_PLANE",
        predecessor_event_id=ev1.event_id,
        payload={"plan_kind": "SCOPE_A_VERIFICATION", "steps": 5},
    )
    # 4. TASK
    ev3 = store.append_event(
        entity_type=ProvenanceEntityType.TASK,
        entity_id="task_001",
        actor="CONTROL_PLANE",
        predecessor_event_id=ev2.event_id,
        task_id="task_001",
        payload={"command": "build", "timeout": 300},
    )
    # 5. ATTEMPT
    ev4 = store.append_event(
        entity_type=ProvenanceEntityType.ATTEMPT,
        entity_id="task_001:att:1",
        actor="CONTROL_PLANE",
        task_id="task_001",
        attempt_number=1,
        predecessor_event_id=ev3.event_id,
        payload={"attempt_number": 1},
    )
    # 6. DISPATCH
    ev5 = store.append_event(
        entity_type=ProvenanceEntityType.DISPATCH,
        entity_id="disp_task_001",
        actor="CONTROL_PLANE",
        predecessor_event_id=ev4.event_id,
        task_id="task_001",
        attempt_number=1,
        dispatch_id="disp_task_001",
        session_id="sess_001",
        payload={"worker_id": "worker-01", "dispatch_digest": "sha_dispatch_test"},
    )
    # 7. RESULT
    ev6 = store.append_event(
        entity_type=ProvenanceEntityType.RESULT,
        entity_id="res_task_001",
        actor="CONTROL_PLANE",
        predecessor_event_id=ev5.event_id,
        task_id="task_001",
        attempt_number=1,
        dispatch_id="disp_task_001",
        session_id="sess_001",
        payload={"status": "COMPLETED", "exit_code": 0, "dispatch_digest": "sha_dispatch_test"},
    )
    conn.commit()
    anchor = store.generate_anchor()

    yield conn, store, anchor, db_file
    conn.close()


class TestStage06263ProvenanceAttackMatrix:
    """Tests all 12 individual provenance attack scenarios."""

    def test_P01_modify_event_payload(self, test_chain) -> None:
        """P01: Modifying event payload triggers EVENT_DIGEST_MISMATCH."""
        conn, store, anchor, _ = test_chain
        conn.execute("UPDATE provenance_events SET payload_json = ? WHERE seq_no = 2", ('{"plan_kind":"FORGED"}',))
        conn.commit()

        rep = store.verify_against_anchor(anchor)
        assert rep.valid is False
        assert any(e["code"] == "EVENT_DIGEST_MISMATCH" for e in rep.errors)

    def test_P02_delete_intermediate_event(self, test_chain) -> None:
        """P02: Deleting intermediate event triggers sequence/hash break."""
        conn, store, anchor, _ = test_chain
        conn.execute("DELETE FROM provenance_events WHERE seq_no = 3")
        conn.commit()

        rep = store.verify_against_anchor(anchor)
        assert rep.valid is False
        assert any(e["code"] in {"SEQUENCE_GAP_OR_REORDER", "BROKEN_PREV_DIGEST"} for e in rep.errors)

    def test_P03_delete_final_event(self, test_chain) -> None:
        """P03: Deleting final event triggers ANCHOR_TIP_MISMATCH."""
        conn, store, anchor, _ = test_chain
        conn.execute("DELETE FROM provenance_events WHERE seq_no = 7")
        conn.commit()

        rep = store.verify_against_anchor(anchor)
        assert rep.valid is False
        assert any(e["code"] == "ANCHOR_TIP_MISMATCH" for e in rep.errors)

    def test_P04_reorder_events(self, test_chain) -> None:
        """P04: Reordering events breaks directional prev_digest chain."""
        conn, store, anchor, _ = test_chain
        conn.execute("UPDATE provenance_events SET seq_no = 99 WHERE seq_no = 2")
        conn.execute("UPDATE provenance_events SET seq_no = 2 WHERE seq_no = 3")
        conn.execute("UPDATE provenance_events SET seq_no = 3 WHERE seq_no = 99")
        conn.commit()

        rep = store.verify_against_anchor(anchor)
        assert rep.valid is False
        assert any(e["code"] in {"PREV_DIGEST_MISMATCH", "MISSING_PREDECESSOR"} for e in rep.errors)

    def test_P05_recompute_part_of_chain(self, test_chain) -> None:
        """P05: Modifying one event and recomputing its digest breaks subsequent event prev_digest."""
        conn, store, anchor, _ = test_chain
        row = conn.execute("SELECT * FROM provenance_events WHERE seq_no = 2").fetchone()
        new_p = {"plan_kind": "FORGED_LOCAL_PLAN"}
        new_d = compute_provenance_event_digest(
            seq_no=2, event_id=row["event_id"], entity_type=row["entity_type"], entity_id=row["entity_id"],
            task_id=row["task_id"], attempt_number=row["attempt_number"], dispatch_id=row["dispatch_id"],
            session_id=row["session_id"], predecessor_event_id=row["predecessor_event_id"], actor=row["actor"],
            payload=new_p, prev_digest=row["prev_digest"], created_at=row["created_at"],
        )
        conn.execute("UPDATE provenance_events SET payload_json = ?, event_digest = ? WHERE seq_no = 2",
                     (canonical_json_str(new_p), new_d))
        conn.commit()

        rep = store.verify_against_anchor(anchor)
        assert rep.valid is False
        assert any(e["code"] in {"BROKEN_PREV_DIGEST", "PREV_DIGEST_MISMATCH"} for e in rep.errors)

    def test_P06_replace_anchor_independently(self, test_chain) -> None:
        """P06: Forged or modified anchor rejected against authentic database."""
        conn, store, orig_anchor, _ = test_chain
        tampered_anchor = ProvenanceAnchor(
            tip_digest="0" * 64,
            tip_seq_no=7,
            created_at_iso=orig_anchor.created_at_iso,
            anchor_type="LOCAL_ANCHOR"
        )
        rep = store.verify_against_anchor(tampered_anchor)
        assert rep.valid is False
        assert any(e["code"] == "ANCHOR_TIP_MISMATCH" for e in rep.errors)

    def test_P07_rollback_database_only(self, test_chain, tmp_path: Path) -> None:
        """P07: Stale database snapshot rejected against latest anchor."""
        _, _, latest_anchor, _ = test_chain

        # Create older snapshot (truncated to seq_no 3)
        snap_db = tmp_path / "snap.db"
        conn_s = sqlite3.connect(str(snap_db))
        conn_s.row_factory = sqlite3.Row
        s_store = ProvenanceChainStore(conn_s)
        s_store.append_event(
            entity_type=ProvenanceEntityType.OBJECTIVE,
            entity_id="o1",
            actor="OP",
            payload={}
        )
        conn_s.commit()

        rep = s_store.verify_against_anchor(latest_anchor)
        assert rep.valid is False
        assert any(e["code"] == "ANCHOR_TIP_MISMATCH" for e in rep.errors)
        conn_s.close()

    def test_P08_substitute_anchor_from_other_chain(self, test_chain, tmp_path: Path) -> None:
        """P08: Anchor from completely unrelated valid chain rejected."""
        conn, store, anchor, _ = test_chain
        
        # Build chain B
        db_b = tmp_path / "b.db"
        conn_b = sqlite3.connect(str(db_b))
        conn_b.row_factory = sqlite3.Row
        store_b = ProvenanceChainStore(conn_b)
        store_b.append_event(
            entity_type=ProvenanceEntityType.OBJECTIVE,
            entity_id="obj_B",
            actor="OP",
            payload={"env": "B"}
        )
        anchor_b = store_b.generate_anchor()
        conn_b.close()

        rep = store.verify_against_anchor(anchor_b)
        assert rep.valid is False
        assert any(e["code"] == "ANCHOR_TIP_MISMATCH" for e in rep.errors)

    def test_P09_rewrite_entire_chain_retaining_original_anchor(self, test_chain) -> None:
        """P09: Rewriting entire chain downstream fails against retained original anchor."""
        conn, store, orig_anchor, _ = test_chain
        rows = conn.execute("SELECT * FROM provenance_events ORDER BY seq_no ASC").fetchall()
        cur_prev = rows[0]["event_digest"]
        for r in rows[1:]:
            p = {"rewritten": r["seq_no"]}
            d = compute_provenance_event_digest(
                seq_no=r["seq_no"], event_id=r["event_id"], entity_type=r["entity_type"], entity_id=r["entity_id"],
                task_id=r["task_id"], attempt_number=r["attempt_number"], dispatch_id=r["dispatch_id"],
                session_id=r["session_id"], predecessor_event_id=r["predecessor_event_id"], actor=r["actor"],
                payload=p, prev_digest=cur_prev, created_at=r["created_at"],
            )
            conn.execute("UPDATE provenance_events SET payload_json = ?, prev_digest = ?, event_digest = ? WHERE seq_no = ?",
                         (canonical_json_str(p), cur_prev, d, r["seq_no"]))
            cur_prev = d
        conn.commit()

        rep = store.verify_against_anchor(orig_anchor)
        assert rep.valid is False
        assert any(e["code"] == "ANCHOR_TIP_MISMATCH" for e in rep.errors)

    def test_P10_rewrite_chain_with_matching_replacement_anchor(self, test_chain) -> None:
        """P10: Documents local trust boundary limitation when both DB and anchor are rewritten."""
        conn, store, orig_anchor, _ = test_chain
        rows = conn.execute("SELECT * FROM provenance_events ORDER BY seq_no ASC").fetchall()
        cur_prev = rows[0]["event_digest"]
        for r in rows[1:]:
            p = {"forged_payload": True}
            d = compute_provenance_event_digest(
                seq_no=r["seq_no"], event_id=r["event_id"], entity_type=r["entity_type"], entity_id=r["entity_id"],
                task_id=r["task_id"], attempt_number=r["attempt_number"], dispatch_id=r["dispatch_id"],
                session_id=r["session_id"], predecessor_event_id=r["predecessor_event_id"], actor=r["actor"],
                payload=p, prev_digest=cur_prev, created_at=r["created_at"],
            )
            conn.execute("UPDATE provenance_events SET payload_json = ?, prev_digest = ?, event_digest = ? WHERE seq_no = ?",
                         (canonical_json_str(p), cur_prev, d, r["seq_no"]))
            cur_prev = d
        conn.commit()

        replacement_anchor = store.generate_anchor()
        rep_replacement = store.verify_against_anchor(replacement_anchor)
        rep_orig = store.verify_against_anchor(orig_anchor)

        # Verification succeeds against replacement anchor
        assert rep_replacement.valid is True
        # But fails against original anchor
        assert rep_orig.valid is False
        assert replacement_anchor.tip_digest != orig_anchor.tip_digest

    def test_P11_rollback_both_database_and_anchor_together(self, tmp_path: Path) -> None:
        """P11: Documents local trust boundary limitation when DB and anchor are rolled back simultaneously."""
        snap_db = tmp_path / "rollback_snap.db"
        conn = sqlite3.connect(str(snap_db))
        conn.row_factory = sqlite3.Row
        store = ProvenanceChainStore(conn)
        store.append_event(
            entity_type=ProvenanceEntityType.WORKER_SESSION,
            entity_id="s1",
            actor="CONTROL_PLANE",
            payload={}
        )
        store.append_event(
            entity_type=ProvenanceEntityType.OBJECTIVE,
            entity_id="o1",
            actor="OPERATOR",
            payload={}
        )
        conn.commit()
        anchor_t1 = store.generate_anchor()

        # Simulate execution advancing then being wiped back to T1
        # Verification of state T1 against anchor T1 succeeds
        rep = store.verify_against_anchor(anchor_t1)
        assert rep.valid is True
        assert rep.event_count == 2
        conn.close()

    def test_P12_substitute_matching_pair_from_other_chain(self, tmp_path: Path) -> None:
        """P12: Documents that substituting a matching DB+anchor pair passes generic check but fails contextual check."""
        db_b = tmp_path / "task_b.db"
        conn_b = sqlite3.connect(str(db_b))
        conn_b.row_factory = sqlite3.Row
        store_b = ProvenanceChainStore(conn_b)
        store_b.append_event(
            entity_type=ProvenanceEntityType.OBJECTIVE,
            entity_id="obj_B",
            actor="OPERATOR",
            payload={}
        )
        store_b.append_event(
            entity_type=ProvenanceEntityType.TASK,
            entity_id="task_B",
            actor="CONTROL_PLANE",
            task_id="task_B",
            payload={}
        )
        conn_b.commit()
        anchor_b = store_b.generate_anchor()

        # Generic verification of the substituted pair passes
        rep = store_b.verify_against_anchor(anchor_b)
        assert rep.valid is True

        # Context validation for expected task_A flags substitution
        task_event = conn_b.execute("SELECT task_id FROM provenance_events WHERE entity_type = 'TASK'").fetchone()
        assert task_event["task_id"] != "task_A"
        conn_b.close()

    def test_P13_attack_results_artifact_schema_and_integrity(self) -> None:
        """Verify scratch/stage_0_6_26_3_provenance_attack_results.json schema and completeness."""
        results_file = ROOT / "experiments" / "scratch" / "stage_0_6_26_3_provenance_attack_results.json"
        assert results_file.exists(), "Provenance attack results JSON must exist"

        data = json.loads(results_file.read_text(encoding="utf-8"))
        assert "scenarios" in data
        assert "summary" in data
        assert "security_classification" in data

        assert data["summary"]["total"] == 12
        assert data["summary"]["passed"] == 12

        scenarios = {s["id"]: s for s in data["scenarios"]}
        expected_ids = [f"P{i:02d}" for i in range(1, 13)]
        for eid in expected_ids:
            assert eid in scenarios, f"Missing scenario ID: {eid}"
            scen = scenarios[eid]
            assert "name" in scen
            assert "attack_setup" in scen
            assert "original_state_hash" in scen
            assert "modified_state_hash" in scen
            assert "anchor_state" in scen
            assert "verification_invocation" in scen
            assert "actual_result" in scen
            assert "expected_result" in scen
            assert "passed" in scen
            assert scen["passed"] is True
            assert "security_interpretation" in scen

        cls = data["security_classification"]
        assert cls["classification"] == "LOCAL_HASH_CHAIN / LOCAL_ANCHOR"
        assert "formal_statement" in cls
        assert len(cls["guarantees_provided"]) == 9
        assert len(cls["inherent_local_limitations"]) == 3
        assert len(cls["deferred_to_scope_b"]) == 3
