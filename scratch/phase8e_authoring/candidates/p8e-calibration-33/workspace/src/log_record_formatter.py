"""Log record formatter outputting structured JSON with recursive redaction."""

import json
from src.redaction_policy import RedactionPolicy

class LogRecordFormatter:
    def __init__(self, policy: RedactionPolicy):
        self.policy = policy

    def format_record(self, level: str, message: str, context: dict | None = None) -> str:
        # Defect: only redacts top-level context keys, ignores nested structures and strings
        ctx = context.copy() if context else {}
        for k in list(ctx.keys()):
            if self.policy.should_redact_key(k):
                ctx[k] = "[REDACTED]"
        envelope = {"level": level, "message": message, "context": ctx}
        return json.dumps(envelope)
