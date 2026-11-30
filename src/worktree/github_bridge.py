"""Local-first GitHub `gh` CLI bridge for issue intake and explicit opt-in PR creation."""

from __future__ import annotations

from dataclasses import dataclass
import json
import shutil
import subprocess
from typing import Any

from src.diagnostics.redaction import SecretRedactor
from src.policies.confinement import get_sanitized_git_env


@dataclass
class GitHubCLIStatus:
    gh_installed: bool
    authenticated: bool
    account: str = ""
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "gh_installed": self.gh_installed,
            "authenticated": self.authenticated,
            "account": self.account,
            "detail": self.detail,
        }


class GitHubBridge:
    """Thin wrapper around the user's installed `gh` CLI (never stores tokens or auto-pushes)."""

    @staticmethod
    def check_status(timeout_seconds: float = 5.0) -> GitHubCLIStatus:
        gh_bin = shutil.which("gh")
        if not gh_bin:
            return GitHubCLIStatus(
                gh_installed=False,
                authenticated=False,
                detail="GitHub CLI (`gh`) not found in PATH.",
            )
        try:
            proc = subprocess.run(
                [gh_bin, "auth", "status"],
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                check=False,
            )
            combined = SecretRedactor.redact((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
            if proc.returncode == 0:
                account = ""
                for line in combined.splitlines():
                    if "account" in line.lower():
                        account = line.strip()
                        break
                return GitHubCLIStatus(
                    gh_installed=True,
                    authenticated=True,
                    account=account,
                    detail="gh authenticated.",
                )
            return GitHubCLIStatus(
                gh_installed=True,
                authenticated=False,
                detail=combined or "gh is installed but not authenticated (`gh auth login`).",
            )
        except Exception as err:
            return GitHubCLIStatus(
                gh_installed=True,
                authenticated=False,
                detail=SecretRedactor.redact(str(err)),
            )

    @staticmethod
    def fetch_issue(
        issue_ref: str,
        repo_path: str | None = None,
        timeout_seconds: float = 12.0,
    ) -> dict[str, Any]:
        """Fetches a GitHub issue (`123`, `#123`, or URL) via `gh issue view --json`."""
        gh_bin = shutil.which("gh")
        if not gh_bin:
            raise RuntimeError("GitHub CLI (`gh`) is not installed.")
        clean_ref = str(issue_ref or "").strip().lstrip("#")
        if not clean_ref:
            raise ValueError("Issue reference cannot be empty.")

        cmd = [
            gh_bin,
            "issue",
            "view",
            clean_ref,
            "--json",
            "number,title,body,url,labels",
        ]
        proc = subprocess.run(
            cmd,
            cwd=repo_path or None,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
        if proc.returncode != 0:
            err = SecretRedactor.redact((proc.stderr or proc.stdout or "").strip())
            raise RuntimeError(f"gh issue view failed: {err}")

        data = json.loads(proc.stdout)
        number = data.get("number", clean_ref)
        title = SecretRedactor.redact(str(data.get("title", "")).strip())
        body = SecretRedactor.redact(str(data.get("body", "")).strip())
        url = str(data.get("url", "")).strip()
        labels = [
            str(lbl.get("name", ""))
            for lbl in (data.get("labels") or [])
            if isinstance(lbl, dict) and lbl.get("name")
        ]
        spec_lines = [
            f"# GitHub Issue #{number}: {title}",
            "",
            f"Source: {url}" if url else "",
            f"Labels: {', '.join(labels)}" if labels else "",
            "",
            "## Problem Statement & Acceptance Criteria",
            body or "(No issue description provided.)",
        ]
        specification = "\n".join(line for line in spec_lines if line is not None).strip()
        return {
            "number": number,
            "title": title,
            "body": body,
            "url": url,
            "labels": labels,
            "suggested_project_name": f"gh-{number}-{title[:48].lower().replace(' ', '-')}",
            "specification": specification,
        }

    @staticmethod
    def push_branch_and_create_pr(
        repo_path: str,
        branch_name: str,
        target_branch: str,
        title: str,
        body: str,
        draft: bool = False,
        timeout_seconds: float = 30.0,
    ) -> dict[str, Any]:
        """Explicit operator opt-in only: pushes verified branch and opens a GitHub PR via `gh`."""
        gh_bin = shutil.which("gh")
        if not gh_bin:
            raise RuntimeError("GitHub CLI (`gh`) is not installed.")
        if not branch_name or not branch_name.strip():
            raise ValueError("Worktree branch name is required to open a PR.")
        if not target_branch or not target_branch.strip():
            raise ValueError("Target base branch is required.")

        git_env = get_sanitized_git_env()
        push_proc = subprocess.run(
            ["git", "push", "-u", "origin", branch_name],
            cwd=repo_path,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
            env=git_env,
        )
        if push_proc.returncode != 0:
            err = SecretRedactor.redact((push_proc.stderr or push_proc.stdout or "").strip())
            raise RuntimeError(f"git push origin {branch_name} failed: {err}")

        pr_cmd = [
            gh_bin,
            "pr",
            "create",
            "--base",
            target_branch,
            "--head",
            branch_name,
            "--title",
            title,
            "--body",
            SecretRedactor.redact(body),
        ]
        if draft:
            pr_cmd.append("--draft")

        pr_proc = subprocess.run(
            pr_cmd,
            cwd=repo_path,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
        if pr_proc.returncode != 0:
            err = SecretRedactor.redact((pr_proc.stderr or pr_proc.stdout or "").strip())
            raise RuntimeError(f"gh pr create failed: {err}")

        pr_url = SecretRedactor.redact((pr_proc.stdout or "").strip().splitlines()[-1] if pr_proc.stdout else "")
        return {
            "ok": True,
            "branch": branch_name,
            "base": target_branch,
            "pr_url": pr_url,
            "draft": draft,
        }
