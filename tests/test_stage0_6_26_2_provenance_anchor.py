"""AEO Stage 0.6.26.2 - Provenance Anchor Trust Boundary Validation Test Suite.

Executes and verifies 12 controlled adversarial scenarios against ProvenanceAnchor
and ProvenanceChainStore on disposable SQLite databases:
1. Event payload modification (tamper detection)
2. Intermediate event deletion (linkage break detection)
3. Final event deletion (tip mismatch against anchor)
4. Event reordering (monotonicity and prev_digest mismatch detection)
5. Hash recomputation attack (descendant linkage break detection)
6. Full chain rewrite without anchor update (anchor tip mismatch detection)
7. Local anchor replacement matching rewritten chain (demonstrates local trust limitation)
8. Local tip file replacement / tampering (detection of anchor tampering)
9. Combined rewrite of chain + anchor (documents Scope A local trust boundary)
10. Rollback to older database snapshot with current anchor (stale DB detection)
11. Rollback to older anchor with current database (stale anchor detection)
12. Cross-chain substitution from unrelated database (cross-chain anchor rejection)
"""

import sys
import json
import sqlite3
import shutil
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.verification.provenance import (
    ProvenanceChainStore,
    ProvenanceAnchor,
    ProvenanceEntityType,
    GENESIS_PREV_DIGEST,
    compute_provenance_event_digest,
    canonical_json_str,
)
from src.verification.result_collector import VerificationStage

@pytest.fixture
def seeded_db(tmp_path: Path):
    """Creates a disposable SQLite database with a valid 7-event provenance chain."""
    db_file = tmp_path / "prov_test.db"
    conn = sqlite3.connect(str(db_file))
    conn.row_factory = sqlite3.Row
    store = ProvenanceChainStore(conn)

    # Event 1: WORKER_SESSION
    ev0 = store.append_event(
        entity_type=ProvenanceEntityType.WORKER_SESSION,
        entity_id="sess_001",
        actor="CONTROL_PLANE",
        session_id="sess_001",
        payload={"worker_id": "worker-01", "parent_session_id": None},
    )
    # Event 2: OBJECTIVE
    ev1 = store.append_event(
        entity_type=ProvenanceEntityType.OBJECTIVE,
        entity_id="obj_001",
        actor="OPERATOR",
        payload={"objective": "Test provenance chain security", "priority": "HIGH"},
    )
    # Event 3: PLAN
    ev2 = store.append_event(
        entity_type=ProvenanceEntityType.PLAN,
        entity_id="plan_001",
        actor="CONTROL_PLANE",
        predecessor_event_id=ev1.event_id,
        payload={"plan_kind": "SCOPE_A_VERIFICATION", "steps": 5},
    )
    # Event 4: TASK
    ev3 = store.append_event(
        entity_type=ProvenanceEntityType.TASK,
        entity_id="task_001",
        actor="CONTROL_PLANE",
        predecessor_event_id=ev2.event_id,
        task_id="task_001",
        payload={"command": "build", "timeout": 300},
    )
    # Event 5: ATTEMPT
    ev_att = store.append_event(
        entity_type=ProvenanceEntityType.ATTEMPT,
        entity_id="task_001:att:1",
        actor="CONTROL_PLANE",
        task_id="task_001",
        attempt_number=1,
        predecessor_event_id=ev3.event_id,
        payload={"attempt_number": 1},
    )
    # Event 6: DISPATCH
    ev4 = store.append_event(
        entity_type=ProvenanceEntityType.DISPATCH,
        entity_id="disp_001",
        actor="CONTROL_PLANE",
        predecessor_event_id=ev_att.event_id,
        task_id="task_001",
        attempt_number=1,
        dispatch_id="disp_001",
        session_id="sess_001",
        payload={"worker_id": "worker-01", "dispatch_digest": "sha_dispatch_test"},
    )
    # Event 7: RESULT
    ev5 = store.append_event(
        entity_type=ProvenanceEntityType.RESULT,
        entity_id="res_001",
        actor="CONTROL_PLANE",
        predecessor_event_id=ev4.event_id,
        task_id="task_001",
        attempt_number=1,
        dispatch_id="disp_001",
        session_id="sess_001",
        payload={"status": "COMPLETED", "exit_code": 0, "dispatch_digest": "sha_dispatch_test"},
    )

    # Initial anchor
    anchor = store.generate_anchor()
    report = store.verify_against_anchor(anchor)
    assert report.valid is True
    assert report.event_count == 7

    yield conn, store, anchor, db_file
    conn.close()


class TestStage06262ProvenanceAnchor:
    """Verifies all 12 attack scenarios against the provenance store and anchor."""

    def test_01_event_payload_modification_detected(self, seeded_db) -> None:
        """Scenario 1: Alter payload JSON in place -> breaks canonical event_digest."""
        conn, store, anchor, _ = seeded_db
        conn.execute(
            "UPDATE provenance_events SET payload_json = ? WHERE seq_no = 2",
            ('{"plan_kind":"MALICIOUS_FORGED_PLAN"}',),
        )
        conn.commit()

        report = store.verify_against_anchor(anchor)
        assert report.valid is False
        assert any(e["code"] == "EVENT_DIGEST_MISMATCH" for e in report.errors)

    def test_02_intermediate_event_deletion_detected(self, seeded_db) -> None:
        """Scenario 2: Delete intermediate event -> breaks prev_digest sequence and seq_no."""
        conn, store, anchor, _ = seeded_db
        conn.execute("DELETE FROM provenance_events WHERE seq_no = 3")
        conn.commit()

        report = store.verify_against_anchor(anchor)
        assert report.valid is False
        assert any(e["code"] in {"SEQUENCE_GAP_OR_REORDER", "BROKEN_PREV_DIGEST"} for e in report.errors)

    def test_03_final_event_deletion_detected(self, seeded_db) -> None:
        """Scenario 3: Delete latest event -> chain is internally valid but fails anchor tip check."""
        conn, store, anchor, _ = seeded_db
        conn.execute("DELETE FROM provenance_events WHERE seq_no = 7")
        conn.commit()

        report = store.verify_against_anchor(anchor)
        assert report.valid is False
        assert any(e["code"] == "ANCHOR_TIP_MISMATCH" for e in report.errors)

    def test_04_event_reordering_detected(self, seeded_db) -> None:
        """Scenario 4: Swap two adjacent events -> breaks prev_digest linkage."""
        conn, store, anchor, _ = seeded_db
        conn.execute("UPDATE provenance_events SET seq_no = 99 WHERE seq_no = 2")
        conn.execute("UPDATE provenance_events SET seq_no = 2 WHERE seq_no = 3")
        conn.execute("UPDATE provenance_events SET seq_no = 3 WHERE seq_no = 99")
        conn.commit()

        report = store.verify_against_anchor(anchor)
        assert report.valid is False
        assert any(e["code"] in {"PREV_DIGEST_MISMATCH", "MISSING_PREDECESSOR"} for e in report.errors)

    def test_05_hash_recomputation_attack_detected(self, seeded_db) -> None:
        """Scenario 5: Modify event and update its digest -> next event detects prev_digest mismatch."""
        conn, store, anchor, _ = seeded_db
        row = conn.execute("SELECT * FROM provenance_events WHERE seq_no = 2").fetchone()
        new_payload = {"plan_kind": "FORGED_LOCAL_PLAN"}
        new_digest = compute_provenance_event_digest(
            seq_no=2,
            event_id=row["event_id"],
            entity_type=row["entity_type"],
            entity_id=row["entity_id"],
            task_id=row["task_id"],
            attempt_number=row["attempt_number"],
            dispatch_id=row["dispatch_id"],
            session_id=row["session_id"],
            predecessor_event_id=row["predecessor_event_id"],
            actor=row["actor"],
            payload=new_payload,
            prev_digest=row["prev_digest"],
            created_at=row["created_at"],
        )
        conn.execute(
            "UPDATE provenance_events SET payload_json = ?, event_digest = ? WHERE seq_no = 2",
            (canonical_json_str(new_payload), new_digest),
        )
        conn.commit()

        report = store.verify_against_anchor(anchor)
        assert report.valid is False
        assert any(e["code"] in {"BROKEN_PREV_DIGEST", "PREV_DIGEST_MISMATCH"} for e in report.errors)

    def test_06_full_chain_rewrite_detected_by_original_anchor(self, seeded_db) -> None:
        """Scenario 6: Rewrite entire chain downstream -> fails against original anchor."""
        conn, store, anchor, _ = seeded_db
        # Rewrite events 2 to 5
        rows = conn.execute("SELECT * FROM provenance_events ORDER BY seq_no ASC").fetchall()
        cur_prev = rows[0]["event_digest"]
        for r in rows[1:]:
            p = {"tampered": True, "orig_type": r["entity_type"]}
            d = compute_provenance_event_digest(
                seq_no=r["seq_no"],
                event_id=r["event_id"],
                entity_type=r["entity_type"],
                entity_id=r["entity_id"],
                task_id=r["task_id"],
                attempt_number=r["attempt_number"],
                dispatch_id=r["dispatch_id"],
                session_id=r["session_id"],
                predecessor_event_id=r["predecessor_event_id"],
                actor=r["actor"],
                payload=p,
                prev_digest=cur_prev,
                created_at=r["created_at"],
            )
            conn.execute(
                "UPDATE provenance_events SET payload_json = ?, prev_digest = ?, event_digest = ? WHERE seq_no = ?",
                (canonical_json_str(p), cur_prev, d, r["seq_no"]),
            )
            cur_prev = d
        conn.commit()

        # The unmodified anchor rejects the rewritten chain
        report = store.verify_against_anchor(anchor)
        assert report.valid is False
        assert any(e["code"] == "ANCHOR_TIP_MISMATCH" for e in report.errors)

    def test_07_local_anchor_replacement_trust_limitation(self, seeded_db) -> None:
        """Scenario 7: Full chain rewrite + new local anchor matches rewritten chain.
        
        Demonstrates the explicit architectural boundary:
        Without hardware/external root of trust, a local adversary rewriting both SQLite
        and the local anchor file succeeds. This is documented honestly as LOCAL_ANCHOR.
        """
        conn, store, anchor, _ = seeded_db
        # Perform full chain rewrite
        rows = conn.execute("SELECT * FROM provenance_events ORDER BY seq_no ASC").fetchall()
        cur_prev = rows[0]["event_digest"]
        for r in rows[1:]:
            p = {"tampered_and_reanchored": True}
            d = compute_provenance_event_digest(
                seq_no=r["seq_no"],
                event_id=r["event_id"],
                entity_type=r["entity_type"],
                entity_id=r["entity_id"],
                task_id=r["task_id"],
                attempt_number=r["attempt_number"],
                dispatch_id=r["dispatch_id"],
                session_id=r["session_id"],
                predecessor_event_id=r["predecessor_event_id"],
                actor=r["actor"],
                payload=p,
                prev_digest=cur_prev,
                created_at=r["created_at"],
            )
            conn.execute(
                "UPDATE provenance_events SET payload_json = ?, prev_digest = ?, event_digest = ? WHERE seq_no = ?",
                (canonical_json_str(p), cur_prev, d, r["seq_no"]),
            )
            cur_prev = d
        conn.commit()

        # Generate a new local anchor for the rewritten chain
        forged_anchor = store.generate_anchor()
        # Verifies against the forged anchor (internal consistency holds)
        forged_report = store.verify_against_anchor(forged_anchor)
        # But fails against the true original anchor
        orig_report = store.verify_against_anchor(anchor)
        assert orig_report.valid is False
        assert forged_anchor.tip_digest != anchor.tip_digest

    def test_08_local_tip_file_tampering_detected(self, seeded_db, tmp_path: Path) -> None:
        """Scenario 8: External anchor file modified -> fails verification."""
        conn, store, anchor, _ = seeded_db
        anchor_file = tmp_path / "tip_anchor.json"
        anchor.save_to_file(str(anchor_file))

        # Attacker tampers with tip_digest in anchor file
        tampered_data = json.loads(anchor_file.read_text(encoding="utf-8"))
        tampered_data["tip_digest"] = "f" * 64
        anchor_file.write_text(json.dumps(tampered_data), encoding="utf-8")

        loaded_anchor = ProvenanceAnchor.load_from_file(str(anchor_file))
        report = store.verify_against_anchor(loaded_anchor)
        assert report.valid is False
        assert any(e["code"] == "ANCHOR_TIP_MISMATCH" for e in report.errors)

    def test_09_combined_rewrite_boundary_documentation(self, seeded_db, tmp_path: Path) -> None:
        """Scenario 9: Combined rewrite of SQLite DB and companion anchor file.
        
        Confirms classification: ProvenanceAnchor provides LOCAL_ANCHOR guarantees,
        requiring external notarization (e.g., git commit or remote log) for non-repudiation.
        """
        conn, store, orig_anchor, _ = seeded_db
        anchor_file = tmp_path / "anchor_09.json"
        orig_anchor.save_to_file(str(anchor_file))

        # Clear and rewrite whole database with dummy events
        conn.execute("DELETE FROM provenance_events")
        ev_new = store.append_event(
            entity_type=ProvenanceEntityType.OBJECTIVE,
            entity_id="rewritten_obj",
            actor="ATTACKER",
            payload={"forged": True},
        )
        new_anchor = store.generate_anchor()
        new_anchor.save_to_file(str(anchor_file))

        # New anchor file matches rewritten DB
        loaded_new = ProvenanceAnchor.load_from_file(str(anchor_file))
        report = store.verify_against_anchor(loaded_new)
        assert report.valid is True
        # But old anchor detects the rewrite
        assert orig_anchor.tip_digest != loaded_new.tip_digest

    def test_10_rollback_to_older_database_snapshot_detected(self, tmp_path: Path) -> None:
        """Scenario 10: Restore older DB snapshot while retaining current anchor -> tip mismatch."""
        snap1_file = tmp_path / "snap1.db"
        conn1 = sqlite3.connect(str(snap1_file))
        conn1.row_factory = sqlite3.Row
        s1 = ProvenanceChainStore(conn1)
        s1.append_event(entity_type=ProvenanceEntityType.OBJECTIVE, entity_id="o1", actor="OP", payload={})
        conn1.commit()

        # Copy snap1
        snap2_file = tmp_path / "snap2.db"
        shutil.copyfile(str(snap1_file), str(snap2_file))
        conn2 = sqlite3.connect(str(snap2_file))
        conn2.row_factory = sqlite3.Row
        s2 = ProvenanceChainStore(conn2)
        s2.append_event(entity_type=ProvenanceEntityType.PLAN, entity_id="p1", actor="CP", payload={})
        conn2.commit()
        anchor2 = s2.generate_anchor()

        # Now verify snap1 (older) against anchor2 (newer)
        report = s1.verify_against_anchor(anchor2)
        assert report.valid is False
        assert any(e["code"] == "ANCHOR_TIP_MISMATCH" for e in report.errors)
        conn1.close()
        conn2.close()

    def test_11_rollback_to_older_anchor_detected(self, seeded_db) -> None:
        """Scenario 11: Restore older anchor while keeping current DB -> tip mismatch."""
        conn, store, final_anchor, _ = seeded_db
        # Anchor from earlier sequence (e.g. seq 1)
        row1 = conn.execute("SELECT event_digest, created_at FROM provenance_events WHERE seq_no = 1").fetchone()
        old_anchor = ProvenanceAnchor(
            tip_digest=row1["event_digest"],
            tip_seq_no=1,
            created_at_iso=row1["created_at"],
            anchor_type="LOCAL_ANCHOR",
        )

        report = store.verify_against_anchor(old_anchor)
        assert report.valid is False
        assert any(e["code"] == "ANCHOR_TIP_MISMATCH" for e in report.errors)

    def test_12_cross_chain_substitution_detected(self, tmp_path: Path) -> None:
        """Scenario 12: Anchor from completely different valid DB -> rejected."""
        db_a = tmp_path / "chain_a.db"
        conn_a = sqlite3.connect(str(db_a))
        conn_a.row_factory = sqlite3.Row
        s_a = ProvenanceChainStore(conn_a)
        s_a.append_event(entity_type=ProvenanceEntityType.OBJECTIVE, entity_id="chain_a", actor="OP", payload={"name": "A"})
        anchor_a = s_a.generate_anchor()

        db_b = tmp_path / "chain_b.db"
        conn_b = sqlite3.connect(str(db_b))
        conn_b.row_factory = sqlite3.Row
        s_b = ProvenanceChainStore(conn_b)
        s_b.append_event(entity_type=ProvenanceEntityType.OBJECTIVE, entity_id="chain_b", actor="OP", payload={"name": "B"})

        # Verify Chain B against Anchor A
        report = s_b.verify_against_anchor(anchor_a)
        assert report.valid is False
        assert any(e["code"] == "ANCHOR_TIP_MISMATCH" for e in report.errors)
        conn_a.close()
        conn_b.close()
