"""Comprehensive Project Morning Engineering Dossier Builder.

Synthesizes rich, review-ready engineering dossiers from durable AEO project state:
- Executive TL;DR & SLA telemetry
- Mermaid + structured diagrams (Execution DAG, Self-Repair Sequence, Cost/Token Chart)
- Integrated + active worktree Git diffs, file inventories, and +/- line stats
- Verification command evidence hashes & failure-to-repair forensics
- Self-contained offline HTML report with inline SVGs & print stylesheet
"""

from __future__ import annotations

from dataclasses import dataclass, field
import html as html_lib
import json
import os
import re
import subprocess
from typing import Any

from src.diagnostics.redaction import SecretRedactor
from src.tasks.lifecycle import utc_now_iso


@dataclass
class DossierTaskCard:
    task_id: str
    title: str
    description: str
    objective: str
    status: str
    priority: str
    tier: int
    dependencies: list[str] = field(default_factory=list)
    acceptance_criteria: list[str] = field(default_factory=list)
    verification_commands: list[str] = field(default_factory=list)
    attempt_count: int = 0
    max_attempts: int = 3
    repair_attempts: int = 0
    was_repaired: bool = False
    verification_status: str = "NONE"
    verification_passed: bool = False
    verification_exit_code: int | None = None
    verification_evidence_hash: str = ""
    verification_stdout: str = ""
    worktree_branch: str = ""
    commit_sha: str = ""
    changed_files: list[str] = field(default_factory=list)
    insertions: int = 0
    deletions: int = 0
    diff_stat: str = ""
    diff_excerpt: str = ""
    model_used: str = ""
    provider_used: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: float = 0.0
    failures: list[dict[str, Any]] = field(default_factory=list)
    is_required: bool = True
    budget_deferred: bool = False
    deferred_reason: str = ""
    shortfall_usd: float = 0.0
    shortfall_tokens: int = 0
    budget_downgraded: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "title": self.title,
            "description": self.description,
            "objective": self.objective,
            "status": self.status,
            "priority": self.priority,
            "tier": self.tier,
            "dependencies": self.dependencies,
            "acceptance_criteria": self.acceptance_criteria,
            "verification_commands": self.verification_commands,
            "attempt_count": self.attempt_count,
            "max_attempts": self.max_attempts,
            "repair_attempts": self.repair_attempts,
            "was_repaired": self.was_repaired,
            "verification_status": self.verification_status,
            "verification_passed": self.verification_passed,
            "verification_exit_code": self.verification_exit_code,
            "verification_evidence_hash": self.verification_evidence_hash,
            "verification_stdout": self.verification_stdout,
            "worktree_branch": self.worktree_branch,
            "commit_sha": self.commit_sha,
            "changed_files": self.changed_files,
            "insertions": self.insertions,
            "deletions": self.deletions,
            "diff_stat": self.diff_stat,
            "diff_excerpt": self.diff_excerpt,
            "model_used": self.model_used,
            "provider_used": self.provider_used,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cost_usd": round(self.cost_usd, 6),
            "latency_ms": round(self.latency_ms, 2),
            "failures": self.failures,
            "is_required": self.is_required,
            "budget_deferred": self.budget_deferred,
            "deferred_reason": self.deferred_reason,
            "shortfall_usd": round(self.shortfall_usd, 6),
            "shortfall_tokens": self.shortfall_tokens,
            "budget_downgraded": self.budget_downgraded,
        }


def _git_cmd(repo_path: str, args: list[str]) -> tuple[int, str]:
    if not repo_path or not os.path.isdir(repo_path):
        return 1, ""
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=repo_path,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=8,
        )
        return proc.returncode, proc.stdout or ""
    except Exception:
        return 1, ""


def _parse_numstat(numstat_out: str) -> tuple[list[str], int, int]:
    files: list[str] = []
    ins_total = 0
    del_total = 0
    for line in numstat_out.splitlines():
        parts = line.split("\t")
        if len(parts) >= 3:
            add_s, del_s, path = parts[0].strip(), parts[1].strip(), parts[2].strip()
            if path:
                files.append(path)
            if add_s.isdigit():
                ins_total += int(add_s)
            if del_s.isdigit():
                del_total += int(del_s)
    return files, ins_total, del_total


def _sanitize_mermaid_label(text: str, max_len: int = 44) -> str:
    cleaned = re.sub(r"[\"`\[\]{}<>\r\n]+", " ", str(text or "")).strip()
    if len(cleaned) > max_len:
        cleaned = cleaned[: max_len - 3] + "..."
    return cleaned


class ProjectMorningDossierBuilder:
    """Builds comprehensive JSON + Mermaid Markdown + Standalone HTML engineering dossiers."""

    def build(
        self,
        svc: Any,
        project_id: str,
        to_jsonable: Any | None = None,
        lifecycle_appendix_md: str = "",
    ) -> dict[str, Any]:
        conv = to_jsonable or (lambda x: x)
        proj = svc.get_project(project_id)
        exec_status = conv(svc.get_execution_status(project_id))
        econ = conv(svc.get_project_economics(project_id))
        failures = conv(svc.get_project_failures(project_id))
        diff_payload = conv(svc.get_project_diff(project_id))
        summary = exec_status.get("summary", {})
        graph_version = summary.get("active_graph_version") or 1

        graph = None
        try:
            graph = svc.get_plan(project_id, version=graph_version)
        except Exception:
            graph = None

        invocations = []
        try:
            invocations = conv(svc.repository.get_model_invocations_for_project(project_id, graph_version=graph_version))
        except Exception:
            invocations = []

        routing_history = []
        try:
            routing_history = conv(svc.get_routing_history(project_id, graph_version=graph_version))
        except Exception:
            routing_history = []

        doc_audit = exec_status.get("latest_documentation_audit")
        generated_at = utc_now_iso()

        # Group invocations & failures by task_id
        inv_by_task: dict[str, list[dict[str, Any]]] = {}
        for inv in invocations or []:
            tid = str(inv.get("task_id") or "")
            inv_by_task.setdefault(tid, []).append(inv)

        fail_by_task: dict[str, list[dict[str, Any]]] = {}
        for f in failures or []:
            tid = str(f.get("task_id") or "")
            fail_by_task.setdefault(tid, []).append(f)

        diff_tasks = diff_payload.get("tasks", {}) or {}
        exec_tasks = exec_status.get("tasks", {}) or {}
        graph_tasks = graph.tasks if graph and getattr(graph, "tasks", None) else {}

        ordered_tids = list(graph_tasks.keys()) if graph_tasks else list(exec_tasks.keys())
        cards: list[DossierTaskCard] = []

        for tid in ordered_tids:
            g_task = graph_tasks.get(tid)
            e_info = exec_tasks.get(tid, {})
            d_info = diff_tasks.get(tid, {})

            title = (getattr(g_task, "title", None) if g_task else None) or e_info.get("title") or tid
            desc = (getattr(g_task, "description", "") if g_task else "") or ""
            meta = (getattr(g_task, "metadata", None) if g_task else None) or {}
            obj = str(meta.get("objective") or "")
            status = str(e_info.get("status") or (g_task.status.value if g_task else "UNKNOWN"))
            priority = str(e_info.get("priority") or (g_task.priority.value if g_task else "MEDIUM"))
            tier = int(getattr(g_task, "tier", 1) if g_task else 1)
            deps = list(graph.get_dependencies(tid)) if graph else []
            criteria = list(getattr(g_task, "acceptance_criteria", ()) or ()) if g_task else []
            verif_cmds = list(getattr(g_task, "verification_commands", ()) or ()) if g_task else []
            attempt_count = int(e_info.get("attempt_count") or (getattr(g_task, "attempt_count", 0) if g_task else 0))
            max_attempts = int(getattr(g_task, "max_attempts", 3) if g_task else 3)
            repair_attempts = int(meta.get("repair_attempt_count") or 0)

            verif_rec = None
            try:
                verif_rec = conv(svc.repository.get_latest_verification_result(tid))
            except Exception:
                verif_rec = None

            verif_status = str(
                (verif_rec.get("status") if isinstance(verif_rec, dict) else None)
                or e_info.get("verification_status")
                or "NONE"
            )
            verif_passed = bool(verif_rec.get("passed")) if isinstance(verif_rec, dict) else (verif_status == "PASS")
            verif_hash = str(verif_rec.get("evidence_hash") or "") if isinstance(verif_rec, dict) else ""
            cmd_results = (verif_rec.get("command_results") or []) if isinstance(verif_rec, dict) else []
            verif_exit = None
            verif_stdout_parts: list[str] = []
            for cr in cmd_results:
                if verif_exit is None and cr.get("exit_code") is not None:
                    verif_exit = int(cr["exit_code"])
                out_str = (cr.get("stdout") or "") + ("\n" + cr.get("stderr") if cr.get("stderr") else "")
                if out_str.strip():
                    verif_stdout_parts.append(f"$ {cr.get('command', '')}\n{out_str.strip()}")
            verif_stdout = SecretRedactor.redact("\n\n".join(verif_stdout_parts))[:2400]

            # Gather git commit/diff evidence — works for BOTH unmerged worktrees AND integrated commits
            wt_meta = None
            try:
                wt_meta = svc.repository.get_worktree(tid)
            except Exception:
                wt_meta = None

            branch_name = str(d_info.get("branch_name") or (wt_meta.branch_name if wt_meta else "") or e_info.get("worktree_branch") or "")
            commit_sha = str(d_info.get("head_commit_sha") or (wt_meta.head_commit_sha if wt_meta else "") or "")
            changed_files = list(d_info.get("changed_files") or (wt_meta.files_changed if wt_meta else []) or [])
            diff_stat = str(d_info.get("stat") or (wt_meta.diff_summary if wt_meta else "") or "")
            diff_text = str(d_info.get("diff") or "")
            insertions = 0
            deletions = 0

            if diff_text:
                # Compute +/- count from diff text
                for line in diff_text.splitlines():
                    if line.startswith("+") and not line.startswith("+++"):
                        insertions += 1
                    elif line.startswith("-") and not line.startswith("---"):
                        deletions += 1
            elif proj.root_path and os.path.isdir(proj.root_path):
                # Look up integrated commit or task commit in git history
                if not commit_sha:
                    rc, log_sha = _git_cmd(proj.root_path, ["log", "-n", "1", "--format=%H", f"--grep={tid}"])
                    if rc == 0 and log_sha.strip():
                        commit_sha = log_sha.strip().splitlines()[0].strip()
                target_sha = commit_sha
                if target_sha:
                    # If target_sha is a merge commit, inspect diff against first parent (target_sha^1..target_sha)
                    rc_num, num_out = _git_cmd(proj.root_path, ["diff", "--numstat", f"{target_sha}^1", target_sha])
                    if rc_num != 0:
                        rc_num, num_out = _git_cmd(proj.root_path, ["show", "--numstat", "--format=", target_sha])
                    if rc_num == 0 and num_out.strip():
                        cfiles, ins_c, del_c = _parse_numstat(num_out)
                        if cfiles and not changed_files:
                            changed_files = cfiles
                        insertions = ins_c
                        deletions = del_c
                    rc_stat, st_out = _git_cmd(proj.root_path, ["diff", "--stat", f"{target_sha}^1", target_sha])
                    if rc_stat != 0:
                        rc_stat, st_out = _git_cmd(proj.root_path, ["show", "--stat", "--format=", target_sha])
                    if rc_stat == 0 and st_out.strip():
                        diff_stat = st_out.strip()
                    rc_p, p_out = _git_cmd(proj.root_path, ["diff", "--no-ext-diff", f"{target_sha}^1", target_sha])
                    if rc_p != 0:
                        rc_p, p_out = _git_cmd(proj.root_path, ["show", "--no-ext-diff", "--format=", target_sha])
                    if rc_p == 0 and p_out.strip():
                        diff_text = p_out

            diff_excerpt = SecretRedactor.redact_credentials_only(diff_text)[:6000] if diff_text else ""

            t_invs = inv_by_task.get(tid, [])
            t_in = sum(int(i.get("input_tokens") or 0) for i in t_invs)
            t_out = sum(int(i.get("output_tokens") or 0) for i in t_invs)
            t_cost = sum(
                float(i.get("actual_cost_usd") if i.get("actual_cost_usd") is not None else (i.get("estimated_cost_usd") or 0.0))
                for i in t_invs
            )
            t_lat = sum(float(i.get("latency_ms") or 0.0) for i in t_invs)
            last_inv = t_invs[-1] if t_invs else {}
            model_used = str(last_inv.get("model") or "")
            provider_used = str(last_inv.get("provider") or "")

            t_fails = fail_by_task.get(tid, [])
            was_repaired = (
                status in ("COMPLETED", "INTEGRATED", "READY_FOR_INTEGRATION")
                and (len(t_fails) > 0 or attempt_count > 1)
            )

            cards.append(
                DossierTaskCard(
                    task_id=tid,
                    title=title,
                    description=desc,
                    objective=obj,
                    status=status,
                    priority=priority,
                    tier=tier,
                    dependencies=deps,
                    acceptance_criteria=criteria,
                    verification_commands=verif_cmds,
                    attempt_count=attempt_count,
                    max_attempts=max_attempts,
                    repair_attempts=repair_attempts,
                    was_repaired=was_repaired,
                    verification_status=verif_status,
                    verification_passed=verif_passed,
                    verification_exit_code=verif_exit,
                    verification_evidence_hash=verif_hash,
                    verification_stdout=verif_stdout,
                    worktree_branch=branch_name,
                    commit_sha=commit_sha,
                    changed_files=changed_files,
                    insertions=insertions,
                    deletions=deletions,
                    diff_stat=diff_stat,
                    diff_excerpt=diff_excerpt,
                    model_used=model_used,
                    provider_used=provider_used,
                    input_tokens=t_in,
                    output_tokens=t_out,
                    cost_usd=t_cost,
                    latency_ms=t_lat,
                    failures=t_fails,
                    is_required=bool(getattr(g_task, "is_required", True)) if g_task else True,
                    budget_deferred=bool(meta.get("budget_deferred")),
                    deferred_reason=str(meta.get("deferred_reason") or ""),
                    shortfall_usd=float(meta.get("shortfall_usd") or 0.0),
                    shortfall_tokens=int(meta.get("shortfall_tokens") or 0),
                    budget_downgraded=bool(meta.get("budget_downgrade")),
                )
            )

        # Repository aggregate file map & net footprint
        unique_files: dict[str, dict[str, Any]] = {}
        total_ins = 0
        total_del = 0
        for c in cards:
            total_ins += c.insertions
            total_del += c.deletions
            for fp in c.changed_files:
                entry = unique_files.setdefault(fp, {"path": fp, "tasks": [], "status": c.status})
                if c.task_id not in entry["tasks"]:
                    entry["tasks"].append(c.task_id)
                entry["status"] = c.status

        # Aggregate planner metadata
        graph_meta = (getattr(graph, "metadata", None) if graph else None) or {}
        planner_model = str(graph_meta.get("planner_model") or "unknown")
        planner_provider = str(graph_meta.get("planner_provider") or "unknown")
        content_hash = str(getattr(graph, "content_hash", "") if graph else "")

        # Aggregate duration / costs / repair metrics
        total_latency_s = sum(c.latency_ms for c in cards) / 1000.0
        repaired_count = sum(1 for c in cards if c.was_repaired)
        first_pass_count = sum(
            1 for c in cards if c.status in ("COMPLETED", "INTEGRATED", "READY_FOR_INTEGRATION") and not c.was_repaired
        )
        repaired_failures = sum(1 for f in (failures or []) if f.get("remediation_status") == "REPAIRED")
        unresolved_failures = sum(1 for f in (failures or []) if f.get("remediation_status") == "UNRESOLVED")
        deferred_cards = [c for c in cards if c.budget_deferred]
        downgraded_cards = [c for c in cards if c.budget_downgraded]

        tldr_points = self._build_tldr_points(
            proj_name=proj.name,
            summary=summary,
            cards=cards,
            econ=econ,
            unique_files=unique_files,
            total_ins=total_ins,
            total_del=total_del,
            first_pass_count=first_pass_count,
            repaired_count=repaired_count,
            unresolved_failures=unresolved_failures,
            planner_provider=planner_provider,
            planner_model=planner_model,
        )

        diagrams = {
            "dag_mermaid": self._build_dag_mermaid(cards),
            "repair_sequence_mermaid": self._build_repair_sequence_mermaid(cards, failures or []),
            "cost_chart_mermaid": self._build_cost_chart_mermaid(cards),
        }

        checklist = self._build_review_checklist(cards, summary, unresolved_failures, doc_audit)

        dossier: dict[str, Any] = {
            "generated_at": generated_at,
            "project": {
                "id": proj.id,
                "name": proj.name,
                "root_path": proj.root_path,
                "specification": proj.specification,
                "status": summary.get("status"),
                "target_branch": (proj.metadata or {}).get("target_branch", "master"),
                "integration_policy": (proj.metadata or {}).get("integration_policy", "MANUAL_REVIEW"),
                "execution_sandbox": (proj.metadata or {}).get("execution_sandbox", "worktree_local"),
                "execution_strategy": (proj.metadata or {}).get("execution_strategy", "single"),
            },
            "graph": {
                "version": graph_version,
                "status": summary.get("graph_status"),
                "content_hash": content_hash,
                "planner_provider": planner_provider,
                "planner_model": planner_model,
                "planner_source": str(graph_meta.get("planner_source") or "unknown"),
                "summary": str(graph_meta.get("summary") or ""),
                "edges": [{"source": dep, "target": c.task_id} for c in cards for dep in c.dependencies],
            },
            "metrics": {
                "tasks_total": int(summary.get("tasks_total") or len(cards)),
                "tasks_completed": int(summary.get("tasks_completed") or 0),
                "tasks_failed": int(summary.get("tasks_failed") or 0),
                "first_pass_tasks": first_pass_count,
                "self_repaired_tasks": repaired_count,
                "total_attempts": sum(c.attempt_count for c in cards),
                "failures_recorded": len(failures or []),
                "failures_repaired": repaired_failures,
                "failures_unresolved": unresolved_failures,
                "files_touched_count": len(unique_files),
                "insertions": total_ins,
                "deletions": total_del,
                "total_input_tokens": int(econ.get("total_input_tokens") or 0),
                "total_output_tokens": int(econ.get("total_output_tokens") or 0),
                "total_tokens": int(econ.get("total_tokens") or 0),
                "actual_spend_usd": float(econ.get("total_actual_spend_usd") or econ.get("total_estimated_spend_usd") or 0.0),
                "budget_limit_usd": float(econ.get("budget_limit_usd") or 0.0),
                "model_latency_seconds": round(total_latency_s, 2),
                "deferred_tasks_count": len(deferred_cards),
                "downgraded_tasks_count": len(downgraded_cards),
            },
            "deferred_tasks": [
                {
                    "task_id": c.task_id,
                    "title": c.title,
                    "is_required": c.is_required,
                    "shortfall_usd": round(c.shortfall_usd, 6),
                    "shortfall_tokens": c.shortfall_tokens,
                    "reason": c.deferred_reason,
                }
                for c in deferred_cards
            ],
            "tldr_points": tldr_points,
            "diagrams": diagrams,
            "files_inventory": sorted(unique_files.values(), key=lambda x: x["path"]),
            "tasks": [c.to_dict() for c in cards],
            "failures": failures or [],
            "routing_decisions_count": len(routing_history or []),
            "review_checklist": checklist,
            "doc_audit": doc_audit,
        }

        markdown = self.render_markdown(dossier, lifecycle_appendix_md=lifecycle_appendix_md)
        html_doc = self.render_html(dossier)
        dossier["markdown"] = markdown
        dossier["html"] = html_doc
        return dossier

    def _build_tldr_points(
        self,
        *,
        proj_name: str,
        summary: dict[str, Any],
        cards: list[DossierTaskCard],
        econ: dict[str, Any],
        unique_files: dict[str, Any],
        total_ins: int,
        total_del: int,
        first_pass_count: int,
        repaired_count: int,
        unresolved_failures: int,
        planner_provider: str,
        planner_model: str,
    ) -> list[str]:
        status = summary.get("status")
        total = summary.get("tasks_total") or len(cards)
        done = summary.get("tasks_completed") or 0
        spend = float(econ.get("total_actual_spend_usd") or econ.get("total_estimated_spend_usd") or 0.0)
        cap = float(econ.get("budget_limit_usd") or 0.0)
        tokens = int(econ.get("total_tokens") or 0)

        points = [
            f"Run verdict is {status}: {done}/{total} planned tasks reached completion/integration ({first_pass_count} first-pass, {repaired_count} recovered via self-repair).",
            f"Architecture & DAG generated by {planner_provider} ({planner_model}); modified {len(unique_files)} workspace file(s) with +{total_ins} / -{total_del} changed lines.",
            f"Model usage totaled {tokens:,} tokens across {int(econ.get('total_invocations') or 0)} recorded invocation(s) at ${spend:.4f} / ${cap:.2f} budget cap.",
        ]
        deferred_cards = [c for c in cards if c.budget_deferred]
        if deferred_cards:
            total_shortfall = sum(c.shortfall_usd for c in deferred_cards)
            points.append(
                f"Budget-aware pivot deferred {len(deferred_cards)} heavy task(s) without allocating wasted worktrees "
                f"(+${total_shortfall:.4f} additional budget needed to resume)."
            )
        if unresolved_failures > 0:
            points.append(f"Attention required: {unresolved_failures} failure record(s) remain UNRESOLVED and need manual operator inspection before integration.")
        else:
            all_verif_pass = all(c.verification_passed for c in cards) if cards else False
            if all_verif_pass:
                points.append(f"All {len(cards)} task verification gates recorded empirical PASS evidence with zero unresolved failures.")
        return points

    def _build_dag_mermaid(self, cards: list[DossierTaskCard]) -> str:
        lines = ["flowchart LR"]
        for c in cards:
            badge = (
                "INTEGRATED"
                if c.status == "INTEGRATED"
                else "REPAIRED"
                if c.was_repaired
                else c.status
            )
            label = _sanitize_mermaid_label(f"{c.task_id}: {c.title}", 36)
            sub = _sanitize_mermaid_label(f"[{badge} • {c.attempt_count} att]", 28)
            lines.append(f'    {c.task_id}["{label}<br/>{sub}"]')
        for c in cards:
            for dep in c.dependencies:
                lines.append(f"    {dep} --> {c.task_id}")
        lines.extend([
            "    classDef passNode fill:#0d2818,stroke:#22c55e,color:#dcfce7,stroke-width:1.5px;",
            "    classDef repairNode fill:#2b1f09,stroke:#f59e0b,color:#fef3c7,stroke-width:1.5px;",
            "    classDef failNode fill:#2b0d12,stroke:#ef4444,color:#fee2e2,stroke-width:1.5px;",
            "    classDef pendingNode fill:#131722,stroke:#64748b,color:#e2e8f0,stroke-width:1px;",
        ])
        for c in cards:
            if c.status in ("FAILED", "INTEGRATION_CONFLICT"):
                lines.append(f"    class {c.task_id} failNode;")
            elif c.was_repaired:
                lines.append(f"    class {c.task_id} repairNode;")
            elif c.status in ("COMPLETED", "INTEGRATED", "READY_FOR_INTEGRATION"):
                lines.append(f"    class {c.task_id} passNode;")
            else:
                lines.append(f"    class {c.task_id} pendingNode;")
        return "\n".join(lines)

    def _build_repair_sequence_mermaid(self, cards: list[DossierTaskCard], failures: list[dict[str, Any]]) -> str:
        lines = [
            "sequenceDiagram",
            "    autonumber",
            "    participant O as AEO Scheduler",
            "    participant W as Worktree + Runtime",
            "    participant V as VerificationEngine",
        ]
        for c in cards:
            t_fails = [f for f in failures if f.get("task_id") == c.task_id]
            lines.append(f"    O->>W: Dispatch {c.task_id} ({_sanitize_mermaid_label(c.title, 28)})")
            if t_fails:
                for f in t_fails[:4]:
                    diag = f.get("diagnostic") or {}
                    etype = _sanitize_mermaid_label(str(diag.get("error_type") or "Failure"), 24)
                    att = f.get("attempt_number") or 1
                    rem = str(f.get("remediation_status") or "PENDING")
                    lines.append(f"    V-->>O: Attempt {att} FAIL ({etype} -> {rem})")
                if len(t_fails) > 4:
                    lines.append(f"    Note over O,V: ... {len(t_fails) - 4} more repair iteration(s)")
            if c.verification_passed:
                cmd = _sanitize_mermaid_label(c.verification_commands[0] if c.verification_commands else "pytest", 30)
                lines.append(f"    W->>V: {cmd}")
                lines.append(f"    V-->>O: PASS ({c.status})")
            else:
                lines.append(f"    V-->>O: Status {c.status}")
        return "\n".join(lines)

    def _build_cost_chart_mermaid(self, cards: list[DossierTaskCard]) -> str:
        if not cards:
            return 'xychart-beta\n    title "Attempts per Task"\n    x-axis ["None"]\n    bar [0]'
        labels = ", ".join(f'"{c.task_id}"' for c in cards)
        attempts = ", ".join(str(c.attempt_count) for c in cards)
        max_att = max([c.attempt_count for c in cards] + [3])
        return "\n".join([
            "xychart-beta",
            '    title "Execution Attempts per Task"',
            f"    x-axis [{labels}]",
            f'    y-axis "Attempts" 0 --> {max_att + 1}',
            f"    bar [{attempts}]",
        ])

    def _build_review_checklist(
        self,
        cards: list[DossierTaskCard],
        summary: dict[str, Any],
        unresolved_failures: int,
        doc_audit: dict[str, Any] | None,
    ) -> list[dict[str, Any]]:
        all_done = bool(cards) and all(
            c.status in ("COMPLETED", "INTEGRATED", "READY_FOR_INTEGRATION") for c in cards
        )
        all_verified = bool(cards) and all(c.verification_passed for c in cards)
        all_integrated = bool(cards) and all(c.status == "INTEGRATED" for c in cards)
        any_diffs = any(c.changed_files or c.diff_excerpt for c in cards)
        return [
            {
                "id": "all_tasks_verified",
                "label": "All planned tasks executed and passed VerificationEngine",
                "checked": bool(all_done and all_verified),
                "detail": f"{sum(1 for c in cards if c.verification_passed)}/{len(cards)} passed verification",
            },
            {
                "id": "zero_unresolved_failures",
                "label": "No unresolved failure records blocking release",
                "checked": unresolved_failures == 0,
                "detail": f"{unresolved_failures} unresolved",
            },
            {
                "id": "secret_redaction_clean",
                "label": "Credentials and tokens redacted before report export",
                "checked": True,
                "detail": "SecretRedactor applied",
            },
            {
                "id": "diffs_captured",
                "label": "Per-task code diffs & changed file ledger available for review",
                "checked": any_diffs,
                "detail": f"{sum(len(c.changed_files) for c in cards)} file change entries",
            },
            {
                "id": "branch_integration",
                "label": "Task branches integrated onto target branch",
                "checked": all_integrated,
                "detail": "INTEGRATED" if all_integrated else str(summary.get("status") or "PENDING"),
            },
            {
                "id": "doc_audit_run",
                "label": "Documentation drift audit executed",
                "checked": doc_audit is not None,
                "detail": "Audited" if doc_audit is not None else "Not run yet",
            },
        ]

    def render_markdown(self, dossier: dict[str, Any], lifecycle_appendix_md: str = "") -> str:
        proj = dossier["project"]
        g = dossier["graph"]
        m = dossier["metrics"]
        cards = dossier["tasks"]
        diagrams = dossier["diagrams"]
        checklist = dossier["review_checklist"]

        lines: list[str] = [
            f"# AEO Morning Engineering Dossier — {proj['name']}",
            f"> **Project ID:** `{proj['id']}` • **Generated:** `{dossier['generated_at']}` • **Target Branch:** `{proj['target_branch']}` • **Verdict:** `{proj['status']}`",
            "",
            "## 1. Executive Review Summary",
            "",
        ]
        for pt in dossier["tldr_points"]:
            lines.append(f"- {pt}")
        lines.extend([
            "",
            "| Dimension | Measured Value | Notes |",
            "| :--- | :--- | :--- |",
            f"| **Project / Graph Status** | `{proj['status']}` (`v{g['version']} {g['status']}`) | Sandbox: `{proj['execution_sandbox']}` • Policy: `{proj['integration_policy']}` |",
            f"| **Task Delivery** | **{m['tasks_completed']} / {m['tasks_total']}** passed ({m['tasks_failed']} failed) | {m['first_pass_tasks']} first-pass • {m['self_repaired_tasks']} self-repaired |",
            f"| **Failure & Repair Convergence** | {m['failures_recorded']} failures recorded | {m['failures_repaired']} repaired • {m['failures_unresolved']} unresolved |",
            f"| **Code Footprint** | **{m['files_touched_count']}** unique files | `+{m['insertions']}` insertions / `-{m['deletions']}` deletions |",
            f"| **Tokens & Spend** | **{m['total_tokens']:,}** tokens (`{m['total_input_tokens']:,}` in / `{m['total_output_tokens']:,}` out) | **${m['actual_spend_usd']:.4f}** / ${m['budget_limit_usd']:.2f} budget cap |",
            f"| **Planner Engine** | `{g['planner_provider']}` / `{g['planner_model']}` | Source: `{g['planner_source']}` • Graph Hash: `{g['content_hash'][:12] or 'n/a'}` |",
            "",
            "---",
            "",
            "## 2. Visual Architecture, DAG & Repair Flow Diagrams",
            "",
            "### 2.1 Dependency & Execution DAG",
            "```mermaid",
            diagrams["dag_mermaid"],
            "```",
            "",
            "### 2.2 Verification & Self-Repair Convergence Timeline",
            "```mermaid",
            diagrams["repair_sequence_mermaid"],
            "```",
            "",
            "### 2.3 Attempt Count per Task",
            "```mermaid",
            diagrams["cost_chart_mermaid"],
            "```",
            "",
            "---",
            "",
            "## 3. Repository File Change Inventory",
            "",
        ])
        if dossier["files_inventory"]:
            lines.append("| File Path | Touched By Task(s) | Final Task State |")
            lines.append("| :--- | :--- | :--- |")
            for fitem in dossier["files_inventory"]:
                lines.append(f"| `{fitem['path']}` | {', '.join(f'`{t}`' for t in fitem['tasks'])} | `{fitem['status']}` |")
        else:
            lines.append("_No changed repository files recorded._")
        deferred_list = dossier.get("deferred_tasks") or []
        if deferred_list:
            lines.extend([
                "",
                "---",
                "",
                "## Budget-Deferred & Resumable Work",
                "",
                "| Task ID | Title | Type | Shortfall USD | Shortfall Tokens | Reason |",
                "| :--- | :--- | :--- | :--- | :--- | :--- |",
            ])
            for d in deferred_list:
                kind = "Required" if d.get("is_required", True) else "Optional"
                lines.append(
                    f"| `{d['task_id']}` | {d['title']} | `{kind}` | `+${float(d.get('shortfall_usd') or 0):.4f}` | "
                    f"`{int(d.get('shortfall_tokens') or 0):,}` | {d.get('reason') or 'Budget envelope exceeded'} |"
                )
        lines.extend(["", "---", "", "## 4. Per-Task Human Review & Diff Deck", ""])

        for c in cards:
            repair_tag = " *(Self-Repaired)*" if c["was_repaired"] else ""
            verif_badge = "PASS" if c["verification_passed"] else c["verification_status"]
            lines.append(f"### `{c['task_id']}` — {c['title']} (`{c['status']}` • `{verif_badge}`){repair_tag}")
            lines.append("")
            if c["objective"]:
                lines.append(f"- **Objective:** {c['objective']}")
            if c["description"]:
                lines.append(f"- **Specification:** {c['description']}")
            lines.append(
                f"- **Execution & Model:** Priority `{c['priority']}` • Tier `{c['tier']}` • Attempts `{c['attempt_count']}/{c['max_attempts']}` • "
                f"Model `{c['provider_used'] or 'n/a'}/{c['model_used'] or 'n/a'}` • Tokens `{c['input_tokens']:,} in / {c['output_tokens']:,} out` (`${c['cost_usd']:.4f}`)"
            )
            lines.append(
                f"- **Git & Verification:** Branch `{c['worktree_branch'] or 'n/a'}` • Commit `{c['commit_sha'][:10] if c['commit_sha'] else 'n/a'}` • "
                f"Diff `+{c['insertions']} / -{c['deletions']}` • Evidence Hash `{c['verification_evidence_hash'][:12] if c['verification_evidence_hash'] else 'n/a'}`"
            )
            if c["verification_commands"]:
                lines.append(f"- **Verification Command(s):** {', '.join(f'`{cmd}`' for cmd in c['verification_commands'])}")
            if c["changed_files"]:
                lines.append(f"- **Changed Files:** {', '.join(f'`{fp}`' for fp in c['changed_files'])}")
            if c["acceptance_criteria"]:
                lines.append("- **Acceptance Criteria:**")
                for ac in c["acceptance_criteria"]:
                    mark = "x" if c["verification_passed"] else " "
                    lines.append(f"  - [{mark}] {ac}")

            if c["failures"]:
                lines.append("")
                lines.append("<details>")
                lines.append(f"<summary>Failure & Self-Repair Trace ({len(c['failures'])} event(s))</summary>")
                lines.append("")
                for f in c["failures"]:
                    diag = f.get("diagnostic") or {}
                    lines.append(
                        f"- Attempt **{f.get('attempt_number')}** (`{f.get('failure_class')}` → `{f.get('remediation_status')}`): "
                        f"`{diag.get('error_type')}` — {diag.get('error_message')}"
                    )
                lines.append("")
                lines.append("</details>")

            if c["verification_stdout"]:
                lines.append("")
                lines.append("<details>")
                lines.append(f"<summary>Verification Output (Exit Code {c['verification_exit_code']})</summary>")
                lines.append("")
                lines.append("```text")
                lines.append(c["verification_stdout"])
                lines.append("```")
                lines.append("</details>")

            if c["diff_excerpt"]:
                lines.append("")
                lines.append("<details>")
                lines.append(f"<summary>Code Diff ({len(c['changed_files'])} file(s), +{c['insertions']} / -{c['deletions']})</summary>")
                lines.append("")
                lines.append("```diff")
                lines.append(c["diff_excerpt"])
                lines.append("```")
                lines.append("</details>")

            lines.append("")

        lines.extend([
            "---",
            "",
            "## 5. Human Review & Sign-Off Checklist",
            "",
        ])
        for chk in checklist:
            box = "x" if chk["checked"] else " "
            lines.append(f"- [{box}] **{chk['label']}** — `{chk['detail']}`")

        if lifecycle_appendix_md:
            lines.extend(["", "---", "", lifecycle_appendix_md])

        return SecretRedactor.redact_credentials_only("\n".join(lines) + "\n")

    def render_html(self, dossier: dict[str, Any]) -> str:
        """Generates a self-contained offline HTML dossier with inline SVG diagrams & print CSS."""
        proj = dossier["project"]
        m = dossier["metrics"]
        g = dossier["graph"]
        cards = dossier["tasks"]
        dag_svg = self._render_inline_dag_svg(cards)
        bars_svg = self._render_inline_metrics_svg(cards)

        esc = html_lib.escape
        tldr_html = "".join(f"<li>{esc(pt)}</li>" for pt in dossier["tldr_points"])
        files_html = "".join(
            f"<tr><td><code>{esc(f['path'])}</code></td><td>{esc(', '.join(f['tasks']))}</td><td><span class='pill pass'>{esc(f['status'])}</span></td></tr>"
            for f in dossier["files_inventory"]
        ) or "<tr><td colspan='3'>No changed files recorded.</td></tr>"

        checklist_html = "".join(
            f"<label class='chk-row'><input type='checkbox' {'checked' if c['checked'] else ''} /> "
            f"<span><strong>{esc(c['label'])}</strong> <small>({esc(c['detail'])})</small></span></label>"
            for c in dossier["review_checklist"]
        )
        deferred_list = dossier.get("deferred_tasks") or []
        deferred_html = ""
        if deferred_list:
            d_rows = "".join(
                f"<tr><td><code>{esc(str(d['task_id']))}</code></td><td>{esc(str(d['title']))}</td>"
                f"<td><span class='pill warn'>+${float(d.get('shortfall_usd') or 0):.4f}</span></td>"
                f"<td>{int(d.get('shortfall_tokens') or 0):,} tok</td><td>{esc(str(d.get('reason') or ''))}</td></tr>"
                for d in deferred_list
            )
            deferred_html = (
                "<section class='panel' style='border-color:#92400e;'>"
                "<h2 style='color:#fde68a;'>Budget-Deferred &amp; Resumable Work</h2>"
                "<table><thead><tr><th>Task</th><th>Title</th><th>Shortfall USD</th><th>Shortfall Tokens</th><th>Reason</th></tr></thead>"
                f"<tbody>{d_rows}</tbody></table></section>"
            )

        task_cards_html: list[str] = []
        for c in cards:
            tone = "fail" if c["status"] in ("FAILED", "INTEGRATION_CONFLICT") else ("warn" if c["was_repaired"] else "pass")
            file_pills = "".join(f"<span class='file-pill'>{esc(fp)}</span>" for fp in c["changed_files"])
            ac_list = "".join(f"<li>{'[PASS]' if c['verification_passed'] else '[ ]'} {esc(ac)}</li>" for ac in c["acceptance_criteria"])
            diff_block = (
                f"<details><summary>Code Diff (+{c['insertions']} / -{c['deletions']})</summary>"
                f"<pre class='code-box'>{esc(c['diff_excerpt'])}</pre></details>"
                if c["diff_excerpt"] else ""
            )
            stdout_block = (
                f"<details><summary>Verification Output (exit {c['verification_exit_code']})</summary>"
                f"<pre class='code-box'>{esc(c['verification_stdout'])}</pre></details>"
                if c["verification_stdout"] else ""
            )
            fail_block = ""
            if c["failures"]:
                fail_items = "".join(
                    f"<li>Attempt {f.get('attempt_number')} ({esc(str(f.get('remediation_status')))}): "
                    f"<code>{esc(str((f.get('diagnostic') or {}).get('error_type')))}</code> — "
                    f"{esc(str((f.get('diagnostic') or {}).get('error_message')))}</li>"
                    for f in c["failures"]
                )
                fail_block = f"<details><summary>Self-Repair History ({len(c['failures'])})</summary><ul>{fail_items}</ul></details>"

            task_cards_html.append(
                f"""<article class="task-card">
                  <div class="task-head">
                    <div>
                      <span class="mono id-tag">{esc(c['task_id'])}</span>
                      <strong>{esc(c['title'])}</strong>
                      <span class="pill {tone}">{esc(c['status'])}</span>
                      {'<span class="pill warn">Self-Repaired</span>' if c['was_repaired'] else ''}
                    </div>
                    <div class="mono meta-right">Attempts {c['attempt_count']}/{c['max_attempts']} &bull; +{c['insertions']} / -{c['deletions']} &bull; ${c['cost_usd']:.4f}</div>
                  </div>
                  <p class="desc">{esc(c['objective'] or c['description'])}</p>
                  <div class="files-wrap">{file_pills}</div>
                  {f'<ul class="ac-list">{ac_list}</ul>' if ac_list else ''}
                  {fail_block}{stdout_block}{diff_block}
                </article>"""
            )

        raw_json = esc(json.dumps({"project": proj["name"], "metrics": m}, indent=2))
        return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>AEO Morning Dossier — {esc(proj['name'])}</title>
<style>
  :root {{ --bg:#08090d; --card:#10131b; --line:#1f2432; --text:#f4f4f5; --muted:#9ca3af; --pass:#22c55e; --warn:#f59e0b; --fail:#ef4444; --cyan:#38bdf8; }}
  * {{ box-sizing: border-box; }}
  body {{ margin:0; font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; background:var(--bg); color:var(--text); line-height:1.55; padding:28px; }}
  .container {{ max-width: 1280px; margin: 0 auto; display:grid; gap:20px; }}
  .mono {{ font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }}
  .header {{ background:var(--card); border:1px solid var(--line); border-radius:10px; padding:20px; display:flex; justify-content:space-between; flex-wrap:wrap; gap:16px; align-items:center; }}
  .kpis {{ display:grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap:12px; }}
  .kpi {{ background:var(--card); border:1px solid var(--line); border-radius:8px; padding:14px; }}
  .kpi label {{ font-size:11px; color:var(--muted); text-transform:uppercase; letter-spacing:0.06em; display:block; }}
  .kpi .val {{ font-size:20px; font-weight:700; margin-top:4px; }}
  .grid-2 {{ display:grid; grid-template-columns: 1.35fr 1fr; gap:16px; }}
  @media (max-width: 960px) {{ .grid-2 {{ grid-template-columns: 1fr; }} }}
  .panel {{ background:var(--card); border:1px solid var(--line); border-radius:10px; padding:18px; overflow:auto; }}
  h1,h2,h3 {{ margin:0 0 10px 0; }}
  h2 {{ font-size:15px; letter-spacing:0.02em; color:#e5e7eb; border-bottom:1px solid var(--line); padding-bottom:8px; }}
  .pill {{ display:inline-block; padding:2px 8px; border-radius:99px; font-size:11px; font-weight:600; border:1px solid transparent; }}
  .pill.pass {{ background:#0d2818; color:#86efac; border-color:#166534; }}
  .pill.warn {{ background:#2b1f09; color:#fde68a; border-color:#92400e; }}
  .pill.fail {{ background:#2b0d12; color:#fca5a5; border-color:#991b1b; }}
  .file-pill {{ display:inline-block; margin:2px 6px 2px 0; padding:2px 8px; border-radius:5px; font-size:11px; background:#0b0e14; border:1px solid #262c3d; font-family:monospace; color:#cbd5e1; }}
  .task-card {{ background:#0c0f15; border:1px solid var(--line); border-radius:8px; padding:14px; margin-bottom:12px; }}
  .task-head {{ display:flex; justify-content:space-between; flex-wrap:wrap; gap:8px; align-items:center; }}
  .id-tag {{ color:var(--cyan); margin-right:8px; font-weight:600; }}
  .meta-right {{ font-size:12px; color:var(--muted); }}
  .desc {{ margin:8px 0; color:#d1d5db; font-size:13.5px; }}
  .code-box {{ background:#050608; border:1px solid #1b202c; border-radius:6px; padding:12px; font-size:11.5px; overflow:auto; max-height:360px; color:#cbd5e1; white-space:pre-wrap; }}
  table {{ width:100%; border-collapse:collapse; font-size:13px; }}
  th, td {{ text-align:left; padding:8px 10px; border-bottom:1px solid var(--line); }}
  th {{ color:var(--muted); font-size:11px; text-transform:uppercase; }}
  .chk-row {{ display:flex; align-items:center; gap:10px; padding:6px 0; font-size:13px; cursor:pointer; }}
  .btn {{ background:#181d29; color:#f4f4f5; border:1px solid #2d3448; padding:8px 14px; border-radius:6px; cursor:pointer; font-size:12px; font-weight:600; }}
  .btn:hover {{ background:#22293a; }}
  @media print {{ body {{ background:#fff; color:#111; padding:12px; }} .panel,.header,.kpi,.task-card {{ background:#fff; border-color:#ccc; color:#111; }} .no-print {{ display:none; }} }}
</style>
</head>
<body>
<div class="container">
  <header class="header">
    <div>
      <div class="mono" style="font-size:11px;color:var(--cyan);">AEO MORNING ENGINEERING DOSSIER &bull; GRAPH v{g['version']}</div>
      <h1>{esc(proj['name'])} <span class="pill pass">{esc(str(proj['status']))}</span></h1>
      <div class="mono" style="font-size:12px;color:var(--muted);">Project {esc(proj['id'])} &bull; Branch {esc(proj['target_branch'])} &bull; Generated {esc(dossier['generated_at'])}</div>
    </div>
    <button class="btn no-print" onclick="window.print()">Print / Save PDF</button>
  </header>

  <section class="kpis">
    <div class="kpi"><label>Tasks Delivered</label><div class="val">{m['tasks_completed']} / {m['tasks_total']}</div></div>
    <div class="kpi"><label>Self-Repair Recoveries</label><div class="val" style="color:var(--warn);">{m['self_repaired_tasks']} task(s)</div></div>
    <div class="kpi"><label>Code Footprint</label><div class="val">{m['files_touched_count']} files (+{m['insertions']} / -{m['deletions']})</div></div>
    <div class="kpi"><label>Spend vs Cap</label><div class="val">${m['actual_spend_usd']:.4f} / ${m['budget_limit_usd']:.0f}</div></div>
    <div class="kpi"><label>Tokens Consumed</label><div class="val">{m['total_tokens']:,}</div></div>
  </section>

  <section class="panel">
    <h2>Executive Review TL;DR</h2>
    <ul>{tldr_html}</ul>
  </section>

  <section class="grid-2">
    <div class="panel">
      <h2>Execution DAG &amp; Architecture Flow</h2>
      {dag_svg}
    </div>
    <div class="panel">
      <h2>Attempts &amp; Token Spend per Task</h2>
      {bars_svg}
    </div>
  </section>

  <section class="panel">
    <h2>Repository Changed Files Ledger</h2>
    <table><thead><tr><th>File</th><th>Tasks</th><th>Status</th></tr></thead><tbody>{files_html}</tbody></table>
  </section>

  {deferred_html}

  <section class="grid-2">
    <div class="panel">
      <h2>Human Review &amp; Diff Deck</h2>
      {''.join(task_cards_html)}
    </div>
    <div class="panel">
      <h2>Human Sign-Off Checklist</h2>
      {checklist_html}
      <details style="margin-top:16px;"><summary>Snapshot Metadata JSON</summary><pre class="code-box">{raw_json}</pre></details>
    </div>
  </section>
</div>
</body>
</html>"""

    def _render_inline_dag_svg(self, cards: list[dict[str, Any]]) -> str:
        if not cards:
            return '<svg viewBox="0 0 400 80" width="100%"><text x="20" y="45" fill="#9ca3af">No DAG tasks</text></svg>'
        cols = max(1, len(cards))
        node_w, node_h, gap_x = 172, 68, 42
        width = max(560, cols * (node_w + gap_x) + 40)
        height = 140
        pos: dict[str, tuple[int, int]] = {}
        parts = [
            f'<svg viewBox="0 0 {width} {height}" width="100%" style="min-height:140px;" xmlns="http://www.w3.org/2000/svg">',
            '<defs><marker id="arr" markerWidth="8" markerHeight="8" refX="7" refY="3" orient="auto"><path d="M0,0 L0,6 L8,3 z" fill="#475569"/></marker></defs>',
        ]
        for idx, c in enumerate(cards):
            x = 20 + idx * (node_w + gap_x)
            y = 36
            pos[c["task_id"]] = (x, y)
        for c in cards:
            x2, y2 = pos[c["task_id"]]
            for dep in c["dependencies"]:
                if dep in pos:
                    x1, y1 = pos[dep]
                    parts.append(
                        f'<line x1="{x1 + node_w}" y1="{y1 + node_h // 2}" x2="{x2 - 4}" y2="{y2 + node_h // 2}" '
                        f'stroke="#64748b" stroke-width="2" marker-end="url(#arr)" />'
                    )
        for c in cards:
            x, y = pos[c["task_id"]]
            stroke = "#ef4444" if c["status"] in ("FAILED", "INTEGRATION_CONFLICT") else ("#f59e0b" if c["was_repaired"] else "#22c55e")
            fill = "#1e1215" if stroke == "#ef4444" else ("#1f1709" if stroke == "#f59e0b" else "#0c1f15")
            title_txt = html_lib.escape((c["title"] or c["task_id"])[:22])
            badge = f"{c['attempt_count']} att" + (" • repaired" if c["was_repaired"] else "")
            parts.append(
                f'<rect x="{x}" y="{y}" width="{node_w}" height="{node_h}" rx="8" fill="{fill}" stroke="{stroke}" stroke-width="1.6"/>'
                f'<text x="{x + 10}" y="{y + 20}" fill="#38bdf8" font-family="monospace" font-size="11" font-weight="700">{html_lib.escape(c["task_id"])}</text>'
                f'<text x="{x + 10}" y="{y + 39}" fill="#f4f4f5" font-family="sans-serif" font-size="12" font-weight="600">{title_txt}</text>'
                f'<text x="{x + 10}" y="{y + 56}" fill="#9ca3af" font-family="monospace" font-size="10">{html_lib.escape(badge)}</text>'
            )
        parts.append("</svg>")
        return "\n".join(parts)

    def _render_inline_metrics_svg(self, cards: list[dict[str, Any]]) -> str:
        if not cards:
            return '<svg viewBox="0 0 360 80" width="100%"><text x="20" y="45" fill="#9ca3af">No metrics</text></svg>'
        max_att = max([int(c["attempt_count"]) for c in cards] + [1])
        width = max(360, len(cards) * 76 + 40)
        height = 150
        parts = [f'<svg viewBox="0 0 {width} {height}" width="100%" style="min-height:150px;" xmlns="http://www.w3.org/2000/svg">']
        base_y = 112
        chart_h = 80
        for idx, c in enumerate(cards):
            x = 26 + idx * 72
            att = int(c["attempt_count"])
            bh = max(6, int((att / max_att) * chart_h))
            fill = "#f59e0b" if c["was_repaired"] else ("#ef4444" if c["status"] == "FAILED" else "#38bdf8")
            parts.append(
                f'<rect x="{x}" y="{base_y - bh}" width="36" height="{bh}" rx="4" fill="{fill}" />'
                f'<text x="{x + 18}" y="{base_y - bh - 5}" text-anchor="middle" fill="#e5e7eb" font-family="monospace" font-size="10">{att}x</text>'
                f'<text x="{x + 18}" y="{base_y + 15}" text-anchor="middle" fill="#9ca3af" font-family="monospace" font-size="10">{html_lib.escape(c["task_id"].replace("TASK-", "T"))}</text>'
                f'<text x="{x + 18}" y="{base_y + 28}" text-anchor="middle" fill="#6b7280" font-family="monospace" font-size="9">${c["cost_usd"]:.3f}</text>'
            )
        parts.append("</svg>")
        return "\n".join(parts)
