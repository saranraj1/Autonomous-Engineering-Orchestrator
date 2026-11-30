"""Acceptance tests for Cascade Logger and Structured Redaction."""

import json
import pytest
from src.redaction_policy import RedactionPolicy
from src.log_record_formatter import LogRecordFormatter
from src.cascade_logger import CascadeLogger, LogLevel

def test_logger_severity_threshold_filtering():
    policy = RedactionPolicy()
    formatter = LogRecordFormatter(policy)
    logger = CascadeLogger("app.service", LogLevel.WARN, formatter)

    logger.log(LogLevel.DEBUG, "Diagnostic payload")
    logger.log(LogLevel.INFO, "Standard notification")
    logger.log(LogLevel.WARN, "High memory utilization warning")
    logger.log(LogLevel.ERROR, "Database connection failure")

    assert len(logger.captured_logs) == 2
    rec1 = json.loads(logger.captured_logs[0])
    rec2 = json.loads(logger.captured_logs[1])
    assert rec1["level"] == "WARN"
    assert rec2["level"] == "ERROR"

def test_nested_context_redaction():
    policy = RedactionPolicy(sensitive_keys=["api_key", "password"])
    formatter = LogRecordFormatter(policy)
    logger = CascadeLogger("auth", LogLevel.INFO, formatter)

    payload = {
        "user": "alice",
        "credentials": {
            "PASSWORD": "supersecretpassword",
            "metadata": {"API_KEY": "12345-secret"}
        }
    }
    logger.log(LogLevel.INFO, "Login attempt", payload)
    assert len(logger.captured_logs) == 1
    rec = json.loads(logger.captured_logs[0])
    assert rec["context"]["credentials"]["PASSWORD"] == "[REDACTED]"
    assert rec["context"]["credentials"]["metadata"]["API_KEY"] == "[REDACTED]"

def test_parent_logger_propagation():
    policy = RedactionPolicy()
    formatter = LogRecordFormatter(policy)
    root = CascadeLogger("root", LogLevel.INFO, formatter)
    child = CascadeLogger("child", LogLevel.DEBUG, formatter, parent=root)

    child.log(LogLevel.DEBUG, "Child debug message")
    child.log(LogLevel.INFO, "Child info message")

    assert len(child.captured_logs) == 2
    # Root logger only captures INFO, dropping DEBUG
    assert len(root.captured_logs) == 1
    assert json.loads(root.captured_logs[0])["message"] == "Child info message"
