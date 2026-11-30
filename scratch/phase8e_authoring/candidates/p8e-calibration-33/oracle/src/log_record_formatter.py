"""Log record formatter outputting structured JSON with recursive redaction."""

import json
from typing import Any
from src.redaction_policy import RedactionPolicy

class LogRecordFormatter:
    def __init__(self, policy: RedactionPolicy):
        self.policy = policy

    def _sanitize(self, val: Any) -> Any:
        if isinstance(val, dict):
            res = {}
            for k, v in val.items():
                if self.policy.should_redact_key(str(k)):
                    res[k] = "[REDACTED]"
                else:
                    res[k] = self._sanitize(v)
            return res
        elif isinstance(val, list):
            return [self._sanitize(item) for item in val]
        elif isinstance(val, str):
            return self.policy.redact_string(val)
        return val

    def format_record(self, level: str, message: str, context: dict | None = None) -> str:
        clean_msg = self.policy.redact_string(message)
        clean_ctx = self._sanitize(context or {})
        envelope = {
            "level": level,
            "message": clean_msg,
            "context": clean_ctx,
        }
        return json.dumps(envelope, sort_keys=True)
