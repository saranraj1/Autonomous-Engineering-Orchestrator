"""Cascade logger with severity threshold filtering and parent propagation."""

from enum import IntEnum
from src.log_record_formatter import LogRecordFormatter

class LogLevel(IntEnum):
    DEBUG = 10
    INFO = 20
    WARN = 30
    ERROR = 40

class InvalidLogLevelError(Exception):
    pass

class CascadeLogger:
    def __init__(self, name: str, level: LogLevel, formatter: LogRecordFormatter, parent: "CascadeLogger | None" = None):
        self.name = name
        self.level = level
        self.formatter = formatter
        self.parent = parent
        self.captured_logs: list[str] = []

    def set_level(self, level: LogLevel) -> None:
        self.level = level

    def log(self, level: LogLevel, message: str, context: dict | None = None) -> None:
        if not isinstance(level, LogLevel):
            raise InvalidLogLevelError(f"Invalid log level: {level}")

        if level >= self.level:
            formatted = self.formatter.format_record(level.name, message, context)
            self.captured_logs.append(formatted)

        if self.parent:
            # Parent filters according to its own threshold
            self.parent.log(level, message, context)
