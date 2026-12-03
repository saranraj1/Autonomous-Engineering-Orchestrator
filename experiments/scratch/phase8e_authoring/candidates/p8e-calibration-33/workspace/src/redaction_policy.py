"""Redaction policies matching sensitive tokens and dictionary keys."""

import re

class RedactionError(Exception):
    pass

class InvalidPatternError(RedactionError):
    pass

class RedactionPolicy:
    def __init__(self, sensitive_keys: list[str] | None = None, patterns: list[str] | None = None):
        self.sensitive_keys = sensitive_keys or ["password", "token", "secret", "api_key"]
        self.patterns = patterns or []

    def redact_string(self, text: str) -> str:
        # Defect: does not apply regex patterns
        return text

    def should_redact_key(self, key: str) -> bool:
        # Defect: exact case-sensitive match only
        return key in self.sensitive_keys
