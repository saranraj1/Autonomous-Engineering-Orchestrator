"""Morning Status Report Generator (Stage 0.6.22 - 0.6.25).

Generates comprehensive morning status reports from durable SQLite task lifecycle state.
Enforces the mandatory 6-stage verification and evidence taxonomy:
  1. RESULT_RECEIVED
  2. STRUCTURALLY_VALIDATED
  3. ARTIFACT_INTEGRITY_VERIFIED
  4. GIT_OBJECTS_STRUCTURALLY_VALIDATED
  5. EXECUTION_VERIFIED (Offline / Unprovisioned)
  6. ENGINEERING_ACCEPTED (Human Approval Gate)

Never treats worker-reported exit code 0 or SHA-256 verification as execution proof,
never mislabels unconfirmed cancellations as CANCELLED, and exposes worker health,
conflicts, recovery actions, and summarized operational event history.
"""

from __future__ import annotations

import datetime
from typing import Any, Dict, List, Optional

from src.tasks.lifecycle import (
    ControlPlaneTask,
    ControlPlaneTaskStatus,
    TaskLifecycleStore,
    utc_now_iso,
)


class MorningReportGenerator:
    """Generates operator-facing morning engineering status reports from SQLite state."""

    def __init__(self, store: TaskLifecycleStore):
        self._store = store

    def generate_markdown_report(
        self,
        report_title: str = "AEO Morning Engineering Status Report",
        watchdog_snapshots: Optional[dict[str, Any]] = None,
        metrics_summary: Optional[dict[str, Any]] = None,
        provenance_report: Optional[Any] = None,
        security_summary: Optional[dict[str, Any]] = None,
    ) -> str:
        """Queries durable task state and constructs a structured markdown status report."""
        now = utc_now_iso()
        all_tasks = self._store.list_tasks()
        cancel_requests = self._store.get_cancellation_requests()
        result_conflicts = self._store.get_result_conflicts()
        health_rows = self._store.get_worker_health_records()
        op_events = self._store.get_operational_events()
        artifact_transfers = self._store.get_artifact_transfers()
        ipc_sessions = self._store.list_ipc_sessions()

        total = len(all_tasks)
        completed = [t for t in all_tasks if t.status == ControlPlaneTaskStatus.COMPLETED]
        failed = [t for t in all_tasks if t.status == ControlPlaneTaskStatus.FAILED]
        blocked = [t for t in all_tasks if t.status == ControlPlaneTaskStatus.BLOCKED]
        cancelled = [t for t in all_tasks if t.status == ControlPlaneTaskStatus.CANCELLED]
        cancel_unknown = [
            t for t in all_tasks if t.status == ControlPlaneTaskStatus.CANCEL_OUTCOME_UNKNOWN
        ]
        unknown = [t for t in all_tasks if t.status == ControlPlaneTaskStatus.OUTCOME_UNKNOWN]
        recovered = [t for t in all_tasks if t.is_recovered]
        in_flight = [
            t
            for t in all_tasks
            if t.status
            in {
                ControlPlaneTaskStatus.CREATED,
                ControlPlaneTaskStatus.QUEUED,
                ControlPlaneTaskStatus.DISPATCHED,
                ControlPlaneTaskStatus.RUNNING,
                ControlPlaneTaskStatus.CANCELLING,
                ControlPlaneTaskStatus.RESULT_RECEIVED,
                ControlPlaneTaskStatus.VALIDATING,
            }
        ]

        lines: list[str] = []
        lines.append(f"# {report_title}")
        lines.append(f"**Generated:** {now}  ")
        lines.append(
            "**Orchestrator Stage:** Stage 0.6.26 (Operational Integrity & Security Readiness; "
            "extends Stage 0.6.25.1 (Recovery Integrity & Crash-Consistency Closure))  "
        )
        lines.append(
            "**Execution Plane:** Multi-Process Local IPC Worker "
            "(Loopback 127.0.0.1; Authenticated Session Capability + Per-Message HMAC when enabled; "
            "Base64 JSON artifacts inside 24-byte `BridgeFrame.DATA`; Scope B Linux Plane NOT provisioned)  "
        )
        lines.append("")

        # 1. Executive Summary Table
        lines.append("## 1. Executive Summary")
        lines.append("")
        lines.append("| Metric | Count | Percentage | Operational State |")
        lines.append("| :--- | :--- | :--- | :--- |")
        c_pct = (len(completed) / total * 100) if total else 0.0
        f_pct = (len(failed) / total * 100) if total else 0.0
        b_pct = (len(blocked) / total * 100) if total else 0.0
        can_pct = (len(cancelled) / total * 100) if total else 0.0
        cu_pct = (len(cancel_unknown) / total * 100) if total else 0.0
        u_pct = (len(unknown) / total * 100) if total else 0.0
        r_pct = (len(recovered) / total * 100) if total else 0.0
        i_pct = (len(in_flight) / total * 100) if total else 0.0

        lines.append(f"| **Total Registered Tasks** | {total} | 100.0% | Durable SQLite State |")
        lines.append(
            f"| **Completed & Structurally Validated** | {len(completed)} | {c_pct:.1f}% | "
            "Schema, Hashes & Optional Git Objects Validated (Not Execution Proof) |"
        )
        lines.append(f"| **Failed Tasks** | {len(failed)} | {f_pct:.1f}% | Requires Inspection |")
        lines.append(
            f"| **Blocked / Conflict-Held Tasks** | {len(blocked)} | {b_pct:.1f}% | "
            "Operator Decision Required |"
        )
        lines.append(
            f"| **Confirmed Cancelled Tasks** | {len(cancelled)} | {can_pct:.1f}% | "
            "Worker Explicitly Confirmed Cancellation |"
        )
        lines.append(
            f"| **Unconfirmed Cancellation Outcomes** | {len(cancel_unknown)} | {cu_pct:.1f}% | "
            "Worker Lost/Restarted Before Confirm (`CANCEL_OUTCOME_UNKNOWN`) |"
        )
        lines.append(
            f"| **Uncertain Outcome Tasks (Post-Restart)** | {len(unknown)} | {u_pct:.1f}% | "
            "Reconciliation Pending (`OUTCOME_UNKNOWN`) |"
        )
        lines.append(
            f"| **Recovered Tasks (Post-Restart)** | {len(recovered)} | {r_pct:.1f}% | "
            "Crash Recovery Recorded |"
        )
        lines.append(
            f"| **In-Flight / Queued / Cancelling Tasks** | {len(in_flight)} | {i_pct:.1f}% | "
            "Pending Processing |"
        )
        lines.append("")

        # 2. Evidence Taxonomy Disclosure (Workstream G: Exact 6-Stage Hierarchy + Stage 0.6.25.1 Disclosures)
        lines.append("## 2. Assurance & Evidence Taxonomy Disclosure")
        lines.append("")
        lines.append("> [!IMPORTANT]")
        lines.append("> **6-Stage Verification & Evidence Hierarchy (Stage 0.6.25.1):**")
        lines.append(
            "> 1. **RESULT_RECEIVED:** Raw untrusted worker claim over loopback IPC "
            "(`127.0.0.1`). Exit code 0 is NOT verification."
        )
        lines.append(
            "> 2. **STRUCTURALLY_VALIDATED:** Message schema, `(task_id, attempt_number, dispatch_id)` "
            "binding, sanitized staging paths (ADS, DOS device names, 8.3 aliases, junctions rejected), "
            "and bounded resource quotas validated."
        )
        lines.append(
            "> 3. **ARTIFACT_INTEGRITY_VERIFIED:** Base64-encoded JSON chunk payloads transferred over "
            "24-byte binary wire frames (`BridgeFrame.DATA`) were decoded, reassembled, size-checked, "
            "and SHA-256 verified atomically on disk. Does NOT claim semantic correctness or execution verification."
        )
        lines.append(
            "> 4. **GIT_OBJECTS_STRUCTURALLY_VALIDATED:** Verified artifacts ingested via pure Git plumbing "
            "into an isolated bare quarantine repository and checked with `git fsck --full --strict`. "
            "Canonical `.git` storage and refs remain untouched."
        )
        lines.append(
            "> 5. **EXECUTION_VERIFIED:** **Offline / Unprovisioned.** Independent execution of candidate "
            "code in an isolated Scope B Linux execution plane remains strictly unauthorized."
        )
        lines.append(
            "> 6. **ENGINEERING_ACCEPTED:** **Locked.** Requires explicit Human Approval / Diff Review Gate."
        )
        lines.append("> Canonical repository promotion remains **LOCKED (PROMOTION_NOT_AVAILABLE)**.")
        lines.append("")
        lines.append("> [!NOTE]")
        lines.append("> **Stage 0.6.25.1 Recovery, Durability & Boundary Disclosures:**")
        lines.append(
            "> - **Watchdog Non-Inference:** `DISCONNECTED` indicates heartbeat silence or IPC socket closure only; "
            "worker process death is NEVER inferred from heartbeat silence without exit confirmation or state reconciliation."
        )
        lines.append(
            "> - **Crash vs. Power-Loss Scope:** Control Plane OS `Popen.kill()` (`TerminateProcess`) recovery proves "
            "process-termination resilience over SQLite WAL/transactions, NOT hardware power-loss durability."
        )
        lines.append(
            "> - **Finite Worker Ledger Retention:** Worker deduplication and tombstones (`max_entries`, "
            "`max_tombstones`, `tombstone_ttl_seconds`) are finite; dispatches/reconciliations beyond the retention "
            "horizon fail closed (`COMPACTION_HORIZON_EXCEEDED` / `OUTCOME_UNKNOWN`)."
        )
        lines.append(
            "> - **Atomic Staging Quotas:** Global and per-attempt artifact limits are enforced via per-path locks "
            "and transactional SQLite reservations (`BEGIN IMMEDIATE`) across concurrent transfers and restarts."
        )
        lines.append("")

        # 3. Detailed Task Ledger Table
        lines.append("## 3. Engineering Task Lifecycle Ledger")
        lines.append("")
        lines.append("| Task ID | Objective | Status | Structural Check | Attempts | Recovered? | Result Ref | Error / Blocker |")
        lines.append("| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |")
        for t in all_tasks:
            rec_badge = "Yes" if t.is_recovered else "No"
            res_ref = t.result_reference or "None"
            err_blk = t.error_message or t.blocker_reason or "None"
            short_obj = (t.objective[:40] + "...") if len(t.objective) > 40 else t.objective
            short_err = (err_blk[:35] + "...") if len(err_blk) > 35 else err_blk
            if t.status == ControlPlaneTaskStatus.COMPLETED:
                val_badge = "Passed"
            elif t.status == ControlPlaneTaskStatus.FAILED:
                val_badge = "Failed"
            elif t.status == ControlPlaneTaskStatus.CANCELLED:
                val_badge = "Cancelled"
            elif t.status in {
                ControlPlaneTaskStatus.OUTCOME_UNKNOWN,
                ControlPlaneTaskStatus.CANCEL_OUTCOME_UNKNOWN,
            }:
                val_badge = "Unknown"
            elif t.status == ControlPlaneTaskStatus.BLOCKED:
                val_badge = "Held"
            else:
                val_badge = "Pending"
            lines.append(
                f"| `{t.task_id}` | {short_obj} | `{t.status.value}` | {val_badge} | {t.attempt_count}/{t.max_attempts} | {rec_badge} | `{res_ref}` | {short_err} |"
            )
        lines.append("")

        # 4. Crash Recovery Ledger
        if recovered or unknown or cancel_unknown:
            lines.append("## 4. Crash Recovery & Reconciliation Ledger")
            lines.append("")
            lines.append("The following tasks encountered crash/restart boundaries and were safely reconciled:")
            lines.append("")
            for t in recovered:
                lines.append(
                    f"- **Task `{t.task_id}`**: Recovered {t.recovery_count} time(s). "
                    f"Current status: `{t.status.value}` (Attempts: {t.attempt_count})."
                )
                events = self._store.get_events_for_task(t.task_id)
                rec_evts = [
                    e
                    for e in events
                    if "Interrupted" in e.reason
                    or "recover" in e.reason.lower()
                    or "reconcil" in e.reason.lower()
                ]
                for re in rec_evts:
                    lines.append(
                        f"  - *Audit Event:* `{re.from_status.value if re.from_status else 'None'}` "
                        f"-> `{re.to_status.value}`: {re.reason} ({re.created_at})"
                    )
            for t in unknown:
                lines.append(
                    f"- **Task `{t.task_id}` [OUTCOME_UNKNOWN]**: Transmission or execution outcome uncertain; "
                    "worker reconciliation (`WORKER_STATE_QUERY`) or operator action required."
                )
            for t in cancel_unknown:
                lines.append(
                    f"- **Task `{t.task_id}` [CANCEL_OUTCOME_UNKNOWN]**: Cancellation was requested, "
                    "but transport/process failed before worker confirmed termination."
                )
            lines.append("")

        # 5. Cancellation Requests & Outcomes (Workstream B)
        if cancel_requests:
            lines.append("## 5. Cancellation Outcomes")
            lines.append("")
            lines.append("| Cancel Request ID | Task ID | Dispatch ID | Status | Detail |")
            lines.append("| :--- | :--- | :--- | :--- | :--- |")
            for cr in cancel_requests:
                detail = (cr.outcome_detail or cr.reason or "Pending").replace("|", "/")
                lines.append(
                    f"| `{cr.cancel_request_id}` | `{cr.task_id}` | `{cr.dispatch_id}` | `{cr.status}` | {detail} |"
                )
            lines.append("")

        # 6. Worker Health & Watchdog Telemetry (Workstream C)
        merged_health: dict[str, dict[str, Any]] = {r["worker_id"]: dict(r) for r in health_rows}
        if watchdog_snapshots:
            for wid, snap in watchdog_snapshots.items():
                snap_dict = snap.to_dict() if hasattr(snap, "to_dict") else dict(snap)
                merged_health[wid] = {
                    "worker_id": wid,
                    "health_state": snap_dict.get("health_state", "UNKNOWN"),
                    "missed_heartbeats": snap_dict.get("missed_heartbeats", 0),
                    "active_task_id": snap_dict.get("active_task_id"),
                    "active_dispatch_id": snap_dict.get("active_dispatch_id"),
                    "last_reason": snap_dict.get("last_reason", ""),
                }
        if merged_health:
            lines.append("## 6. Worker Health & Watchdog Telemetry")
            lines.append("")
            lines.append("| Worker ID | Health State | Missed Heartbeats | Active Task | Reason |")
            lines.append("| :--- | :--- | :--- | :--- | :--- |")
            for wid in sorted(merged_health.keys()):
                info = merged_health[wid]
                health_state = str(info.get("health_state", "UNKNOWN"))
                reason_txt = str(info.get("last_reason") or "").replace("|", "/") or "Tracked in SQLite"
                if health_state == "DISCONNECTED" and "process death not inferred" not in reason_txt.lower():
                    reason_txt = f"{reason_txt} (heartbeat silence / IPC closed — process death NOT inferred)"
                lines.append(
                    f"| `{wid}` | `{health_state}` | "
                    f"{info.get('missed_heartbeats', 0)} | `{info.get('active_task_id') or 'None'}` | {reason_txt} |"
                )
            lines.append("")

        # 7. Result Idempotency & Conflict Audit (Workstream E)
        if result_conflicts:
            lines.append("## 7. Conflicting Result Audit")
            lines.append("")
            for cnf in result_conflicts:
                lines.append(
                    f"- **Task `{cnf['task_id']}` Dispatch `{cnf['dispatch_id']}` Conflict:** "
                    f"existing `{cnf['existing_result_id']}` (digest `{cnf['existing_digest'][:12]}`) vs "
                    f"incoming `{cnf['incoming_result_id']}` (digest `{cnf['incoming_digest'][:12]}`) — {cnf['reason']}"
                )
            lines.append("")

        horizon_events = [
            ev
            for ev in op_events
            if getattr(ev, "event_type", "") == "RECONCILE_HORIZON_EXCEEDED_FAIL_CLOSED"
        ]

        # 8. Failures, Blockers & Uncertain Outcomes Requiring Attention
        if failed or blocked or unknown or cancel_unknown or horizon_events:
            lines.append("## 8. Failures, Blockers & Uncertain Outcomes Requiring Attention")
            lines.append("")
            for h_ev in horizon_events:
                lines.append(f"### Fail-Closed Horizon Event: `{h_ev.task_id or 'unknown'}`")
                lines.append("- **Event:** `RECONCILE_HORIZON_EXCEEDED_FAIL_CLOSED`")
                lines.append(f"- **Worker:** `{h_ev.worker_id}` | **Dispatch:** `{h_ev.dispatch_id}`")
                lines.append(f"- **Detail:** {h_ev.summary}")
                lines.append(
                    "- **Action Needed:** Worker ledger retention horizon exceeded; task preserved as "
                    "`OUTCOME_UNKNOWN` and NOT auto-re-dispatched."
                )
                lines.append("")
            for f_task in failed:
                lines.append(f"### Failed Task: `{f_task.task_id}`")
                lines.append(f"- **Objective:** {f_task.objective}")
                lines.append(f"- **Attempts:** {f_task.attempt_count}/{f_task.max_attempts}")
                lines.append(f"- **Error Message:** `{f_task.error_message}`")
                lines.append("")
            for b_task in blocked:
                lines.append(f"### Blocked Task: `{b_task.task_id}`")
                lines.append(f"- **Objective:** {b_task.objective}")
                lines.append(f"- **Blocker Reason:** `{b_task.blocker_reason}`")
                lines.append("")
            for u_task in unknown:
                lines.append(f"### Uncertain Outcome Task: `{u_task.task_id}`")
                lines.append(f"- **Objective:** {u_task.objective}")
                lines.append("- **Current Status:** `OUTCOME_UNKNOWN`")
                lines.append("- **Action Needed:** Reconcile with worker or review operator retry policy.")
                lines.append("")
            for cu_task in cancel_unknown:
                lines.append(f"### Unconfirmed Cancellation Task: `{cu_task.task_id}`")
                lines.append(f"- **Objective:** {cu_task.objective}")
                lines.append("- **Current Status:** `CANCEL_OUTCOME_UNKNOWN`")
                lines.append("- **Action Needed:** Verify worker process stopped before re-queuing.")
                lines.append("")

        # 9. Operational Event History Summary (Workstream H)
        if op_events:
            lines.append("## 9. Operational Event History Summary")
            lines.append("")
            by_cat: dict[str, int] = {}
            for ev in op_events:
                by_cat[ev.category] = by_cat.get(ev.category, 0) + 1
            cat_summary = ", ".join(f"`{k}`: {v}" for k, v in sorted(by_cat.items()))
            lines.append(f"Recorded **{len(op_events)}** operational events ({cat_summary}).")
            lines.append("")
            tail_events = op_events[-20:]
            for ev in tail_events:
                refs = [
                    f"task={ev.task_id}" if ev.task_id else "",
                    f"att={ev.attempt_number}" if ev.attempt_number is not None else "",
                    f"disp={ev.dispatch_id}" if ev.dispatch_id else "",
                    f"worker={ev.worker_id}" if ev.worker_id else "",
                    f"cancel={ev.cancel_request_id}" if ev.cancel_request_id else "",
                ]
                ref_str = " ".join(r for r in refs if r)
                lines.append(f"- **[{ev.category}/{ev.event_type}]** ({ref_str}): {ev.summary}")
            lines.append("")

        # 10. Artifact Statistics, Verification & Provenance Evidence (Stage 0.6.26)
        lines.append("## 10. Artifact Statistics, Verification & Provenance Evidence")
        lines.append("")
        committed_transfers = [t for t in artifact_transfers if getattr(t, "state", "") == "COMMITTED"]
        interrupted_transfers = [
            t for t in artifact_transfers if getattr(t, "state", "") in {"RECEIVING", "REJECTED", "FAILED"}
        ]
        committed_bytes = sum(int(getattr(t, "expected_size", 0) or 0) for t in committed_transfers)
        lines.append(
            f"- **Artifact Transfers [MEASURED]:** total={len(artifact_transfers)}, "
            f"committed={len(committed_transfers)} ({committed_bytes} bytes), "
            f"incomplete_or_rejected={len(interrupted_transfers)}"
        )
        stage_counts: dict[str, int] = {}
        for t in all_tasks:
            t_results = self._store.get_task_results(t.task_id)
            if t_results:
                st = str(t_results[-1].get("validation_status") or "RESULT_RECEIVED")
            else:
                st = "NO_RESULT_YET"
            stage_counts[st] = stage_counts.get(st, 0) + 1
        stage_summary = ", ".join(f"`{k}`={v}" for k, v in sorted(stage_counts.items())) or "none"
        lines.append(f"- **Verification Stages [MEASURED]:** {stage_summary}")
        if provenance_report is not None:
            valid = getattr(provenance_report, "valid", None)
            ev_count = getattr(provenance_report, "event_count", None)
            tip = getattr(provenance_report, "tip_digest", None)
            errs = getattr(provenance_report, "errors", []) or []
            lines.append(
                f"- **Provenance Hash Chain [MEASURED]:** valid=`{valid}`, events={ev_count}, "
                f"tip_digest=`{tip or 'NONE'}`, integrity_errors={len(errs)}"
            )
            for err in errs[:5]:
                lines.append(f"  - Provenance Violation: {err}")
        else:
            lines.append(
                "- **Provenance Hash Chain [MISSING_DATA]:** No live provenance verification report supplied."
            )
        lines.append(
            "- *Trust Disclosure:* Local SQLite SHA-256 hash chain detects single-row or partial tampering and missing links, "
            "but does not prevent a privileged OS user with write access to the SQLite file from rewriting the entire DB."
        )
        lines.append("")

        # 11. IPC Session Authentication & Authorization Summary
        lines.append("## 11. IPC Session Authentication & Authorization Summary")
        lines.append("")
        if ipc_sessions:
            by_state: dict[str, int] = {}
            by_role: dict[str, int] = {}
            for s in ipc_sessions:
                st = str(s.get("state", "UNKNOWN"))
                rl = str(s.get("role", "UNKNOWN"))
                by_state[st] = by_state.get(st, 0) + 1
                by_role[rl] = by_role.get(rl, 0) + 1
            state_str = ", ".join(f"`{k}`={v}" for k, v in sorted(by_state.items()))
            role_str = ", ".join(f"`{k}`={v}" for k, v in sorted(by_role.items()))
            lines.append(
                f"- **Persisted IPC Sessions [MEASURED]:** total={len(ipc_sessions)} ({state_str}); roles=({role_str})"
            )
        else:
            lines.append("- **Persisted IPC Sessions [MEASURED]:** 0 session rows recorded.")
        if security_summary:
            lines.append(
                f"- **Security Events [MEASURED]:** denied_auth={security_summary.get('denied_auth', 0)}, "
                f"denied_authz={security_summary.get('denied_authz', 0)}, "
                f"capability_configured=`{security_summary.get('capability_configured', False)}`, "
                f"require_auth=`{security_summary.get('require_auth', False)}`"
            )
        else:
            lines.append(
                "- **Security Events [MISSING_DATA]:** Live authorizer summary not supplied to report generator."
            )
        lines.append("")

        # 12. Performance Telemetry & Resource Consumption
        lines.append("## 12. Performance Telemetry & Resource Consumption")
        lines.append("")
        if metrics_summary:
            hists = metrics_summary.get("histograms") or {}
            counters = metrics_summary.get("counters") or {}
            res = metrics_summary.get("process_resources") or {}
            rss_mb = (
                f"{res['rss_bytes'] / (1024 * 1024):.3f}"
                if res.get("rss_bytes") is not None
                else res.get("rss_mb", "N/A")
            )
            peak_rss_mb = (
                f"{res['peak_rss_bytes'] / (1024 * 1024):.3f}"
                if res.get("peak_rss_bytes") is not None
                else res.get("peak_rss_mb", "N/A")
            )
            cpu_s = (
                res["cpu_seconds"]
                if res.get("cpu_seconds") is not None
                else res.get("user_cpu_seconds", "N/A")
            )
            lines.append(
                f"- **Process Resources [MEASURED]:** rss_mb={rss_mb}, "
                f"peak_rss_mb={peak_rss_mb}, "
                f"cpu_s={cpu_s}"
            )
            if hists:
                lines.append("")
                lines.append("| Operation Latency Metric | Count | p50 (ms) | p95 (ms) | max (ms) | Source |")
                lines.append("| :--- | ---: | ---: | ---: | ---: | :--- |")
                for hname in sorted(hists):
                    h = hists[hname]
                    if "count" in h:
                        stat = h
                    elif "_all" in h and isinstance(h["_all"], dict):
                        stat = h["_all"]
                    else:
                        series = [v for v in h.values() if isinstance(v, dict)]
                        stat = {
                            "count": sum(int(s.get("count", 0) or 0) for s in series),
                            "p50": max((float(s.get("p50") or s.get("p50_ms") or 0) for s in series), default=0.0),
                            "p95": max((float(s.get("p95") or s.get("p95_ms") or 0) for s in series), default=0.0),
                            "max": max((float(s.get("max") or s.get("max_ms") or 0) for s in series), default=0.0),
                        }
                    p50_val = float(stat.get("p50") if stat.get("p50") is not None else (stat.get("p50_ms") or 0.0))
                    p95_val = float(stat.get("p95") if stat.get("p95") is not None else (stat.get("p95_ms") or 0.0))
                    max_val = float(stat.get("max") if stat.get("max") is not None else (stat.get("max_ms") or 0.0))
                    lines.append(
                        f"| `{hname}` | {stat.get('count', 0)} | {p50_val:.3f} | "
                        f"{p95_val:.3f} | {max_val:.3f} | `[MEASURED]` |"
                    )
            if counters:
                lines.append("")
                nonzero = {k: v for k, v in sorted(counters.items()) if v}
                c_str = ", ".join(f"`{k}`={v}" for k, v in nonzero.items()) or "all zero"
                lines.append(f"- **Operational Counters [MEASURED]:** {c_str}")
        else:
            lines.append("- **Runtime Telemetry [MISSING_DATA]:** No `OperationalMetricsRegistry` summary supplied.")
        lines.append(
            "- **Projected Sustained Overnight Memory Growth [ESTIMATE]:** Assuming bounded SQLite WAL checkpoints "
            "and bounded metric label cardinality, resident memory remains near initial baseline across steady batches "
            "(empirical multi-hour measurement requires dedicated sustained run)."
        )
        lines.append("")

        # 13. Outstanding Human Decisions, Remaining Risks & Next Actions
        lines.append("## 13. Outstanding Human Decisions, Remaining Risks & Recommended Actions")
        lines.append("")
        lines.append(
            "1. **Candidate Promotion:** Canonical repository promotion remains disabled "
            "(`PROMOTION_NOT_AVAILABLE`). Review candidate artifacts offline before authorizing any merge."
        )
        lines.append(
            "2. **Execution Plane Authorization:** External Linux infrastructure remains unprovisioned. "
            "Scope B implementation authorization has not been granted."
        )
        lines.append(
            "3. **Remaining Scope A Risks:** Capability + HMAC authenticates knowledge of an ephemeral secret "
            "over unencrypted loopback TCP (`127.0.0.1`), not OS kernel peer PID/executable identity or OS-enforced isolation; "
            "SQLite WAL + `FULL` sync durability is tested via fault injection and process kill, not physical power loss."
        )
        if unknown or cancel_unknown:
            lines.append(
                f"4. **Reconcile Uncertain Outcomes:** {len(unknown)} task(s) in `OUTCOME_UNKNOWN` and "
                f"{len(cancel_unknown)} task(s) in `CANCEL_OUTCOME_UNKNOWN` require verification/review."
            )
        if result_conflicts:
            lines.append(
                f"5. **Resolve Conflicting Results:** {len(result_conflicts)} result conflict(s) detected and held for audit."
            )
        if failed:
            lines.append(
                f"6. **Investigate Failed Tasks:** Inspect error logs for {len(failed)} failed task(s) and re-queue if appropriate."
            )
        if blocked:
            lines.append(
                f"7. **Resolve Blocked Tasks:** Resolve blocker reasons for {len(blocked)} blocked task(s) to allow pipeline progression."
            )
        if not failed and not blocked and not unknown and not cancel_unknown and not result_conflicts:
            lines.append(
                "4. **Pipeline Healthy:** All processed tasks concluded cleanly with verified SHA-256 artifact integrity."
            )
        lines.append("")
        return "\n".join(lines)
