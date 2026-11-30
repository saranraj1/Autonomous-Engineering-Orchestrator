"""AEO Stage 0.6.26.3 - Provenance Attack Matrix Runner.

Executes all 12 controlled adversarial scenarios (P01 through P12) on disposable SQLite databases:
- P01: Modify an event payload (Detect tampering)
- P02: Delete an intermediate event (Detect sequence/hash inconsistency)
- P03: Delete the final event (Detect anchor-tip mismatch)
- P04: Reorder events (Detect chain inconsistency)
- P05: Recompute only part of the chain (Detect inconsistency)
- P06: Replace the anchor independently (Reject mismatched anchor)
- P07: Roll back the database only (Detect stale database)
- P08: Substitute an anchor from another chain (Detect chain mismatch)
- P09: Rewrite entire chain while retaining original anchor (Detect mismatch)
- P10: Rewrite entire chain and create matching replacement anchor (Document verification succeeds)
- P11: Roll back both database and anchor together (Document verification succeeds)
- P12: Substitute matching database-and-anchor pair from another chain (Document acceptance without context check)

Saves full results to scratch/stage_0_6_26_3_provenance_attack_results.json.
"""

import sys
import json
import sqlite3
import shutil
import hashlib
from pathlib import Path
from typing import Dict, Any, List, Tuple

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.verification.provenance import (
    ProvenanceChainStore,
    ProvenanceAnchor,
    ProvenanceEntityType,
    compute_provenance_event_digest,
    canonical_json_str,
)

def compute_file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()

def create_seeded_chain(db_path: Path, task_id: str = "task_001") -> Tuple[sqlite3.Connection, ProvenanceChainStore, ProvenanceAnchor]:
    if db_path.exists():
        db_path.unlink()
    conn = sqlite3.connect(str(db_path))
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
        entity_id=f"obj_{task_id}",
        actor="OPERATOR",
        payload={"objective": f"Test provenance chain for {task_id}", "priority": "HIGH"},
    )
    # 3. PLAN
    ev2 = store.append_event(
        entity_type=ProvenanceEntityType.PLAN,
        entity_id=f"plan_{task_id}",
        actor="CONTROL_PLANE",
        predecessor_event_id=ev1.event_id,
        payload={"plan_kind": "SCOPE_A_VERIFICATION", "steps": 5},
    )
    # 4. TASK
    ev3 = store.append_event(
        entity_type=ProvenanceEntityType.TASK,
        entity_id=task_id,
        actor="CONTROL_PLANE",
        predecessor_event_id=ev2.event_id,
        task_id=task_id,
        payload={"command": "build", "timeout": 300},
    )
    # 5. ATTEMPT
    ev4 = store.append_event(
        entity_type=ProvenanceEntityType.ATTEMPT,
        entity_id=f"{task_id}:att:1",
        actor="CONTROL_PLANE",
        task_id=task_id,
        attempt_number=1,
        predecessor_event_id=ev3.event_id,
        payload={"attempt_number": 1},
    )
    # 6. DISPATCH
    ev5 = store.append_event(
        entity_type=ProvenanceEntityType.DISPATCH,
        entity_id=f"disp_{task_id}",
        actor="CONTROL_PLANE",
        predecessor_event_id=ev4.event_id,
        task_id=task_id,
        attempt_number=1,
        dispatch_id=f"disp_{task_id}",
        session_id="sess_001",
        payload={"worker_id": "worker-01", "dispatch_digest": "sha_dispatch_test"},
    )
    # 7. RESULT
    ev6 = store.append_event(
        entity_type=ProvenanceEntityType.RESULT,
        entity_id=f"res_{task_id}",
        actor="CONTROL_PLANE",
        predecessor_event_id=ev5.event_id,
        task_id=task_id,
        attempt_number=1,
        dispatch_id=f"disp_{task_id}",
        session_id="sess_001",
        payload={"status": "COMPLETED", "exit_code": 0, "dispatch_digest": "sha_dispatch_test"},
    )
    conn.commit()
    anchor = store.generate_anchor()
    return conn, store, anchor


def run_attack_matrix() -> Dict[str, Any]:
    temp_dir = ROOT / "scratch" / "_prov_matrix_temp"
    if temp_dir.exists():
        shutil.rmtree(temp_dir)
    temp_dir.mkdir(parents=True, exist_ok=True)

    results = []

    # =========================================================================
    # P01: Modify an event payload
    # =========================================================================
    p01_db = temp_dir / "p01.db"
    conn, store, anchor = create_seeded_chain(p01_db)
    orig_hash = compute_file_sha256(p01_db)
    conn.execute("UPDATE provenance_events SET payload_json = ? WHERE seq_no = 2", ('{"plan_kind":"FORGED"}',))
    conn.commit()
    mod_hash = compute_file_sha256(p01_db)
    rep = store.verify_against_anchor(anchor)
    conn.close()
    
    passed_p01 = (rep.valid is False) and any(e["code"] == "EVENT_DIGEST_MISMATCH" for e in rep.errors)
    results.append({
        "id": "P01",
        "name": "Modify an event payload",
        "attack_setup": "Update payload_json in SQLite row seq_no=2 without updating event_digest.",
        "original_state_hash": orig_hash,
        "modified_state_hash": mod_hash,
        "anchor_state": {"tip_digest": anchor.tip_digest, "tip_seq_no": anchor.tip_seq_no},
        "verification_invocation": "store.verify_against_anchor(anchor)",
        "actual_result": {"valid": rep.valid, "errors": rep.errors},
        "expected_result": "Detect tampering (valid=False, error=EVENT_DIGEST_MISMATCH)",
        "passed": passed_p01,
        "security_interpretation": "Payload tampering is immediately detected because stored event_digest does not match SHA-256 of canonical event fields."
    })

    # =========================================================================
    # P02: Delete an intermediate event
    # =========================================================================
    p02_db = temp_dir / "p02.db"
    conn, store, anchor = create_seeded_chain(p02_db)
    orig_hash = compute_file_sha256(p02_db)
    conn.execute("DELETE FROM provenance_events WHERE seq_no = 3")
    conn.commit()
    mod_hash = compute_file_sha256(p02_db)
    rep = store.verify_against_anchor(anchor)
    conn.close()

    passed_p02 = (rep.valid is False) and any(e["code"] in {"SEQUENCE_GAP_OR_REORDER", "BROKEN_PREV_DIGEST"} for e in rep.errors)
    results.append({
        "id": "P02",
        "name": "Delete an intermediate event",
        "attack_setup": "Delete row seq_no=3 from provenance_events table.",
        "original_state_hash": orig_hash,
        "modified_state_hash": mod_hash,
        "anchor_state": {"tip_digest": anchor.tip_digest, "tip_seq_no": anchor.tip_seq_no},
        "verification_invocation": "store.verify_against_anchor(anchor)",
        "actual_result": {"valid": rep.valid, "errors": rep.errors},
        "expected_result": "Detect sequence/hash inconsistency (valid=False, error=SEQUENCE_GAP_OR_REORDER or BROKEN_PREV_DIGEST)",
        "passed": passed_p02,
        "security_interpretation": "Intermediate deletion creates an unbridgeable gap in seq_no sequence and breaks SHA-256 hash chaining."
    })

    # =========================================================================
    # P03: Delete the final event
    # =========================================================================
    p03_db = temp_dir / "p03.db"
    conn, store, anchor = create_seeded_chain(p03_db)
    orig_hash = compute_file_sha256(p03_db)
    conn.execute("DELETE FROM provenance_events WHERE seq_no = 7")
    conn.commit()
    mod_hash = compute_file_sha256(p03_db)
    rep = store.verify_against_anchor(anchor)
    conn.close()

    passed_p03 = (rep.valid is False) and any(e["code"] == "ANCHOR_TIP_MISMATCH" for e in rep.errors)
    results.append({
        "id": "P03",
        "name": "Delete the final event",
        "attack_setup": "Delete final row seq_no=7 from provenance_events table.",
        "original_state_hash": orig_hash,
        "modified_state_hash": mod_hash,
        "anchor_state": {"tip_digest": anchor.tip_digest, "tip_seq_no": anchor.tip_seq_no},
        "verification_invocation": "store.verify_against_anchor(anchor)",
        "actual_result": {"valid": rep.valid, "errors": rep.errors},
        "expected_result": "Detect anchor-tip mismatch (valid=False, error=ANCHOR_TIP_MISMATCH)",
        "passed": passed_p03,
        "security_interpretation": "Truncating the end of the chain is caught because the database tip seq_no/digest does not match the anchor."
    })

    # =========================================================================
    # P04: Reorder events
    # =========================================================================
    p04_db = temp_dir / "p04.db"
    conn, store, anchor = create_seeded_chain(p04_db)
    orig_hash = compute_file_sha256(p04_db)
    conn.execute("UPDATE provenance_events SET seq_no = 99 WHERE seq_no = 2")
    conn.execute("UPDATE provenance_events SET seq_no = 2 WHERE seq_no = 3")
    conn.execute("UPDATE provenance_events SET seq_no = 3 WHERE seq_no = 99")
    conn.commit()
    mod_hash = compute_file_sha256(p04_db)
    rep = store.verify_against_anchor(anchor)
    conn.close()

    passed_p04 = (rep.valid is False) and any(e["code"] in {"PREV_DIGEST_MISMATCH", "MISSING_PREDECESSOR"} for e in rep.errors)
    results.append({
        "id": "P04",
        "name": "Reorder events",
        "attack_setup": "Swap seq_no between events 2 and 3.",
        "original_state_hash": orig_hash,
        "modified_state_hash": mod_hash,
        "anchor_state": {"tip_digest": anchor.tip_digest, "tip_seq_no": anchor.tip_seq_no},
        "verification_invocation": "store.verify_against_anchor(anchor)",
        "actual_result": {"valid": rep.valid, "errors": rep.errors},
        "expected_result": "Detect chain inconsistency (valid=False, error=PREV_DIGEST_MISMATCH or MISSING_PREDECESSOR)",
        "passed": passed_p04,
        "security_interpretation": "Reordering breaks monotonic prev_digest linkage because hash chains are strictly directional."
    })

    # =========================================================================
    # P05: Recompute only part of the chain
    # =========================================================================
    p05_db = temp_dir / "p05.db"
    conn, store, anchor = create_seeded_chain(p05_db)
    orig_hash = compute_file_sha256(p05_db)
    row = conn.execute("SELECT * FROM provenance_events WHERE seq_no = 2").fetchone()
    new_p = {"plan_kind": "FORGED_LOCAL_PLAN"}
    new_d = compute_provenance_event_digest(
        seq_no=2, event_id=row["event_id"], entity_type=row["entity_type"], entity_id=row["entity_id"],
        task_id=row["task_id"], attempt_number=row["attempt_number"], dispatch_id=row["dispatch_id"],
        session_id=row["session_id"], predecessor_event_id=row["predecessor_event_id"], actor=row["actor"],
        payload=new_p, prev_digest=row["prev_digest"], created_at=row["created_at"],
    )
    conn.execute("UPDATE provenance_events SET payload_json = ?, event_digest = ? WHERE seq_no = 2", (canonical_json_str(new_p), new_d))
    conn.commit()
    mod_hash = compute_file_sha256(p05_db)
    rep = store.verify_against_anchor(anchor)
    conn.close()

    passed_p05 = (rep.valid is False) and any(e["code"] in {"BROKEN_PREV_DIGEST", "PREV_DIGEST_MISMATCH"} for e in rep.errors)
    results.append({
        "id": "P05",
        "name": "Recompute only part of the chain",
        "attack_setup": "Modify payload at seq_no=2, recompute event_digest at seq_no=2, but leave downstream seq_no=3 unchanged.",
        "original_state_hash": orig_hash,
        "modified_state_hash": mod_hash,
        "anchor_state": {"tip_digest": anchor.tip_digest, "tip_seq_no": anchor.tip_seq_no},
        "verification_invocation": "store.verify_against_anchor(anchor)",
        "actual_result": {"valid": rep.valid, "errors": rep.errors},
        "expected_result": "Detect inconsistency (valid=False, error=BROKEN_PREV_DIGEST)",
        "passed": passed_p05,
        "security_interpretation": "Recomputing a single event's digest breaks the prev_digest pointer of the subsequent event in the chain."
    })

    # =========================================================================
    # P06: Replace the anchor independently
    # =========================================================================
    p06_db = temp_dir / "p06.db"
    conn, store, orig_anchor = create_seeded_chain(p06_db)
    db_hash = compute_file_sha256(p06_db)
    tampered_anchor = ProvenanceAnchor(
        tip_digest="0" * 64,
        tip_seq_no=7,
        created_at_iso=orig_anchor.created_at_iso,
        anchor_type="LOCAL_ANCHOR"
    )
    rep = store.verify_against_anchor(tampered_anchor)
    conn.close()

    passed_p06 = (rep.valid is False) and any(e["code"] == "ANCHOR_TIP_MISMATCH" for e in rep.errors)
    results.append({
        "id": "P06",
        "name": "Replace the anchor independently",
        "attack_setup": "Provide forged ProvenanceAnchor with modified tip_digest against authentic database.",
        "original_state_hash": db_hash,
        "modified_state_hash": db_hash,
        "anchor_state": {"tip_digest": tampered_anchor.tip_digest, "tip_seq_no": tampered_anchor.tip_seq_no},
        "verification_invocation": "store.verify_against_anchor(tampered_anchor)",
        "actual_result": {"valid": rep.valid, "errors": rep.errors},
        "expected_result": "Reject mismatched anchor (valid=False, error=ANCHOR_TIP_MISMATCH)",
        "passed": passed_p06,
        "security_interpretation": "An independently modified anchor cannot verify against the valid database because the DB tip digest differs."
    })

    # =========================================================================
    # P07: Roll back the database only
    # =========================================================================
    p07_snap_db = temp_dir / "p07_snap.db"
    conn_s, store_s, _ = create_seeded_chain(p07_snap_db)
    # Rollback snapshot is created by truncating to seq_no 1-3
    conn_s.execute("DELETE FROM provenance_events WHERE seq_no > 3")
    conn_s.commit()
    conn_s.close()

    # Generate anchor from full 7-event chain
    p07_full_db = temp_dir / "p07_full.db"
    conn_f, store_f, full_anchor = create_seeded_chain(p07_full_db)
    conn_f.close()

    # Verify snap_db (older) against full_anchor (newer)
    conn_test = sqlite3.connect(str(p07_snap_db))
    conn_test.row_factory = sqlite3.Row
    store_test = ProvenanceChainStore(conn_test)
    rep = store_test.verify_against_anchor(full_anchor)
    conn_test.close()

    passed_p07 = (rep.valid is False) and any(e["code"] == "ANCHOR_TIP_MISMATCH" for e in rep.errors)
    results.append({
        "id": "P07",
        "name": "Roll back the database only",
        "attack_setup": "Restore older database snapshot (seq_no=3) while retaining current anchor (seq_no=7).",
        "original_state_hash": compute_file_sha256(p07_full_db),
        "modified_state_hash": compute_file_sha256(p07_snap_db),
        "anchor_state": {"tip_digest": full_anchor.tip_digest, "tip_seq_no": full_anchor.tip_seq_no},
        "verification_invocation": "store_test.verify_against_anchor(full_anchor)",
        "actual_result": {"valid": rep.valid, "errors": rep.errors},
        "expected_result": "Detect stale database (valid=False, error=ANCHOR_TIP_MISMATCH)",
        "passed": passed_p07,
        "security_interpretation": "Database rollback is detected because the restored older DB tip does not match the latest trusted anchor tip."
    })

    # =========================================================================
    # P08: Substitute an anchor from another chain
    # =========================================================================
    p08_a = temp_dir / "p08_a.db"
    p08_b = temp_dir / "p08_b.db"
    conn_a, store_a, anchor_a = create_seeded_chain(p08_a, task_id="task_A")
    conn_b, store_b, anchor_b = create_seeded_chain(p08_b, task_id="task_B")
    
    rep = store_a.verify_against_anchor(anchor_b)
    conn_a.close()
    conn_b.close()

    passed_p08 = (rep.valid is False) and any(e["code"] == "ANCHOR_TIP_MISMATCH" for e in rep.errors)
    results.append({
        "id": "P08",
        "name": "Substitute an anchor from another chain",
        "attack_setup": "Verify Chain A against valid Anchor B generated from unrelated Chain B.",
        "original_state_hash": compute_file_sha256(p08_a),
        "modified_state_hash": compute_file_sha256(p08_a),
        "anchor_state": {"tip_digest": anchor_b.tip_digest, "tip_seq_no": anchor_b.tip_seq_no},
        "verification_invocation": "store_a.verify_against_anchor(anchor_b)",
        "actual_result": {"valid": rep.valid, "errors": rep.errors},
        "expected_result": "Detect chain mismatch (valid=False, error=ANCHOR_TIP_MISMATCH)",
        "passed": passed_p08,
        "security_interpretation": "Cross-chain anchor substitution fails because distinct chains have completely distinct SHA-256 tip hashes."
    })

    # =========================================================================
    # P09: Rewrite entire chain while retaining original anchor
    # =========================================================================
    p09_db = temp_dir / "p09.db"
    conn, store, orig_anchor = create_seeded_chain(p09_db)
    orig_hash = compute_file_sha256(p09_db)
    
    rows = conn.execute("SELECT * FROM provenance_events ORDER BY seq_no ASC").fetchall()
    cur_prev = rows[0]["event_digest"]
    for r in rows[1:]:
        p = {"rewritten_payload": r["seq_no"]}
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
    mod_hash = compute_file_sha256(p09_db)
    
    rep = store.verify_against_anchor(orig_anchor)
    conn.close()

    passed_p09 = (rep.valid is False) and any(e["code"] == "ANCHOR_TIP_MISMATCH" for e in rep.errors)
    results.append({
        "id": "P09",
        "name": "Rewrite entire chain while retaining original anchor",
        "attack_setup": "Attacker rewrites events 2-7 with full internal hash consistency, but original anchor is retained.",
        "original_state_hash": orig_hash,
        "modified_state_hash": mod_hash,
        "anchor_state": {"tip_digest": orig_anchor.tip_digest, "tip_seq_no": orig_anchor.tip_seq_no},
        "verification_invocation": "store.verify_against_anchor(orig_anchor)",
        "actual_result": {"valid": rep.valid, "errors": rep.errors},
        "expected_result": "Detect mismatch (valid=False, error=ANCHOR_TIP_MISMATCH)",
        "passed": passed_p09,
        "security_interpretation": "Even when the attacker recomputes all downstream hashes, the resulting tip hash diverges from the original anchor."
    })

    # =========================================================================
    # P10: Rewrite entire chain and create matching replacement anchor
    # =========================================================================
    p10_db = temp_dir / "p10.db"
    conn, store, orig_anchor = create_seeded_chain(p10_db)
    orig_hash = compute_file_sha256(p10_db)
    
    rows = conn.execute("SELECT * FROM provenance_events ORDER BY seq_no ASC").fetchall()
    cur_prev = rows[0]["event_digest"]
    for r in rows[1:]:
        p = {"tampered_and_reanchored": True}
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
    mod_hash = compute_file_sha256(p10_db)
    
    replacement_anchor = store.generate_anchor()
    rep_replacement = store.verify_against_anchor(replacement_anchor)
    rep_original = store.verify_against_anchor(orig_anchor)
    conn.close()

    # The expected behavior: replacement anchor succeeds locally (valid=True), original anchor fails (valid=False)
    passed_p10 = (rep_replacement.valid is True) and (rep_original.valid is False) and (replacement_anchor.tip_digest != orig_anchor.tip_digest)
    results.append({
        "id": "P10",
        "name": "Rewrite entire chain and create matching replacement anchor",
        "attack_setup": "Attacker rewrites events 2-7 with full internal consistency AND generates replacement anchor matching the forged tip.",
        "original_state_hash": orig_hash,
        "modified_state_hash": mod_hash,
        "anchor_state": {
            "original_tip_digest": orig_anchor.tip_digest,
            "replacement_tip_digest": replacement_anchor.tip_digest,
        },
        "verification_invocation": "store.verify_against_anchor(replacement_anchor)",
        "actual_result": {
            "replacement_anchor_valid": rep_replacement.valid,
            "original_anchor_valid": rep_original.valid,
            "tip_digest_diverged": (replacement_anchor.tip_digest != orig_anchor.tip_digest),
        },
        "expected_result": "Verification against replacement anchor succeeds (valid=True); verification against original fails; trust limitation documented.",
        "passed": passed_p10,
        "security_interpretation": (
            "LIMITATION OF LOCAL TRUST BOUNDARY: Because ProvenanceAnchor is a local file/object without PKI or TPM signing, "
            "an attacker with local write access who replaces BOTH the SQLite database and the companion anchor file cannot be detected "
            "by local verification alone. True non-repudiation requires external notarization (git commit or remote anchor storage)."
        )
    })

    # =========================================================================
    # P11: Roll back both database and anchor together
    # =========================================================================
    p11_snap_db = temp_dir / "p11_snap.db"
    conn_11, store_11, snap_anchor = create_seeded_chain(p11_snap_db)
    # Truncate to state T1 (seq_no 1-3)
    conn_11.execute("DELETE FROM provenance_events WHERE seq_no > 3")
    conn_11.commit()
    snap_anchor_t1 = store_11.generate_anchor()
    conn_11.close()

    # Verify snapshot DB against snapshot anchor T1
    conn_11_test = sqlite3.connect(str(p11_snap_db))
    conn_11_test.row_factory = sqlite3.Row
    store_11_test = ProvenanceChainStore(conn_11_test)
    rep_t1 = store_11_test.verify_against_anchor(snap_anchor_t1)
    conn_11_test.close()

    passed_p11 = (rep_t1.valid is True) and (rep_t1.event_count == 3)
    results.append({
        "id": "P11",
        "name": "Roll back both database and anchor together",
        "attack_setup": "Attacker restores both SQLite database and anchor file simultaneously from an older snapshot (state T1).",
        "original_state_hash": compute_file_sha256(p11_snap_db),
        "modified_state_hash": compute_file_sha256(p11_snap_db),
        "anchor_state": {"tip_digest": snap_anchor_t1.tip_digest, "tip_seq_no": snap_anchor_t1.tip_seq_no},
        "verification_invocation": "store.verify_against_anchor(snap_anchor_t1)",
        "actual_result": {"valid": rep_t1.valid, "event_count": rep_t1.event_count},
        "expected_result": "Verification succeeds locally (valid=True, count=3); rollback is undetectable without external monotonic reference.",
        "passed": passed_p11,
        "security_interpretation": (
            "LIMITATION OF LOCAL TRUST BOUNDARY: Simultaneous rollback of database and local anchor to a self-consistent previous snapshot "
            "is indistinguishable from a legitimate historical state. Detecting simultaneous rollback requires an external monotonic epoch or remote witness."
        )
    })

    # =========================================================================
    # P12: Substitute matching database-and-anchor pair from another chain
    # =========================================================================
    p12_a_db = temp_dir / "p12_a.db"
    p12_b_db = temp_dir / "p12_b.db"
    conn_12a, store_12a, anchor_12a = create_seeded_chain(p12_a_db, task_id="task_A")
    conn_12b, store_12b, anchor_12b = create_seeded_chain(p12_b_db, task_id="task_B")
    conn_12a.close()
    conn_12b.close()

    # Attacker substitutes chain B + anchor B in place of chain A
    conn_sub = sqlite3.connect(str(p12_b_db))
    conn_sub.row_factory = sqlite3.Row
    store_sub = ProvenanceChainStore(conn_sub)
    rep_sub = store_sub.verify_against_anchor(anchor_12b)
    
    # Generic verify succeeds because the substituted pair is self-consistent
    pair_self_consistent = rep_sub.valid is True
    # But context check (e.g. expected task_A) reveals substitution
    events_in_sub = conn_sub.execute("SELECT task_id FROM provenance_events WHERE entity_type = 'TASK'").fetchone()
    detected_context_mismatch = (events_in_sub["task_id"] != "task_A")
    conn_sub.close()

    passed_p12 = pair_self_consistent and detected_context_mismatch
    results.append({
        "id": "P12",
        "name": "Substitute matching database-and-anchor pair from another chain",
        "attack_setup": "Attacker replaces both DB A and Anchor A with valid DB B and Anchor B from unrelated task B.",
        "original_state_hash": compute_file_sha256(p12_a_db),
        "modified_state_hash": compute_file_sha256(p12_b_db),
        "anchor_state": {"tip_digest": anchor_12b.tip_digest, "tip_seq_no": anchor_12b.tip_seq_no},
        "verification_invocation": "store_sub.verify_against_anchor(anchor_12b) + context validation",
        "actual_result": {
            "pair_self_consistent": pair_self_consistent,
            "detected_context_mismatch": detected_context_mismatch,
            "actual_task_id": events_in_sub["task_id"],
        },
        "expected_result": "Pair is internally valid (valid=True); context validation flags wrong task_id; documented explicitly.",
        "passed": passed_p12,
        "security_interpretation": (
            "LIMITATION OF UNCONTEXTUALIZED VERIFICATION: A substituted database-and-anchor pair from another execution will pass generic "
            "chain verification. Provenance verifiers must bind the chain root / session / task ID to the expected operational context."
        )
    })

    # Cleanup temp dir
    try:
        shutil.rmtree(temp_dir)
    except Exception:
        pass

    out = {
        "timestamp_utc": sys.version,
        "scenarios_tested_count": len(results),
        "scenarios": results,
        "summary": {
            "total": len(results),
            "passed": sum(1 for r in results if r["passed"]),
            "failed": sum(1 for r in results if not r["passed"]),
        },
        "security_classification": {
            "classification": "LOCAL_HASH_CHAIN / LOCAL_ANCHOR",
            "formal_statement": (
                "The local provenance mechanism provides tamper-evident verification against modifications that do not "
                "also replace the trusted local anchor. It does not provide independent non-repudiation against an "
                "attacker with equivalent write access to both the database and anchor."
            ),
            "guarantees_provided": [
                "Payload modification detection (P01)",
                "Intermediate event deletion detection (P02)",
                "Final event deletion detection (P03)",
                "Event reordering detection (P04)",
                "Partial hash recomputation detection (P05)",
                "Independent anchor modification rejection (P06)",
                "Database-only rollback detection (P07)",
                "Cross-chain anchor substitution rejection (P08)",
                "Downstream chain rewrite detection when original anchor is retained (P09)",
            ],
            "inherent_local_limitations": [
                "Full chain rewrite + matching replacement anchor succeeds locally (P10)",
                "Simultaneous database and anchor rollback to prior snapshot succeeds locally (P11)",
                "Whole database-and-anchor pair substitution from another task succeeds generic verification without context check (P12)",
            ],
            "deferred_to_scope_b": [
                "Hardware-backed TPM 2.0 quote attestation",
                "Remote append-only transparency log / notarization",
                "Cryptographic PKI digital signature from detached signing authority",
            ]
        }
    }

    out_file = ROOT / "scratch" / "stage_0_6_26_3_provenance_attack_results.json"
    out_file.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"[+] Provenance attack matrix complete: {out['summary']['passed']}/{out['summary']['total']} scenarios verified.")
    print(f"[+] Results saved to {out_file}")
    return out

if __name__ == "__main__":
    run_attack_matrix()
