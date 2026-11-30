"""Secret redaction and sanitization engine for diagnostic outputs and prompts."""

import re
from typing import Any

# High-confidence credential patterns safe to strip even inside generated source code
CREDENTIAL_PATTERNS = [
    # API Keys & Tokens
    (re.compile(r"(AIza[0-9A-Za-z_\-]{25,})", re.IGNORECASE), "[REDACTED_API_KEY]"),
    (re.compile(r"(sk-[0-9A-Za-z_\-]{20,})", re.IGNORECASE), "[REDACTED_API_KEY]"),
    (re.compile(r"(ghp_[0-9A-Za-z]{30,})", re.IGNORECASE), "[REDACTED_GITHUB_TOKEN]"),
    (re.compile(r"(AKIA[0-9A-Z]{16,})", re.IGNORECASE), "[REDACTED_AWS_KEY]"),
    (re.compile(r"Bearer\s+([A-Za-z0-9\-\._~\+\/]+=*)", re.IGNORECASE), "Bearer [REDACTED_TOKEN]"),
    # Database and Service URI credentials (e.g. postgres://user:password@host)
    (re.compile(r"(?i)([a-z]+://[^:]+:)([^@\s/]+)(@)"), r"\1[REDACTED_PASSWORD]\3"),
    # Private Key blocks
    (re.compile(r"-----BEGIN [A-Za-z0-9_ ]+PRIVATE KEY-----[\s\S]+?-----END [A-Za-z0-9_ ]+PRIVATE KEY-----"), "[REDACTED_PRIVATE_KEY]"),
]

# Additional heuristic patterns for logs and diagnostics (avoids matching code annotations/expressions)
SECRET_PATTERNS = [
    *CREDENTIAL_PATTERNS,
    # Generic passwords and secrets in key-value pairs (ignore Python/TS type annotations and expressions like `token = self._advance()`)
    (
        re.compile(
            r"(?i)(password|passwd|secret|api_key|token|access_key)\s*[:=]\s*['\"]?(?!(?:self|cls)\.)(?!(?:str|int|bool|float|bytes|None|Any|dict|list|tuple|Optional|Union|Token)\b[,)\]\s=])(?![A-Za-z_][A-Za-z0-9_\.]*\()([^'\"\s\n\r()\[\]]{4,})['\"]?"
        ),
        r"\1=[REDACTED_SECRET]",
    ),
]


class SecretRedactor:
    """Deterministic string sanitization utility for diagnostic output and logs."""

    @classmethod
    def redact_credentials_only(cls, text: str | None) -> str:
        """Strips explicit API keys, tokens, URI credentials, and private keys without mutating code assignments."""
        if not text:
            return ""
        redacted = text
        for pattern, replacement in CREDENTIAL_PATTERNS:
            redacted = pattern.sub(replacement, redacted)
        return redacted

    @classmethod
    def redact(cls, text: str | None) -> str:
        """Applies all redaction rules to input text."""
        if not text:
            return ""
        
        redacted = text
        for pattern, replacement in SECRET_PATTERNS:
            redacted = pattern.sub(replacement, redacted)
        return redacted

    @classmethod
    def redact_structure(cls, data: Any) -> Any:
        """Recursively applies redaction to strings within nested dicts, lists, tuples, and primitives."""
        try:
            if isinstance(data, str):
                return cls.redact(data)
            elif isinstance(data, dict):
                return {k: cls.redact_structure(v) for k, v in data.items()}
            elif isinstance(data, list):
                return [cls.redact_structure(item) for item in data]
            elif isinstance(data, tuple):
                return tuple(cls.redact_structure(item) for item in data)
            return data
        except Exception:
            return data

