"""Signed Stripe Webhook Ingestion & Metered Billing Sync Adapter."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
from typing import Any, Callable, Dict

from src.diagnostics.redaction import SecretRedactor
from src.tasks.models import utc_now_iso


class StripeSignatureError(PermissionError):
    """Raised when Stripe-Signature fails HMAC-SHA256 verification."""


def verify_stripe_webhook_signature(
    payload_bytes: bytes,
    signature_header: str | None,
    webhook_secret: str | None = None,
    *,
    tolerance_seconds: int = 300,
) -> None:
    """Verifies Stripe `Stripe-Signature: t=<epoch>,v1=<hex>` HMAC-SHA256 digest."""
    secret = (webhook_secret or os.environ.get("AEO_STRIPE_WEBHOOK_SECRET", "")).strip()
    if not secret:
        raise StripeSignatureError("AEO_STRIPE_WEBHOOK_SECRET is not configured.")
    if not signature_header:
        raise StripeSignatureError("Missing Stripe-Signature header.")

    timestamp: str | None = None
    v1_signatures: list[str] = []
    for part in signature_header.split(","):
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        key = k.strip()
        val = v.strip()
        if key == "t":
            timestamp = val
        elif key == "v1":
            v1_signatures.append(val.lower())

    if not timestamp or not v1_signatures:
        raise StripeSignatureError("Malformed Stripe-Signature header; missing t or v1.")

    if tolerance_seconds > 0:
        try:
            ts_int = int(timestamp)
        except ValueError as err:
            raise StripeSignatureError("Invalid timestamp in Stripe-Signature header.") from err
        if abs(time.time() - ts_int) > tolerance_seconds:
            raise StripeSignatureError("Stripe webhook timestamp outside replay tolerance.")

    signed_payload = f"{timestamp}.".encode("utf-8") + payload_bytes
    expected = hmac.new(secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest().lower()
    if not any(hmac.compare_digest(sig, expected) for sig in v1_signatures):
        raise StripeSignatureError("Stripe webhook signature mismatch.")


class StripeBillingAdapter:
    """Bridges organization metered spend telemetry with signed Stripe billing webhooks."""

    def __init__(
        self,
        service_factory: Callable[[], Any],
        webhook_secret: str | None = None,
    ) -> None:
        self.service_factory = service_factory
        self.webhook_secret = webhook_secret

    def build_usage_sync_payload(
        self,
        org_id: str,
        *,
        month: str | None = None,
        actor_user_id: str = "system-billing",
    ) -> Dict[str, Any]:
        """Builds a metered usage summary + deterministic digest for Stripe billing sync."""
        svc = self.service_factory()
        org = svc.repository.get_organization(org_id)
        if not org:
            raise ValueError(f"Organization '{org_id}' not found.")

        total_spend = float(svc.repository.get_org_monthly_spend(org_id, month_prefix=month))
        limit_usd = float(org.get("monthly_spend_limit_usd") or 0.0)
        projects = svc.repository.list_projects(org_id=org_id)
        utilization_pct = round((total_spend / limit_usd) * 100.0, 2) if limit_usd > 0 else 0.0

        summary = {
            "org_id": org_id,
            "org_name": org["name"],
            "slug": org["slug"],
            "projects_count": len(projects),
            "monthly_spend_usd": round(total_spend, 6),
            "monthly_spend_limit_usd": round(limit_usd, 2),
            "utilization_pct": utilization_pct,
            "over_budget": bool(limit_usd > 0 and total_spend > limit_usd),
            "synced_at": utc_now_iso(),
        }
        canonical = json.dumps(summary, sort_keys=True).encode("utf-8")
        secret = (self.webhook_secret or os.environ.get("AEO_STRIPE_WEBHOOK_SECRET", "")).strip()
        signature_mode = "hmac-sha256" if secret else "unsigned-local"
        digest = (
            hmac.new(secret.encode("utf-8"), canonical, hashlib.sha256).hexdigest()
            if secret
            else hashlib.sha256(canonical).hexdigest()
        )
        svc.repository.record_audit_log(
            org_id=org_id,
            actor_user_id=actor_user_id,
            action="billing.usage_synced",
            target_type="organization",
            target_id=org_id,
            payload={
                "monthly_spend_usd": summary["monthly_spend_usd"],
                "monthly_spend_limit_usd": summary["monthly_spend_limit_usd"],
                "signature_mode": signature_mode,
            },
        )
        return {
            "ok": True,
            "signature_mode": signature_mode,
            "payload_sha256": digest,
            "usage": summary,
        }

    def handle_webhook(
        self,
        payload_bytes: bytes,
        signature_header: str | None,
    ) -> Dict[str, Any]:
        """Verifies and processes a Stripe billing webhook event into org budgets & SIEM audit logs."""
        verify_stripe_webhook_signature(payload_bytes, signature_header, self.webhook_secret)
        event = json.loads(payload_bytes.decode("utf-8"))
        event_id = str(event.get("id") or "")
        event_type = str(event.get("type") or "unknown")
        data_obj = ((event.get("data") or {}).get("object")) or {}
        metadata = data_obj.get("metadata") or {}
        org_id = str(metadata.get("org_id") or data_obj.get("client_reference_id") or "").strip()

        svc = self.service_factory()
        budget_updated = False
        new_limit: float | None = None

        if org_id:
            org = svc.repository.get_organization(org_id)
            if org and "monthly_spend_limit_usd" in metadata:
                try:
                    new_limit = float(metadata["monthly_spend_limit_usd"])
                    if new_limit >= 0.0:
                        svc.repository.set_org_monthly_spend_limit(org_id, new_limit)
                        budget_updated = True
                except (TypeError, ValueError):
                    new_limit = None
            svc.repository.record_audit_log(
                org_id=org_id,
                actor_user_id="stripe-webhook",
                action=f"billing.stripe.{event_type}",
                target_type="organization",
                target_id=org_id,
                payload={
                    "event_id": event_id,
                    "budget_updated": budget_updated,
                    "new_monthly_limit_usd": new_limit,
                    "status": SecretRedactor.redact(str(data_obj.get("status") or "")),
                },
            )

        return {
            "accepted": True,
            "event_id": event_id,
            "event_type": event_type,
            "org_id": org_id or None,
            "budget_updated": budget_updated,
            "monthly_spend_limit_usd": new_limit,
        }
