"""Signed GitHub Webhook Ingestion Handler (`/api/webhooks/github`)."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
from typing import Any, Callable, Dict, Optional

from src.diagnostics.redaction import SecretRedactor

logger = logging.getLogger(__name__)

TRUSTED_AUTHOR_ASSOCIATIONS = {"OWNER", "MEMBER", "COLLABORATOR"}


class WebhookSignatureError(PermissionError):
    """Raised when X-Hub-Signature-256 fails HMAC-SHA256 verification."""


class WebhookReplayError(ValueError):
    """Raised when a webhook delivery ID is missing or already processed."""


class WebhookAuthorizationError(PermissionError):
    """Raised when the GitHub actor lacks repository maintainer association."""


def verify_github_webhook_signature(
    payload_bytes: bytes,
    signature_header: str | None,
    webhook_secret: str | None = None,
) -> None:
    """Strictly verifies GitHub `X-Hub-Signature-256: sha256=<hex>` HMAC digest."""
    secret = (webhook_secret or os.environ.get("AEO_GITHUB_WEBHOOK_SECRET", "")).strip()
    if not secret:
        raise WebhookSignatureError("AEO_GITHUB_WEBHOOK_SECRET is not configured.")
    if not signature_header or not signature_header.startswith("sha256="):
        raise WebhookSignatureError("Missing or malformed X-Hub-Signature-256 header.")
    provided_sig = signature_header[len("sha256="):].strip().lower()
    expected_sig = hmac.new(secret.encode("utf-8"), payload_bytes, hashlib.sha256).hexdigest().lower()
    if not hmac.compare_digest(provided_sig, expected_sig):
        raise WebhookSignatureError("GitHub webhook signature mismatch.")


class GitHubWebhookHandler:
    """Dispatches verified GitHub issue/PR/review webhook events into AEO project actions."""

    def __init__(
        self,
        service_factory: Callable[[], Any],
        webhook_secret: str | None = None,
    ) -> None:
        self.service_factory = service_factory
        self.webhook_secret = webhook_secret

    def handle_event(
        self,
        *,
        event_type: str,
        payload_bytes: bytes,
        signature_header: str | None,
        delivery_id: str | None = None,
    ) -> Dict[str, Any]:
        verify_github_webhook_signature(payload_bytes, signature_header, self.webhook_secret)
        clean_delivery = (delivery_id or "").strip()
        if not clean_delivery:
            raise WebhookReplayError("Missing X-GitHub-Delivery header.")

        payload = json.loads(payload_bytes.decode("utf-8"))
        repo_full_name = str(((payload.get("repository") or {}).get("full_name")) or "")
        action = str(payload.get("action") or "")

        service = self.service_factory()
        if hasattr(service.repository, "record_webhook_delivery"):
            if not service.repository.record_webhook_delivery(clean_delivery, source="github"):
                raise WebhookReplayError(f"Duplicate webhook delivery rejected: '{clean_delivery}'.")
        matched_project = self._match_project_for_repo(service, repo_full_name)

        if event_type == "issue_comment" and action == "created":
            comment = payload.get("comment") or {}
            assoc = str(comment.get("author_association") or "").strip().upper()
            comment_body = str(comment.get("body") or "").strip()
            issue_num = (payload.get("issue") or {}).get("number")
            if comment_body.startswith("/aeo plan"):
                if assoc not in TRUSTED_AUTHOR_ASSOCIATIONS:
                    raise WebhookAuthorizationError(
                        f"Commenter author_association '{assoc or 'NONE'}' is not authorized for /aeo commands."
                    )
                spec = comment_body[len("/aeo plan"):].strip() or str((payload.get("issue") or {}).get("title") or "GitHub Comment Plan")
                result_data: dict[str, Any] = {
                    "accepted": True,
                    "trigger": "issue_comment:/aeo plan",
                    "issue_number": issue_num,
                    "repo": repo_full_name,
                    "spec_preview": SecretRedactor.redact(spec[:120]),
                }
                if matched_project:
                    service.generate_plan(matched_project.id)
                    result_data["project_id"] = matched_project.id
                    result_data["plan_generated"] = True
                self._audit_webhook(service, matched_project, "webhook.issue_comment.plan", result_data, clean_delivery)
                return result_data

        if event_type == "issues" and action == "labeled":
            label_name = str(((payload.get("label") or {}).get("name")) or "").lower()
            if label_name == "aeo-auto":
                issue_title = str((payload.get("issue") or {}).get("title") or "")
                issue_num = (payload.get("issue") or {}).get("number")
                result_data = {
                    "accepted": True,
                    "trigger": "issues:labeled:aeo-auto",
                    "issue_number": issue_num,
                    "issue_title": SecretRedactor.redact(issue_title),
                    "repo": repo_full_name,
                    "project_id": matched_project.id if matched_project else None,
                }
                if matched_project:
                    service.generate_plan(matched_project.id)
                    result_data["plan_generated"] = True
                self._audit_webhook(service, matched_project, "webhook.issues.aeo_auto", result_data, delivery_id)
                return result_data

        if event_type == "pull_request_review" and action == "submitted":
            review_obj = payload.get("review") or {}
            assoc = str(review_obj.get("author_association") or "").strip().upper()
            review_state = str(review_obj.get("state") or "").lower()
            pr_number = (payload.get("pull_request") or {}).get("number")
            reviewer = str(((review_obj.get("user") or {}).get("login")) or "github-reviewer")
            if review_state == "approved" and assoc not in TRUSTED_AUTHOR_ASSOCIATIONS:
                raise WebhookAuthorizationError(
                    f"Reviewer author_association '{assoc or 'NONE'}' is not authorized to approve plans."
                )
            result_data = {
                "accepted": True,
                "trigger": f"pull_request_review:{review_state}",
                "pr_number": pr_number,
                "reviewer": reviewer,
                "repo": repo_full_name,
                "project_id": matched_project.id if matched_project else None,
            }
            if matched_project and review_state == "approved":
                pres = service.get_plan_review(matched_project.id)
                service.approve_plan(
                    matched_project.id,
                    version=pres.graph_version,
                    expected_content_hash=pres.content_hash,
                    notes=f"Approved via GitHub PR #{pr_number} review by {reviewer}",
                )
                result_data["plan_approved"] = True
            self._audit_webhook(service, matched_project, "webhook.pr_review.submitted", result_data, clean_delivery)
            return result_data

        return {
            "accepted": True,
            "ignored": True,
            "event_type": event_type,
            "action": action,
            "repo": repo_full_name,
        }

    def _match_project_for_repo(self, service: Any, repo_full_name: str) -> Any | None:
        if not repo_full_name:
            return None
        norm_repo = repo_full_name.strip().lower().replace("\\", "/")
        repo_leaf = norm_repo.rsplit("/", 1)[-1]
        for proj in service.repository.list_projects():
            meta = proj.metadata or {}
            if str(meta.get("github_repo") or "").strip().lower() == norm_repo:
                return proj
            root_norm = (proj.root_path or "").replace("\\", "/").rstrip("/").lower()
            if root_norm.endswith(f"/{norm_repo}") or root_norm.endswith(f"/{repo_leaf}"):
                return proj
        return None

    def _audit_webhook(
        self,
        service: Any,
        project: Any | None,
        action: str,
        payload: dict[str, Any],
        delivery_id: str | None,
    ) -> None:
        org_id = (project.org_id if project and project.org_id else "org-default")
        try:
            service.repository.record_audit_log(
                org_id=org_id,
                actor_user_id="github-webhook",
                action=action,
                target_type="project" if project else "repository",
                target_id=project.id if project else payload.get("repo", ""),
                payload={"delivery_id": delivery_id, **payload},
            )
        except Exception as exc:
            logger.warning("Failed to record webhook audit event %s: %s", action, exc)
