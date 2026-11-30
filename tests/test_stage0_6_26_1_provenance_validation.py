"""Adversarial Provenance Validation & Attack Matrix Tests (Stage 0.6.26.1 — Workstream C).

Validates all 20 adversarial attack scenarios against the SHA-256 hash-linked provenance chain:
1. payload_tamper: Modifying payload_json breaks event_digest and downstream prev_digest.
2. digest_tamper: Modifying event_digest breaks chain continuity and self-integrity.
3. middle_delete: Deleting an intermediate event creates sequence gap and breaks prev_digest.
4. final_delete: Deleting the tip event causes anchor mismatch against expected tip digest.
5. reorder: Swapping events breaks monotonic seq_no and hash chain linkage.
6. duplicate: Appending duplicate dispatch/attempt events fails verification.
7. insert: Inserting an unlinked rogue event into the chain breaks sequence and prev_digest.
8. predecessor_tamper: Pointing to non-existent or subsequent predecessor event fails closed.
9. genesis_tamper: Modifying genesis prev_digest fails closed on chain verification.
10. anchor_mismatch: Verifying against a stale or forged external tip anchor fails closed.
11. wrong_worker_session: Worker claiming a session not matching the dispatch is detected.
12. forged_parent_session: Worker claiming parent session belonging to another worker is rejected.
13. cross_worker_artifact: Staging artifacts from a non-authorized worker session fails closed.
14. cross_dispatch_result: Submitting result for another dispatch or mismatched digest fails closed.
15. wrong_artifact_digest: Result payload artifact manifest digest mismatching staged artifact is caught.
16. verification_downgrade: Regressing verification stage order is detected and rejected.
17. unauthorized_human_acceptance: Worker process or unapproved actor claiming ENGINEERING_ACCEPTED fails closed.
18. acceptance_without_verification: Recording human acceptance prior to verification fails closed.
19. incomplete_chain: Required lifecycle task chain missing required stages fails verification.
20. chain_restart_and_verification: Chain persists cleanly across DB restart and retains integrity.

Also verifies:
- Reconnection lineage invariants (same-worker reconnect preserves lineage, cross-worker fails).
- Full 5-point Provenance Trust Model honest boundary disclosures.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional
import uuid

import pytest

from src.orchestration.control_plane import AEOControlPlane
from src.tasks.lifecycle import TaskLifecycleStore
from src.verification.provenance import (
    GENESIS_PREV_DIGEST,
    PROVENANCE_TRUST_MODEL,
    VERIFICATION_STAGE_ORDER,
    ProvenanceChainStore,
    ProvenanceEntityType,
    ProvenanceError,
    ProvenanceVerificationReport,
    compute_provenance_event_digest,
)
from src.verification.result_collector import VerificationStage


@dataclasses.dataclass
class ProvenanceAttackScenarioResult:
    scenario_id: int
    name: str
    attack_description: str
    fail_closed_mechanism: str
    error_code: str
    verified: bool


class TestStage06261ProvenanceValidation:
    """Rigorous 20-scenario adversarial attack test suite for AEO provenance integrity."""

    results: List[ProvenanceAttackScenarioResult] = []

    def _setup_baseline_chain(self, tmp_path: Path) -> Tuple[AEOControlPlane, Path, str, str, str, str]:
        """Sets up a realistic authenticated 9-event chain up to VERIFICATION."""
        db = tmp_path / "prov_test.db"
        st = tmp_path / "st"
        cp = AEOControlPlane(
            db_path=str(db),
            staging_root=str(st),
            session_capability="c" * 64,
            require_session_auth=True,
        )
        cp.startup()
        store = cp.store.provenance

        # 1. WORKER_SESSION
        sess_ev = store.append_event(
            entity_type=ProvenanceEntityType.WORKER_SESSION,
            entity_id="sess_101",
            actor="CONTROL_PLANE",
            session_id="sess_101",
            payload={"worker_id": "worker-1", "parent_session_id": None},
        )
        # 2. OBJECTIVE
        obj_ev = store.append_event(
            entity_type=ProvenanceEntityType.OBJECTIVE,
            entity_id="obj_201",
            actor="HUMAN:operator",
            payload={"goal": "Verify payment gateway retry logic"},
        )
        # 3. PLAN
        plan_ev = store.append_event(
            entity_type=ProvenanceEntityType.PLAN,
            entity_id="plan_301",
            actor="ORCHESTRATOR",
            predecessor_event_id=obj_ev.event_id,
            payload={"steps": ["write test", "execute test", "verify artifacts"]},
        )
        # 4. TASK
        task_ev = store.append_event(
            entity_type=ProvenanceEntityType.TASK,
            entity_id="task_401",
            actor="ORCHESTRATOR",
            task_id="task_401",
            predecessor_event_id=plan_ev.event_id,
            payload={"task_type": "TEST_EXECUTION"},
        )
        # 5. ATTEMPT
        att_ev = store.append_event(
            entity_type=ProvenanceEntityType.ATTEMPT,
            entity_id="task_401:att:1",
            actor="ORCHESTRATOR",
            task_id="task_401",
            attempt_number=1,
            predecessor_event_id=task_ev.event_id,
            payload={"attempt_number": 1},
        )
        # 6. DISPATCH
        disp_ev = store.append_event(
            entity_type=ProvenanceEntityType.DISPATCH,
            entity_id="disp_501",
            actor="CONTROL_PLANE",
            task_id="task_401",
            attempt_number=1,
            dispatch_id="disp_501",
            session_id="sess_101",
            predecessor_event_id=att_ev.event_id,
            payload={"dispatch_digest": "disp_dig_501", "worker_id": "worker-1"},
        )
        # 7. ARTIFACT
        art_ev = store.append_event(
            entity_type=ProvenanceEntityType.ARTIFACT,
            entity_id="disp_501:patch.py",
            actor="WORKER:worker-1",
            task_id="task_401",
            attempt_number=1,
            dispatch_id="disp_501",
            session_id="sess_101",
            predecessor_event_id=disp_ev.event_id,
            payload={
                "relative_path": "src/patch.py",
                "sha256": "a" * 64,
                "expected_sha256": "a" * 64,
            },
        )
        # 8. RESULT
        res_ev = store.append_event(
            entity_type=ProvenanceEntityType.RESULT,
            entity_id="res_501",
            actor="WORKER:worker-1",
            task_id="task_401",
            attempt_number=1,
            dispatch_id="disp_501",
            session_id="sess_101",
            predecessor_event_id=disp_ev.event_id,
            payload={
                "dispatch_digest": "disp_dig_501",
                "worker_id": "worker-1",
                "artifact_hashes": {"src/patch.py": "a" * 64},
            },
        )
        # 9. VERIFICATION (EXECUTION_VERIFIED)
        verif_ev = store.append_event(
            entity_type=ProvenanceEntityType.VERIFICATION,
            entity_id="disp_501:verification",
            actor="CONTROL_PLANE",
            task_id="task_401",
            attempt_number=1,
            dispatch_id="disp_501",
            session_id="sess_101",
            predecessor_event_id=res_ev.event_id,
            payload={"stage": VerificationStage.EXECUTION_VERIFIED.value, "is_valid": True},
        )

        return cp, db, "task_401", "disp_501", "sess_101", verif_ev.event_digest

    # -------------------------------------------------------------------------
    # 1. PAYLOAD TAMPER
    # -------------------------------------------------------------------------
    def test_01_payload_tamper_detected(self, tmp_path: Path) -> None:
        """Modifying payload_json directly in SQLite breaks canonical event_digest."""
        cp, db, task_id, disp_id, _, _ = self._setup_baseline_chain(tmp_path)
        cp.close()

        conn = sqlite3.connect(db)
        conn.execute("UPDATE provenance_events SET payload_json = '{\"tampered\":true}' WHERE entity_id = 'task_401'")
        conn.commit()
        conn.close()

        cp2 = AEOControlPlane(db_path=str(db), staging_root=str(tmp_path / "st"))
        rep = cp2.verify_provenance()
        assert rep.valid is False
        assert any(e["code"] == "EVENT_DIGEST_MISMATCH" for e in rep.errors)
        cp2.close()
        self.results.append(
            ProvenanceAttackScenarioResult(
                1, "payload_tamper", "Direct SQL edit of payload_json", "Hash verification", "EVENT_DIGEST_MISMATCH", True
            )
        )

    # -------------------------------------------------------------------------
    # 2. DIGEST TAMPER
    # -------------------------------------------------------------------------
    def test_02_digest_tamper_detected(self, tmp_path: Path) -> None:
        """Modifying event_digest in SQLite breaks both self-hash and downstream prev_digest."""
        cp, db, _, _, _, _ = self._setup_baseline_chain(tmp_path)
        cp.close()

        conn = sqlite3.connect(db)
        conn.execute("UPDATE provenance_events SET event_digest = 'f'*64 WHERE seq_no = 4")
        conn.commit()
        conn.close()

        cp2 = AEOControlPlane(db_path=str(db), staging_root=str(tmp_path / "st"))
        rep = cp2.verify_provenance()
        assert rep.valid is False
        codes = {e["code"] for e in rep.errors}
        assert "EVENT_DIGEST_MISMATCH" in codes
        assert "BROKEN_PREV_DIGEST" in codes
        cp2.close()
        self.results.append(
            ProvenanceAttackScenarioResult(
                2, "digest_tamper", "Direct SQL edit of event_digest", "Self and prev_digest check", "BROKEN_PREV_DIGEST", True
            )
        )

    # -------------------------------------------------------------------------
    # 3. MIDDLE DELETE
    # -------------------------------------------------------------------------
    def test_03_middle_delete_detected(self, tmp_path: Path) -> None:
        """Deleting an intermediate event creates a sequence gap and breaks prev_digest."""
        cp, db, _, _, _, _ = self._setup_baseline_chain(tmp_path)
        cp.close()

        conn = sqlite3.connect(db)
        conn.execute("DELETE FROM provenance_events WHERE seq_no = 5")
        conn.commit()
        conn.close()

        cp2 = AEOControlPlane(db_path=str(db), staging_root=str(tmp_path / "st"))
        rep = cp2.verify_provenance()
        assert rep.valid is False
        codes = {e["code"] for e in rep.errors}
        assert "SEQUENCE_GAP_OR_REORDER" in codes
        assert "BROKEN_PREV_DIGEST" in codes
        cp2.close()
        self.results.append(
            ProvenanceAttackScenarioResult(
                3, "middle_delete", "Deletion of intermediate seq_no 5", "Monotonic seq and prev_digest", "SEQUENCE_GAP_OR_REORDER", True
            )
        )

    # -------------------------------------------------------------------------
    # 4. FINAL DELETE
    # -------------------------------------------------------------------------
    def test_04_final_delete_detected_with_anchor(self, tmp_path: Path) -> None:
        """Deleting the tip event is detected when verifying against an expected tip anchor."""
        cp, db, _, _, _, tip_digest = self._setup_baseline_chain(tmp_path)
        cp.close()

        conn = sqlite3.connect(db)
        conn.execute("DELETE FROM provenance_events WHERE seq_no = 9")
        conn.commit()
        conn.close()

        cp2 = AEOControlPlane(db_path=str(db), staging_root=str(tmp_path / "st"))
        rep = cp2.verify_provenance(expected_tip_digest=tip_digest)
        assert rep.valid is False
        assert any(e["code"] == "ANCHOR_TIP_MISMATCH" for e in rep.errors)
        cp2.close()
        self.results.append(
            ProvenanceAttackScenarioResult(
                4, "final_delete", "Deletion of chain tip event", "Anchor tip verification", "ANCHOR_TIP_MISMATCH", True
            )
        )

    # -------------------------------------------------------------------------
    # 5. REORDER
    # -------------------------------------------------------------------------
    def test_05_reorder_detected(self, tmp_path: Path) -> None:
        """Swapping seq_no of two events breaks hash continuity."""
        cp, db, _, _, _, _ = self._setup_baseline_chain(tmp_path)
        cp.close()

        conn = sqlite3.connect(db)
        conn.execute("UPDATE provenance_events SET seq_no = 999 WHERE seq_no = 3")
        conn.execute("UPDATE provenance_events SET seq_no = 3 WHERE seq_no = 4")
        conn.execute("UPDATE provenance_events SET seq_no = 4 WHERE seq_no = 999")
        conn.commit()
        conn.close()

        cp2 = AEOControlPlane(db_path=str(db), staging_root=str(tmp_path / "st"))
        rep = cp2.verify_provenance()
        assert rep.valid is False
        assert any(e["code"] in {"BROKEN_PREV_DIGEST", "EVENT_DIGEST_MISMATCH"} for e in rep.errors)
        cp2.close()
        self.results.append(
            ProvenanceAttackScenarioResult(
                5, "reorder", "Swapping adjacent event sequence positions", "Chain linkage check", "BROKEN_PREV_DIGEST", True
            )
        )

    # -------------------------------------------------------------------------
    # 6. DUPLICATE
    # -------------------------------------------------------------------------
    def test_06_duplicate_dispatch_detected(self, tmp_path: Path) -> None:
        """Recording duplicate DISPATCH event for the same dispatch_id fails verification."""
        cp, db, task_id, disp_id, _, _ = self._setup_baseline_chain(tmp_path)
        store = cp.store.provenance

        # Attempt to record duplicate DISPATCH event
        store.append_event(
            entity_type=ProvenanceEntityType.DISPATCH,
            entity_id="disp_501_dup",
            actor="CONTROL_PLANE",
            task_id=task_id,
            attempt_number=1,
            dispatch_id=disp_id,
            payload={"dispatch_digest": "disp_dig_501", "worker_id": "worker-1"},
        )
        rep = cp.verify_provenance()
        assert rep.valid is False
        assert any(e["code"] == "DUPLICATE_EVENT" for e in rep.errors)
        cp.close()
        self.results.append(
            ProvenanceAttackScenarioResult(
                6, "duplicate", "Duplicate DISPATCH event id", "Semantic uniqueness check", "DUPLICATE_EVENT", True
            )
        )

    # -------------------------------------------------------------------------
    # 7. INSERT
    # -------------------------------------------------------------------------
    def test_07_insert_rogue_event_detected(self, tmp_path: Path) -> None:
        """Inserting a rogue event with shifted seq_no breaks hash linkage."""
        cp, db, _, _, _, _ = self._setup_baseline_chain(tmp_path)
        cp.close()

        conn = sqlite3.connect(db)
        # Shift everything >= 5 up by 1
        conn.execute("UPDATE provenance_events SET seq_no = seq_no + 100 WHERE seq_no >= 5")
        conn.execute("UPDATE provenance_events SET seq_no = seq_no - 99 WHERE seq_no >= 105")
        # Insert rogue event at 5
        conn.execute(
            """
            INSERT INTO provenance_events (
                seq_no, event_id, entity_type, entity_id, actor, payload_json, prev_digest, event_digest, created_at
            ) VALUES (5, 'rogue_ev', 'PLAN', 'p_bad', 'ATTACKER', '{}', '0'*64, 'a'*64, '2026-11-12T00:00:00Z')
            """
        )
        conn.commit()
        conn.close()

        cp2 = AEOControlPlane(db_path=str(db), staging_root=str(tmp_path / "st"))
        rep = cp2.verify_provenance()
        assert rep.valid is False
        assert any(e["code"] in {"BROKEN_PREV_DIGEST", "EVENT_DIGEST_MISMATCH"} for e in rep.errors)
        cp2.close()
        self.results.append(
            ProvenanceAttackScenarioResult(
                7, "insert", "Rogue event inserted into chain sequence", "Hash linkage verification", "BROKEN_PREV_DIGEST", True
            )
        )

    # -------------------------------------------------------------------------
    # 8. PREDECESSOR TAMPER
    # -------------------------------------------------------------------------
    def test_08_predecessor_tamper_detected(self, tmp_path: Path) -> None:
        """Pointing an event to a nonexistent or future predecessor fails closed."""
        cp, db, _, _, _, _ = self._setup_baseline_chain(tmp_path)
        store = cp.store.provenance

        # Trying to append with nonexistent predecessor when require_predecessor=True
        with pytest.raises(ProvenanceError) as exc_info:
            store.append_event(
                entity_type=ProvenanceEntityType.TASK,
                entity_id="task_fail",
                actor="ORCHESTRATOR",
                predecessor_event_id="nonexistent_parent_123",
                require_predecessor=True,
                payload={},
            )
        assert exc_info.value.error_code == "MISSING_PREDECESSOR"
        cp.close()
        self.results.append(
            ProvenanceAttackScenarioResult(
                8, "predecessor_tamper", "Referencing non-existent predecessor event", "Fail-closed predecessor check", "MISSING_PREDECESSOR", True
            )
        )

    # -------------------------------------------------------------------------
    # 9. GENESIS TAMPER
    # -------------------------------------------------------------------------
    def test_09_genesis_tamper_detected(self, tmp_path: Path) -> None:
        """Modifying seq_no 1 prev_digest from GENESIS (all zeros) fails verification."""
        cp, db, _, _, _, _ = self._setup_baseline_chain(tmp_path)
        cp.close()

        conn = sqlite3.connect(db)
        conn.execute("UPDATE provenance_events SET prev_digest = '1'*64 WHERE seq_no = 1")
        conn.commit()
        conn.close()

        cp2 = AEOControlPlane(db_path=str(db), staging_root=str(tmp_path / "st"))
        rep = cp2.verify_provenance()
        assert rep.valid is False
        assert any(e["code"] == "BROKEN_PREV_DIGEST" and e["seq_no"] == 1 for e in rep.errors)
        cp2.close()
        self.results.append(
            ProvenanceAttackScenarioResult(
                9, "genesis_tamper", "Modifying genesis event prev_digest", "Genesis invariant enforcement", "BROKEN_PREV_DIGEST", True
            )
        )

    # -------------------------------------------------------------------------
    # 10. ANCHOR MISMATCH
    # -------------------------------------------------------------------------
    def test_10_anchor_mismatch_detected(self, tmp_path: Path) -> None:
        """Verifying against a forged or mismatched external anchor digest fails verification."""
        cp, db, _, _, _, tip_digest = self._setup_baseline_chain(tmp_path)
        rep = cp.verify_provenance(expected_tip_digest="e" * 64)
        assert rep.valid is False
        assert any(e["code"] == "ANCHOR_TIP_MISMATCH" for e in rep.errors)
        cp.close()
        self.results.append(
            ProvenanceAttackScenarioResult(
                10, "anchor_mismatch", "Verification against mismatched tip anchor", "Tip anchor validation", "ANCHOR_TIP_MISMATCH", True
            )
        )

    # -------------------------------------------------------------------------
    # 11. WRONG WORKER SESSION
    # -------------------------------------------------------------------------
    def test_11_wrong_worker_session_detected(self, tmp_path: Path) -> None:
        """Result event citing a session not bound to the dispatch is detected."""
        cp, db, task_id, disp_id, _, _ = self._setup_baseline_chain(tmp_path)
        store = cp.store.provenance

        # Second worker session
        store.append_event(
            entity_type=ProvenanceEntityType.WORKER_SESSION,
            entity_id="sess_202",
            actor="CONTROL_PLANE",
            session_id="sess_202",
            payload={"worker_id": "worker-2", "parent_session_id": None},
        )
        # Result citing sess_202 instead of sess_101
        store.append_event(
            entity_type=ProvenanceEntityType.RESULT,
            entity_id="res_wrong_sess",
            actor="WORKER:worker-2",
            task_id=task_id,
            attempt_number=1,
            dispatch_id=disp_id,
            session_id="sess_202",
            payload={"dispatch_digest": "disp_dig_501", "worker_id": "worker-2"},
        )
        rep = cp.verify_provenance()
        assert rep.valid is False
        assert any(e["code"] == "WRONG_WORKER_SESSION" for e in rep.errors)
        cp.close()
        self.results.append(
            ProvenanceAttackScenarioResult(
                11, "wrong_worker_session", "Result submitted from unbound worker session", "Session ownership binding", "WRONG_WORKER_SESSION", True
            )
        )

    # -------------------------------------------------------------------------
    # 12. FORGED PARENT SESSION
    # -------------------------------------------------------------------------
    def test_12_forged_parent_session_detected(self, tmp_path: Path) -> None:
        """Worker claiming a parent session belonging to a DIFFERENT worker ID is rejected."""
        cp, db, task_id, disp_id, _, _ = self._setup_baseline_chain(tmp_path)
        store = cp.store.provenance

        # Attacker registers sess_303 for worker-3 claiming parent sess_101 (owned by worker-1)
        store.append_event(
            entity_type=ProvenanceEntityType.WORKER_SESSION,
            entity_id="sess_303",
            actor="CONTROL_PLANE",
            session_id="sess_303",
            payload={"worker_id": "worker-3", "parent_session_id": "sess_101"},
        )
        # Attacker worker-3 submits result citing sess_303
        store.append_event(
            entity_type=ProvenanceEntityType.RESULT,
            entity_id="res_forged_parent",
            actor="WORKER:worker-3",
            task_id=task_id,
            attempt_number=1,
            dispatch_id=disp_id,
            session_id="sess_303",
            payload={"dispatch_digest": "disp_dig_501", "worker_id": "worker-3"},
        )
        rep = cp.verify_provenance()
        assert rep.valid is False
        assert any(e["code"] == "WRONG_WORKER_SESSION" for e in rep.errors)
        cp.close()
        self.results.append(
            ProvenanceAttackScenarioResult(
                12, "forged_parent_session", "Worker claiming parent session of different worker", "Parent lineage ownership check", "WRONG_WORKER_SESSION", True
            )
        )

    # -------------------------------------------------------------------------
    # 13. CROSS-WORKER ARTIFACT
    # -------------------------------------------------------------------------
    def test_13_cross_worker_artifact_rejected(self, tmp_path: Path) -> None:
        """ARTIFACT event citing an unauthorized worker session is detected during chain verification."""
        cp, db, task_id, disp_id, _, _ = self._setup_baseline_chain(tmp_path)
        store = cp.store.provenance

        store.append_event(
            entity_type=ProvenanceEntityType.WORKER_SESSION,
            entity_id="sess_rogue",
            actor="CONTROL_PLANE",
            session_id="sess_rogue",
            payload={"worker_id": "rogue-worker", "parent_session_id": None},
        )
        store.append_event(
            entity_type=ProvenanceEntityType.ARTIFACT,
            entity_id="disp_501:rogue_artifact.py",
            actor="WORKER:rogue-worker",
            task_id=task_id,
            attempt_number=1,
            dispatch_id=disp_id,
            session_id="sess_rogue",
            payload={"relative_path": "src/rogue.py", "sha256": "b" * 64},
        )
        rep = cp.verify_provenance()
        assert rep.valid is False
        assert any(e["code"] == "WRONG_WORKER_SESSION" for e in rep.errors)
        cp.close()
        self.results.append(
            ProvenanceAttackScenarioResult(
                13, "cross_worker_artifact", "Artifact staged from non-dispatched worker session", "Session authorization check", "WRONG_WORKER_SESSION", True
            )
        )

    # -------------------------------------------------------------------------
    # 14. CROSS-DISPATCH RESULT
    # -------------------------------------------------------------------------
    def test_14_cross_dispatch_result_rejected(self, tmp_path: Path) -> None:
        """Result citing a non-existent or foreign dispatch_id fails verification."""
        cp, db, task_id, _, _, _ = self._setup_baseline_chain(tmp_path)
        store = cp.store.provenance

        store.append_event(
            entity_type=ProvenanceEntityType.RESULT,
            entity_id="res_foreign",
            actor="WORKER:worker-1",
            task_id=task_id,
            attempt_number=1,
            dispatch_id="foreign_disp_999",
            payload={"dispatch_digest": "disp_dig_501"},
        )
        rep = cp.verify_provenance()
        assert rep.valid is False
        assert any(e["code"] == "MISSING_PREDECESSOR" for e in rep.errors)
        cp.close()
        self.results.append(
            ProvenanceAttackScenarioResult(
                14, "cross_dispatch_result", "Result citing un-dispatched foreign dispatch_id", "Predecessor validation", "MISSING_PREDECESSOR", True
            )
        )

    # -------------------------------------------------------------------------
    # 15. WRONG ARTIFACT DIGEST
    # -------------------------------------------------------------------------
    def test_15_wrong_artifact_digest_rejected(self, tmp_path: Path) -> None:
        """RESULT claiming an artifact hash that differs from staged ARTIFACT digest fails verification."""
        cp, db, task_id, disp_id, sess_id, _ = self._setup_baseline_chain(tmp_path)
        store = cp.store.provenance

        # Second dispatch with staged artifact 'a'*64 but result claims 'b'*64
        disp2 = store.append_event(
            entity_type=ProvenanceEntityType.DISPATCH,
            entity_id="disp_601",
            actor="CONTROL_PLANE",
            task_id=task_id,
            attempt_number=2,
            dispatch_id="disp_601",
            session_id=sess_id,
            payload={"dispatch_digest": "dd601", "worker_id": "worker-1"},
        )
        store.append_event(
            entity_type=ProvenanceEntityType.ARTIFACT,
            entity_id="disp_601:out.py",
            actor="WORKER:worker-1",
            task_id=task_id,
            attempt_number=2,
            dispatch_id="disp_601",
            session_id=sess_id,
            payload={"relative_path": "out.py", "sha256": "a" * 64},
        )
        store.append_event(
            entity_type=ProvenanceEntityType.RESULT,
            entity_id="res_601",
            actor="WORKER:worker-1",
            task_id=task_id,
            attempt_number=2,
            dispatch_id="disp_601",
            session_id=sess_id,
            payload={"dispatch_digest": "dd601", "worker_id": "worker-1", "artifact_hashes": {"out.py": "b" * 64}},
        )
        rep = cp.verify_provenance()
        assert rep.valid is False
        assert any(e["code"] == "ARTIFACT_DIGEST_MISMATCH" for e in rep.errors)
        cp.close()
        self.results.append(
            ProvenanceAttackScenarioResult(
                15, "wrong_artifact_digest", "Result manifest digest differs from staged artifact", "Artifact digest consistency", "ARTIFACT_DIGEST_MISMATCH", True
            )
        )

    # -------------------------------------------------------------------------
    # 16. VERIFICATION DOWNGRADE
    # -------------------------------------------------------------------------
    def test_16_verification_downgrade_rejected(self, tmp_path: Path) -> None:
        """Regressing verification stage order is detected as VERIFICATION_STAGE_DOWNGRADE."""
        cp, db, task_id, disp_id, sess_id, _ = self._setup_baseline_chain(tmp_path)
        store = cp.store.provenance

        # Chain already reached EXECUTION_VERIFIED (rank 5); now record RESULT_RECEIVED (rank 1)
        store.append_event(
            entity_type=ProvenanceEntityType.VERIFICATION,
            entity_id="disp_501:downgrade",
            actor="CONTROL_PLANE",
            task_id=task_id,
            attempt_number=1,
            dispatch_id=disp_id,
            session_id=sess_id,
            payload={"stage": VerificationStage.RESULT_RECEIVED.value},
        )
        rep = cp.verify_provenance()
        assert rep.valid is False
        assert any(e["code"] == "VERIFICATION_STAGE_DOWNGRADE" for e in rep.errors)
        cp.close()
        self.results.append(
            ProvenanceAttackScenarioResult(
                16, "verification_downgrade", "Verification stage regression (rank 5 to 1)", "Monotonic stage rank check", "VERIFICATION_STAGE_DOWNGRADE", True
            )
        )

    # -------------------------------------------------------------------------
    # 17. UNAUTHORIZED HUMAN ACCEPTANCE
    # -------------------------------------------------------------------------
    def test_17_unauthorized_human_acceptance_rejected(self, tmp_path: Path) -> None:
        """Worker actor or missing operator_id fails closed on HUMAN_ACCEPTANCE."""
        cp, db, task_id, _, _, _ = self._setup_baseline_chain(tmp_path)
        store = cp.store.provenance

        # Worker actor attempting HUMAN_ACCEPTANCE
        with pytest.raises(ProvenanceError) as exc_info1:
            store.append_event(
                entity_type=ProvenanceEntityType.HUMAN_ACCEPTANCE,
                entity_id="ha_bad_actor",
                actor="WORKER:worker-1",
                task_id=task_id,
                payload={"operator_id": "worker-1"},
            )
        assert exc_info1.value.error_code == "UNAUTHORIZED_ACCEPTANCE"

        # Missing operator_id
        with pytest.raises(ProvenanceError) as exc_info2:
            store.append_event(
                entity_type=ProvenanceEntityType.HUMAN_ACCEPTANCE,
                entity_id="ha_no_op",
                actor="HUMAN:unspecified",
                task_id=task_id,
                payload={},
            )
        assert exc_info2.value.error_code == "UNAUTHORIZED_ACCEPTANCE"
        cp.close()
        self.results.append(
            ProvenanceAttackScenarioResult(
                17, "unauthorized_human_acceptance", "Worker attempting engineering acceptance", "Human operator gate", "UNAUTHORIZED_ACCEPTANCE", True
            )
        )

    # -------------------------------------------------------------------------
    # 18. ACCEPTANCE WITHOUT VERIFICATION
    # -------------------------------------------------------------------------
    def test_18_acceptance_without_verification_rejected(self, tmp_path: Path) -> None:
        """Recording human acceptance on a task that has no verification fails closed."""
        db = tmp_path / "prov_unverified.db"
        cp = AEOControlPlane(db_path=str(db), staging_root=str(tmp_path / "st"))
        cp.startup()
        t = cp.submit_objective("Unverified task")

        # Directly attempt human acceptance on task before any verification exists
        with pytest.raises(ProvenanceError) as exc_info:
            cp.record_human_acceptance(t.task_id, attempt_number=1, operator_id="op-tamil")
        assert exc_info.value.error_code == "ACCEPTANCE_WITHOUT_VERIFICATION"

        # Also verify verify_chain flags it if directly written into DB
        conn = sqlite3.connect(db)
        # Append without verification
        store = cp.store.provenance
        store.append_event(
            entity_type=ProvenanceEntityType.HUMAN_ACCEPTANCE,
            entity_id="ha_premature",
            actor="HUMAN:op-tamil",
            task_id=t.task_id,
            payload={"operator_id": "op-tamil"},
        )
        rep = cp.verify_provenance()
        assert rep.valid is False
        assert any(e["code"] == "ACCEPTANCE_WITHOUT_VERIFICATION" for e in rep.errors)
        cp.close()
        self.results.append(
            ProvenanceAttackScenarioResult(
                18, "acceptance_without_verification", "Human acceptance recorded without prior verification", "Lifecycle ordering enforcement", "ACCEPTANCE_WITHOUT_VERIFICATION", True
            )
        )

    # -------------------------------------------------------------------------
    # 19. INCOMPLETE CHAIN
    # -------------------------------------------------------------------------
    def test_19_incomplete_chain_rejected(self, tmp_path: Path) -> None:
        """Task missing essential lifecycle events (e.g. RESULT or VERIFICATION) fails complete chain verification."""
        db = tmp_path / "prov_incomplete.db"
        cp = AEOControlPlane(db_path=str(db), staging_root=str(tmp_path / "st"))
        cp.startup()
        store = cp.store.provenance

        # Only TASK and ATTEMPT recorded
        t_ev = store.append_event(
            entity_type=ProvenanceEntityType.TASK, entity_id="task_inc", actor="CP", task_id="task_inc", payload={}
        )
        store.append_event(
            entity_type=ProvenanceEntityType.ATTEMPT,
            entity_id="att_inc",
            actor="CP",
            task_id="task_inc",
            attempt_number=1,
            predecessor_event_id=t_ev.event_id,
            payload={},
        )

        rep = cp.verify_provenance(require_complete_chain_for_tasks=["task_inc"])
        assert rep.valid is False
        assert any(e["code"] == "INCOMPLETE_TASK_CHAIN" for e in rep.errors)
        cp.close()
        self.results.append(
            ProvenanceAttackScenarioResult(
                19, "incomplete_chain", "Task chain missing DISPATCH/RESULT/VERIFICATION", "Complete lifecycle check", "INCOMPLETE_TASK_CHAIN", True
            )
        )

    # -------------------------------------------------------------------------
    # 20. CHAIN RESTART & VERIFICATION
    # -------------------------------------------------------------------------
    def test_20_chain_restart_and_verification(self, tmp_path: Path) -> None:
        """Persisted chain cleanly survives process/connection close and reopens with verified integrity."""
        cp, db, task_id, _, _, tip_digest = self._setup_baseline_chain(tmp_path)
        events_before = cp.store.provenance.list_events()
        assert len(events_before) == 9
        cp.close()

        # Reopen afresh
        cp2 = AEOControlPlane(db_path=str(db), staging_root=str(tmp_path / "st"))
        cp2.startup()
        events_after = cp2.store.provenance.list_events()
        assert len(events_after) == 9
        assert [e.event_digest for e in events_before] == [e.event_digest for e in events_after]

        rep = cp2.verify_provenance(expected_tip_digest=tip_digest)
        assert rep.valid is True
        assert rep.event_count == 9
        assert rep.tip_digest == tip_digest
        cp2.close()
        self.results.append(
            ProvenanceAttackScenarioResult(
                20, "chain_restart_and_verification", "DB closed and reopened with fresh ControlPlane instance", "Cold-start chain verification", "PASS", True
            )
        )

    # -------------------------------------------------------------------------
    # 21. RECONNECTION LINEAGE INVARIANTS
    # -------------------------------------------------------------------------
    def test_21_reconnection_lineage_preserves_valid_reconnect(self, tmp_path: Path) -> None:
        """Verifies that legitimate reconnect with parent_session_id from the SAME worker validates cleanly."""
        cp, db, task_id, disp_id, sess_id, _ = self._setup_baseline_chain(tmp_path)
        store = cp.store.provenance

        # Legitimate worker-1 reconnect
        store.append_event(
            entity_type=ProvenanceEntityType.WORKER_SESSION,
            entity_id="sess_102",
            actor="CONTROL_PLANE",
            session_id="sess_102",
            payload={"worker_id": "worker-1", "parent_session_id": sess_id},
        )
        # worker-1 completes second attempt under sess_102 citing disp_501
        store.append_event(
            entity_type=ProvenanceEntityType.ARTIFACT,
            entity_id="disp_501:extra.py",
            actor="WORKER:worker-1",
            task_id=task_id,
            attempt_number=1,
            dispatch_id=disp_id,
            session_id="sess_102",
            payload={"relative_path": "extra.py", "sha256": "c" * 64},
        )
        rep = cp.verify_provenance()
        assert rep.valid is True
        assert rep.errors == []
        cp.close()

    # -------------------------------------------------------------------------
    # 22. PROVENANCE TRUST MODEL DISCLOSURE
    # -------------------------------------------------------------------------
    def test_22_trust_model_honest_disclosure_intact(self) -> None:
        """Verifies the 5-point honest trust model disclosures."""
        assert len(PROVENANCE_TRUST_MODEL) == 5
        assert PROVENANCE_TRUST_MODEL["1_integrity_detection"]["status"] == "IMPLEMENTED_AND_VERIFIED"
        assert PROVENANCE_TRUST_MODEL["2_cryptographic_authenticity"]["status"] == "SYMMETRIC_SESSION_IPC_ONLY"
        assert PROVENANCE_TRUST_MODEL["3_tamper_evidence"]["status"] == "LOCAL_CHAIN_WITH_ANCHOR_CAVEAT"
        assert PROVENANCE_TRUST_MODEL["4_independent_trusted_storage"]["status"] == "NOT_IMPLEMENTED_IN_SCOPE_A"
        assert PROVENANCE_TRUST_MODEL["5_hardware_backed_attestation"]["status"] == "NOT_IMPLEMENTED_IN_SCOPE_A"
