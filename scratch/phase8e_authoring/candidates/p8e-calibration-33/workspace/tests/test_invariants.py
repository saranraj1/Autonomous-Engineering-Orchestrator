"""Invariant boundary tests for Redaction Policy and Logger."""

import pytest
from src.redaction_policy import RedactionPolicy, InvalidPatternError
from src.log_record_formatter import LogRecordFormatter
from src.cascade_logger import CascadeLogger, LogLevel, InvalidLogLevelError

def test_malformed_regex_pattern_raises_error():
    with pytest.raises(InvalidPatternError):
        RedactionPolicy(patterns=["[unclosed-regex("])

def test_invalid_log_level_type_rejected():
    policy = RedactionPolicy()
    formatter = LogRecordFormatter(policy)
    logger = CascadeLogger("test", LogLevel.INFO, formatter)

    with pytest.raises(InvalidLogLevelError):
        logger.log("INVALID_STRING_LEVEL", "Should fail")

def test_string_token_regex_redaction():
    policy = RedactionPolicy(patterns=[r"bearer\s+[A-Za-z0-9]+"])
    formatter = LogRecordFormatter(policy)
    logger = CascadeLogger("auth", LogLevel.INFO, formatter)

    logger.log(LogLevel.INFO, "Authorization: Bearer secretToken123 in progress")
    assert "[REDACTED]" in logger.captured_logs[0]
    assert "secretToken123" not in logger.captured_logs[0]
