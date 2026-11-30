"""Deterministic Fault-Injection Framework (Stage 0.6.25 — Workstream D).

Provides named execution-boundary fault-injection checkpoints across the
Control Plane and worker processes. Disabled by default so normal production
and non-fault test runs have zero behavioral change.

Supports:
  - In-process exception injection (`InjectedFaultError`) to simulate abrupt
    halt before/after SQLite commits, socket sends, staging, and quarantine.
  - Controlled abrupt termination (`os._exit`) in child worker processes to
    exercise real crash recovery across OS process boundaries.
  - Deterministic delays (`SLEEP`) to reproduce cancellation and timeout races.
  - One-shot or hit-numbered firing (`trigger_on_hit`) plus JSON env-var
    propagation (`AEO_FAULT_INJECTION_CONFIG`) to child worker subprocesses.
"""

from __future__ import annotations

import dataclasses
import enum
import json
import os
import threading
import time
from typing import Any, Callable, Dict, List, Optional


ENV_FAULT_CONFIG = "AEO_FAULT_INJECTION_CONFIG"
ENV_FAULT_STATE_FILE = "AEO_FAULT_INJECTION_STATE"


class FaultCheckpoint(str, enum.Enum):
    """Named execution and persistence boundary checkpoints (Stage 0.6.25 - 0.6.26)."""

    BEFORE_INTENT_COMMIT = "BEFORE_INTENT_COMMIT"
    AFTER_INTENT_COMMIT = "AFTER_INTENT_COMMIT"
    BEFORE_SOCKET_SEND = "BEFORE_SOCKET_SEND"
    AFTER_SOCKET_SEND = "AFTER_SOCKET_SEND"
    BEFORE_TRANSMISSION_CONFIRMATION_COMMIT = "BEFORE_TRANSMISSION_CONFIRMATION_COMMIT"
    AFTER_TRANSMISSION_CONFIRMATION_COMMIT = "AFTER_TRANSMISSION_CONFIRMATION_COMMIT"
    BEFORE_WORKER_ACCEPT_COMMIT = "BEFORE_WORKER_ACCEPT_COMMIT"
    BEFORE_WORKER_EXECUTION = "BEFORE_WORKER_EXECUTION"
    AFTER_WORKER_EXECUTION = "AFTER_WORKER_EXECUTION"
    BEFORE_ARTIFACT_CHUNK_SEND = "BEFORE_ARTIFACT_CHUNK_SEND"
    MID_ARTIFACT_TRANSFER = "MID_ARTIFACT_TRANSFER"
    BEFORE_STAGING_COMMIT = "BEFORE_STAGING_COMMIT"
    BEFORE_GIT_QUARANTINE_IMPORT = "BEFORE_GIT_QUARANTINE_IMPORT"
    AFTER_RESULT_SEND = "AFTER_RESULT_SEND"
    BEFORE_FINAL_RESULT_COMMIT = "BEFORE_FINAL_RESULT_COMMIT"
    BEFORE_CANCELLATION_DISPATCH = "BEFORE_CANCELLATION_DISPATCH"
    AFTER_CANCELLATION_ACK = "AFTER_CANCELLATION_ACK"


class PersistenceFaultCheckpoint(str, enum.Enum):
    """Stage 0.6.26 Workstream B persistence boundary checkpoints."""

    TRANSACTION_BEGIN = "TRANSACTION_BEGIN"
    BEFORE_CRITICAL_INSERT = "BEFORE_CRITICAL_INSERT"
    AFTER_CRITICAL_INSERT = "AFTER_CRITICAL_INSERT"
    BEFORE_COMMIT = "BEFORE_COMMIT"
    AFTER_COMMIT = "AFTER_COMMIT"
    WAL_CHECKPOINT = "WAL_CHECKPOINT"
    RESULT_PERSISTENCE = "RESULT_PERSISTENCE"
    WORKER_LEDGER_UPDATE = "WORKER_LEDGER_UPDATE"
    QUOTA_RESERVATION = "QUOTA_RESERVATION"
    QUOTA_RELEASE = "QUOTA_RELEASE"
    EVENT_RECORDING = "EVENT_RECORDING"
    SESSION_STATE_SAVE = "SESSION_STATE_SAVE"


AnyFaultCheckpoint = FaultCheckpoint | PersistenceFaultCheckpoint


def coerce_checkpoint(
    checkpoint: FaultCheckpoint | PersistenceFaultCheckpoint | str,
) -> FaultCheckpoint | PersistenceFaultCheckpoint:
    """Normalizes a checkpoint enum or string into FaultCheckpoint or PersistenceFaultCheckpoint."""
    if isinstance(checkpoint, (FaultCheckpoint, PersistenceFaultCheckpoint)):
        return checkpoint
    try:
        return FaultCheckpoint(checkpoint)
    except ValueError:
        return PersistenceFaultCheckpoint(checkpoint)


class FaultAction(str, enum.Enum):
    """Action taken when a fault-injection rule fires."""

    RAISE = "RAISE"
    OS_EXIT = "OS_EXIT"
    SLEEP = "SLEEP"
    CALLBACK = "CALLBACK"


class InjectedFaultError(RuntimeError):
    """Exception raised by a configured RAISE fault checkpoint."""

    def __init__(self, checkpoint: AnyFaultCheckpoint, message: str = "") -> None:
        self.checkpoint = checkpoint
        super().__init__(
            message or f"Injected fault at checkpoint {checkpoint.value}"
        )


@dataclasses.dataclass
class FaultRule:
    """Configuration for a single fault-injection rule."""

    checkpoint: AnyFaultCheckpoint
    action: FaultAction = FaultAction.RAISE
    trigger_on_hit: int = 1
    max_triggers: int = 1
    exit_code: int = 99
    delay_seconds: float = 0.0
    message: str = ""
    callback: Optional[Callable[[AnyFaultCheckpoint, dict[str, Any]], None]] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "checkpoint": self.checkpoint.value,
            "action": self.action.value,
            "trigger_on_hit": self.trigger_on_hit,
            "max_triggers": self.max_triggers,
            "exit_code": self.exit_code,
            "delay_seconds": self.delay_seconds,
            "message": self.message,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "FaultRule":
        return cls(
            checkpoint=coerce_checkpoint(data["checkpoint"]),
            action=FaultAction(data.get("action", FaultAction.RAISE.value)),
            trigger_on_hit=int(data.get("trigger_on_hit", 1)),
            max_triggers=int(data.get("max_triggers", 1)),
            exit_code=int(data.get("exit_code", 99)),
            delay_seconds=float(data.get("delay_seconds", 0.0)),
            message=str(data.get("message", "")),
        )


class FaultInjector:
    """Deterministic registry and dispatcher for boundary fault injection."""

    def __init__(self, enabled: bool = False, state_file: Optional[str] = None) -> None:
        self._enabled = enabled
        self._state_file = state_file or os.environ.get(ENV_FAULT_STATE_FILE) or None
        self._lock = threading.Lock()
        self._rules: dict[AnyFaultCheckpoint, list[FaultRule]] = {}
        self._hit_counts: dict[str, int] = {}
        self._trigger_counts: dict[str, int] = {}
        self._history: list[dict[str, Any]] = []
        if self._state_file and os.path.exists(self._state_file):
            self._load_state_file()

    def _load_state_file(self) -> None:
        if not self._state_file:
            return
        try:
            with open(self._state_file, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            self._hit_counts = {str(k): int(v) for k, v in data.get("hits", {}).items()}
            self._trigger_counts = {str(k): int(v) for k, v in data.get("triggers", {}).items()}
        except Exception:
            pass

    def _save_state_file(self) -> None:
        if not self._state_file:
            return
        tmp = f"{self._state_file}.{os.getpid()}.tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump({"hits": self._hit_counts, "triggers": self._trigger_counts}, fh)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self._state_file)
        except Exception:
            try:
                if os.path.exists(tmp):
                    os.unlink(tmp)
            except Exception:
                pass

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def state_file(self) -> Optional[str]:
        return self._state_file

    def enable(self) -> None:
        self._enabled = True

    def disable(self) -> None:
        self._enabled = False

    def clear(self) -> None:
        with self._lock:
            self._rules.clear()
            self._hit_counts.clear()
            self._trigger_counts.clear()
            self._history.clear()
            self._save_state_file()

    def register(
        self,
        checkpoint: AnyFaultCheckpoint | str,
        action: FaultAction | str = FaultAction.RAISE,
        *,
        trigger_on_hit: int = 1,
        max_triggers: int = 1,
        exit_code: int = 99,
        delay_seconds: float = 0.0,
        message: str = "",
        callback: Optional[Callable[[AnyFaultCheckpoint, dict[str, Any]], None]] = None,
    ) -> FaultRule:
        cp = coerce_checkpoint(checkpoint)
        act = FaultAction(action)
        rule = FaultRule(
            checkpoint=cp,
            action=act,
            trigger_on_hit=trigger_on_hit,
            max_triggers=max_triggers,
            exit_code=exit_code,
            delay_seconds=delay_seconds,
            message=message,
            callback=callback,
        )
        with self._lock:
            self._enabled = True
            self._rules.setdefault(cp, []).append(rule)
        return rule

    def maybe_trigger(
        self,
        checkpoint: AnyFaultCheckpoint | str,
        context: Optional[dict[str, Any]] = None,
    ) -> bool:
        """Evaluates configured rules for `checkpoint`. Returns True if a non-fatal rule fired."""
        if not self._enabled:
            return False

        cp = coerce_checkpoint(checkpoint)
        ctx = dict(context or {})

        selected_rule: Optional[FaultRule] = None
        hit_num = 0
        with self._lock:
            rules = self._rules.get(cp)
            if not rules:
                return False
            if self._state_file and os.path.exists(self._state_file):
                self._load_state_file()
            key = cp.value
            hit_num = self._hit_counts.get(key, 0) + 1
            self._hit_counts[key] = hit_num
            trig_count = self._trigger_counts.get(key, 0)
            for rule in rules:
                if hit_num >= rule.trigger_on_hit and (
                    rule.max_triggers < 0 or trig_count < rule.max_triggers
                ):
                    selected_rule = rule
                    self._trigger_counts[key] = trig_count + 1
                    self._history.append(
                        {
                            "checkpoint": cp.value,
                            "action": rule.action.value,
                            "hit": hit_num,
                            "trigger_index": trig_count + 1,
                            "context": {k: str(v) for k, v in ctx.items()},
                        }
                    )
                    self._save_state_file()
                    break
            else:
                self._save_state_file()

        if selected_rule is None:
            return False

        if selected_rule.action == FaultAction.RAISE:
            raise InjectedFaultError(cp, selected_rule.message)

        if selected_rule.action == FaultAction.SLEEP:
            if selected_rule.delay_seconds > 0:
                time.sleep(selected_rule.delay_seconds)
            if selected_rule.callback is not None:
                selected_rule.callback(cp, ctx)
            return True

        if selected_rule.action == FaultAction.CALLBACK:
            if selected_rule.callback is not None:
                selected_rule.callback(cp, ctx)
            return True

        if selected_rule.action == FaultAction.OS_EXIT:
            # Flush stdio best-effort before abrupt kernel process termination
            import sys
            try:
                sys.stdout.flush()
                sys.stderr.flush()
            except Exception:
                pass
            os._exit(selected_rule.exit_code)

        return False

    def get_history(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._history)

    def to_env_json(self) -> str:
        """Serializes serializable rules for cross-process propagation to worker subprocess."""
        with self._lock:
            payload = {
                "enabled": self._enabled,
                "rules": [
                    r.to_dict()
                    for rules in self._rules.values()
                    for r in rules
                    if r.action != FaultAction.CALLBACK
                ],
            }
            return json.dumps(payload, separators=(",", ":"))

    @classmethod
    def from_env(cls) -> "FaultInjector":
        """Constructs an injector configured from `AEO_FAULT_INJECTION_CONFIG`, or disabled."""
        raw = os.environ.get(ENV_FAULT_CONFIG, "").strip()
        if not raw:
            return cls(enabled=False)
        try:
            data = json.loads(raw)
        except Exception:
            return cls(enabled=False)
        inj = cls(enabled=bool(data.get("enabled", False)))
        for rule_dict in data.get("rules", []):
            rule = FaultRule.from_dict(rule_dict)
            inj._rules.setdefault(rule.checkpoint, []).append(rule)
        return inj
