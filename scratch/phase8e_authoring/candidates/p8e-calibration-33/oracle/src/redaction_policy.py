"""Redaction policies matching sensitive tokens and dictionary keys."""

import re

class RedactionError(Exception):
    pass

class InvalidPatternError(RedactionError):
    pass

class RedactionPolicy:
    def __init__(self, sensitive_keys: list[str] | None = None, patterns: list[str] | None = None):
        self.sensitive_keys = set(k.lower() for k in (sensitive_keys or ["password", "token", "secret", "api_key", "ssn"]))
        self.patterns: list[re.Pattern] = []
        for p in (patterns or [r"bearer\s+[A-Za-z0-9\-_\.]+", r"\d{3}-\d{2}-\d{4}"]):
            try:
                self.patterns.append(re.compile(p, re.IGNORECASE))
            except re.error as e:
                raise InvalidPatternError(f"Malformed regex pattern {p}: {e}")

    def redact_string(self, text: str) -> str:
        res = text
        for p in self.patterns:
            res = p.sub("[REDACTED]", res)
        return res

    def should_redact_key(self, key: str) -> bool:
        return key.lower() in self.sensitive_keys
