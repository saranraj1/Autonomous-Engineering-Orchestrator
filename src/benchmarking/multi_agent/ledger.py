"""Append-only inter-agent communication ledger with secret redaction and hard turn limits."""

from __future__ import annotations
import uuid
from typing import Any
from src.benchmarking.multi_agent.models import (
    AgentRole,
    Condition,
    MessageLedgerEntry,
    compute_sha256,
    utc_now_iso,
)
from src.diagnostics.redaction import SecretRedactor

MAX_INTER_AGENT_EXCHANGES = 5


class MessageLimitExceededError(RuntimeError):
    """Raised when an inter-agent message attempt exceeds the non-bypassable 5-message hard ceiling."""


class InterAgentMessageLedger:
    """Authoritative append-only ledger for all communication between specialized agents."""

    def __init__(self, task_id: str, condition: Condition, max_exchanges: int = MAX_INTER_AGENT_EXCHANGES) -> None:
        self.task_id = task_id
        self.condition = condition
        self.max_exchanges = max_exchanges
        self._entries: list[MessageLedgerEntry] = []
        self._rejected_exchange_attempts: int = 0

    @property
    def exchange_count(self) -> int:
        """Returns the number of successfully recorded message exchanges."""
        return len(self._entries)

    @property
    def rejected_exchange_attempts(self) -> int:
        """Returns the count of rejected message attempts exceeding the ceiling."""
        return self._rejected_exchange_attempts

    def get_entries(self) -> list[MessageLedgerEntry]:
        """Returns a copy of all recorded ledger entries."""
        return list(self._entries)

    def record_message(
        self,
        sender_role: AgentRole,
        receiver_role: AgentRole,
        payload_type: str,
        payload_content: str,
        token_count: int = 0,
        parent_message_id: str | None = None,
    ) -> MessageLedgerEntry:
        """Records an inter-agent message into the append-only ledger.
        
        Enforces:
        1. Hard ceiling: 5 messages max per task.
        2. Automatic secret redaction.
        3. Cryptographic SHA-256 hashing of payload.
        """
        # Enforce non-bypassable hard ceiling
        if len(self._entries) >= self.max_exchanges:
            self._rejected_exchange_attempts += 1
            raise MessageLimitExceededError(
                f"Task '{self.task_id}' exceeded the non-bypassable hard limit of {self.max_exchanges} "
                f"inter-agent message exchanges (attempted exchange #{len(self._entries) + 1} "
                f"from {sender_role.value} to {receiver_role.value})."
            )

        # 1. Apply deterministic secret redaction
        redacted_payload = SecretRedactor.redact(payload_content)
        redaction_applied = redacted_payload != payload_content

        # 2. Compute cryptographic payload hash
        content_hash = compute_sha256(redacted_payload)

        # 3. Create immutable ledger entry
        entry = MessageLedgerEntry(
            message_id=f"msg-{uuid.uuid4().hex[:8]}",
            task_id=self.task_id,
            condition=self.condition,
            sender_role=sender_role,
            receiver_role=receiver_role,
            timestamp=utc_now_iso(),
            payload_type=payload_type,
            token_count=token_count,
            content_sha256=content_hash,
            redaction_applied=redaction_applied,
            parent_message_id=parent_message_id,
        )

        self._entries.append(entry)
        return entry
