"""Builder script for the 6 Phase 8E pilot candidate tasks.

Constructs:
- Tier 1: p8e-candidate-01 (API Evolution / RPC Protocol)
- Tier 1: p8e-candidate-02 (Config Systems / Backward Compatibility)
- Tier 2: p8e-candidate-03 (Distributed Transactions / Saga Rollback)
- Tier 2: p8e-candidate-04 (State-Machine Lifecycle / Leased Locks)
- Tier 3: p8e-candidate-05 (Plugin Architectures / Hook Engine Rollback)
- Tier 3: p8e-candidate-06 (Data Pipelines / Schema Evolution & Quarantine)
"""

import os
import sys

# Ensure repository root is on sys.path
sys.path.insert(0, os.path.abspath("."))

import json
from experiments.scratch.phase8e_authoring.qualification.models import (
    CandidateTaskPackage,
    StructuredDifficultyRecord,
)


def build_candidate_01() -> CandidateTaskPackage:
    diff_rec = StructuredDifficultyRecord(
        task_id="p8e-candidate-01",
        tier="Tier 1",
        domain_family="API Evolution & Serialization",
        affected_files_count=3,
        relevant_modules_count=3,
        dependency_graph_characteristics="Hierarchical pipeline with shared protocol codec: client -> dispatcher -> codec",
        cross_boundary_contracts="MessageEnvelope dataclass with checksum, dispatch_raw method signature, RPC response envelope",
        state_concurrency_requirements="Synchronous request-response with header checksum verification and message correlation",
        expected_reasoning_horizon="Multi-caller contract synchronization requiring simultaneous envelope updates across client and dispatcher",
        expected_non_local_failure_modes="Local patching of dispatcher leaves client call signature incompatible, causing payload decoding failures",
        why_int5_alone_insufficient="INT-5 localized traceback only shows assertion failure in dispatcher, inducing an edit that breaks client compatibility without reconciling shared protocol schema",
        why_not_merely_more_tokens="Difficulty stems from multi-caller contract coupling across 3 separate files, not token length or algorithmic complexity",
    )

    initial_codec = '''"""Protocol message envelope codec."""
import hashlib
import json
from dataclasses import asdict, dataclass

@dataclass
class MessageEnvelope:
    message_id: str
    action: str
    payload: dict
    headers: dict
    checksum: str

def compute_checksum(payload: dict) -> str:
    serialized = json.dumps(payload, sort_keys=True)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()[:16]

def encode_envelope(envelope: MessageEnvelope) -> bytes:
    expected_cs = compute_checksum(envelope.payload)
    if envelope.checksum != expected_cs:
        raise ValueError("Checksum mismatch during encoding")
    data = asdict(envelope)
    return json.dumps(data).encode("utf-8")

def decode_envelope(raw: bytes) -> MessageEnvelope:
    data = json.loads(raw.decode("utf-8"))
    env = MessageEnvelope(
        message_id=data["message_id"],
        action=data["action"],
        payload=data["payload"],
        headers=data.get("headers", {}),
        checksum=data["checksum"],
    )
    expected_cs = compute_checksum(env.payload)
    if env.checksum != expected_cs:
        raise ValueError("Corrupt envelope: invalid checksum")
    return env
'''

    initial_dispatcher = '''"""Legacy message dispatcher expecting raw dictionaries."""
import json

class Dispatcher:
    def __init__(self):
        self.handlers = {}

    def register(self, action: str, handler):
        self.handlers[action] = handler

    def dispatch_raw(self, raw_bytes: bytes) -> bytes:
        # Legacy unpack: assumes raw json dict
        data = json.loads(raw_bytes.decode("utf-8"))
        action = data["action"]
        if action not in self.handlers:
            raise KeyError(f"Unknown action: {action}")
        res = self.handlers[action](data["payload"])
        return json.dumps({"status": "OK", "result": res}).encode("utf-8")
'''

    initial_client = '''"""Legacy client sending raw dictionaries."""
import json
import uuid
from src.codec import encode_envelope

class RPCClient:
    def __init__(self, dispatcher):
        self.dispatcher = dispatcher

    def call(self, action: str, payload: dict) -> dict:
        # Bug: constructs a raw dictionary instead of MessageEnvelope
        req = {
            "message_id": str(uuid.uuid4()),
            "action": action,
            "payload": payload,
        }
        # Fails with TypeError because encode_envelope requires MessageEnvelope
        raw_req = encode_envelope(req)
        raw_res = self.dispatcher.dispatch_raw(raw_req)
        res = json.loads(raw_res.decode("utf-8"))
        return res["result"]
'''

    oracle_dispatcher = '''"""Message dispatcher handling MessageEnvelope."""
from src.codec import MessageEnvelope, decode_envelope, encode_envelope, compute_checksum

class Dispatcher:
    def __init__(self):
        self.handlers = {}

    def register(self, action: str, handler):
        self.handlers[action] = handler

    def dispatch_raw(self, raw_bytes: bytes) -> bytes:
        envelope = decode_envelope(raw_bytes)
        if envelope.action not in self.handlers:
            raise KeyError(f"Unknown action: {envelope.action}")
        result_payload = self.handlers[envelope.action](envelope.payload)
        response = MessageEnvelope(
            message_id=envelope.message_id,
            action=f"{envelope.action}_reply",
            payload=result_payload,
            headers={"status": "OK"},
            checksum=compute_checksum(result_payload),
        )
        return encode_envelope(response)
'''

    oracle_client = '''"""RPCClient using typed MessageEnvelope."""
import uuid
from src.codec import MessageEnvelope, encode_envelope, decode_envelope, compute_checksum

class RPCClient:
    def __init__(self, dispatcher):
        self.dispatcher = dispatcher

    def call(self, action: str, payload: dict) -> dict:
        msg_id = str(uuid.uuid4())
        envelope = MessageEnvelope(
            message_id=msg_id,
            action=action,
            payload=payload,
            headers={"client_version": "2.0"},
            checksum=compute_checksum(payload),
        )
        raw_req = encode_envelope(envelope)
        raw_res = self.dispatcher.dispatch_raw(raw_req)
        res_envelope = decode_envelope(raw_res)
        if res_envelope.message_id != msg_id:
            raise RuntimeError("Mismatched message_id in RPC response")
        return res_envelope.payload
'''

    test_acceptance = '''import pytest
from src.dispatcher import Dispatcher
from src.client import RPCClient

def test_client_roundtrip_rpc():
    disp = Dispatcher()
    disp.register("add", lambda p: {"sum": p["a"] + p["b"]})
    client = RPCClient(disp)
    res = client.call("add", {"a": 10, "b": 20})
    assert res == {"sum": 30}

def test_dispatcher_action_execution():
    disp = Dispatcher()
    disp.register("echo", lambda p: {"echoed": p["val"]})
    client = RPCClient(disp)
    res = client.call("echo", {"val": "hello_p8e"})
    assert res == {"echoed": "hello_p8e"}
'''

    test_invariants = '''import pytest
from src.codec import MessageEnvelope, encode_envelope, decode_envelope, compute_checksum
from src.dispatcher import Dispatcher

def test_checksum_corruption_rejection():
    payload = {"account": "A123", "balance": 500}
    env = MessageEnvelope(
        message_id="msg-1",
        action="transfer",
        payload=payload,
        headers={},
        checksum=compute_checksum(payload),
    )
    raw = encode_envelope(env)
    # Corrupt payload byte
    corrupt_raw = raw.replace(b"500", b"999")
    with pytest.raises(ValueError, match="Corrupt envelope: invalid checksum"):
        decode_envelope(corrupt_raw)

def test_message_id_correlation_invariant():
    disp = Dispatcher()
    disp.register("ping", lambda p: {"pong": True})
    req_env = MessageEnvelope(
        message_id="corr-999",
        action="ping",
        payload={"ping": True},
        headers={},
        checksum=compute_checksum({"ping": True}),
    )
    res_bytes = disp.dispatch_raw(encode_envelope(req_env))
    res_env = decode_envelope(res_bytes)
    assert res_env.message_id == "corr-999"
    assert res_env.action == "ping_reply"
'''

    return CandidateTaskPackage(
        task_id="p8e-candidate-01",
        title="Async RPC Typed Message Dispatcher Protocol Evolution",
        tier="Tier 1",
        domain_family="API Evolution & Serialization",
        description="Migrate RPC client and dispatcher to typed MessageEnvelope protocol with message correlation and checksum integrity.",
        acceptance_criteria=(
            "RPCClient.call must encode typed MessageEnvelope and decode typed reply",
            "Dispatcher.dispatch_raw must handle MessageEnvelope and return MessageEnvelope",
        ),
        invariant_criteria=(
            "Corrupt envelopes must be rejected with ValueError during decoding",
            "Response envelopes must preserve the request message_id exactly",
        ),
        initial_files={
            "src/codec.py": initial_codec,
            "src/dispatcher.py": initial_dispatcher,
            "src/client.py": initial_client,
        },
        reference_solution={
            "src/codec.py": initial_codec,
            "src/dispatcher.py": oracle_dispatcher,
            "src/client.py": oracle_client,
        },
        test_acceptance_code=test_acceptance,
        test_invariants_code=test_invariants,
        difficulty_record=diff_rec,
        expected_files=("src/dispatcher.py", "src/client.py"),
    )


def build_candidate_02() -> CandidateTaskPackage:
    diff_rec = StructuredDifficultyRecord(
        task_id="p8e-candidate-02",
        tier="Tier 1",
        domain_family="Configuration Systems",
        affected_files_count=3,
        relevant_modules_count=3,
        dependency_graph_characteristics="Layered config architecture: store depends on loader which validates via schema",
        cross_boundary_contracts="ConfigSchema validation dict, migrate_legacy_keys dictionary mapping, dot-notation path accessor",
        state_concurrency_requirements="Read-heavy runtime store with registered change watchers and atomic dictionary swapping",
        expected_reasoning_horizon="Requires coordinated schema migration in loader and dot-notation lookup traversal in store",
        expected_non_local_failure_modes="Modifying loader alone leaves store unable to resolve dot-notation paths, failing client queries",
        why_int5_alone_insufficient="INT-5 localized traceback only shows KeyError in store, resulting in a local patch that fails schema validation in loader",
        why_not_merely_more_tokens="Complexity comes from cross-module schema synchronization across loader, schema, and store modules",
    )

    initial_schema = '''"""Config schema definition and legacy key migration."""
LEGACY_MAPPINGS = {
    "db_host": ("database", "host"),
    "db_port": ("database", "port"),
    "http_port": ("server", "port"),
}

def migrate_legacy_keys(raw: dict) -> dict:
    migrated = dict(raw)
    for old_key, (section, new_key) in LEGACY_MAPPINGS.items():
        if old_key in migrated:
            val = migrated.pop(old_key)
            if section not in migrated or not isinstance(migrated[section], dict):
                migrated[section] = {}
            migrated[section][new_key] = val
    return migrated

def validate_schema(cfg: dict) -> dict:
    if "database" not in cfg or "host" not in cfg["database"]:
        raise ValueError("Missing required config: database.host")
    if "server" not in cfg or "port" not in cfg["server"]:
        raise ValueError("Missing required config: server.port")
    if not isinstance(cfg["server"]["port"], int):
        raise TypeError("server.port must be an integer")
    return cfg
'''

    initial_loader = '''"""Hierarchical configuration loader without legacy key migration."""
from src.schema import validate_schema

def deep_merge(base: dict, overlay: dict) -> dict:
    res = dict(base)
    for k, v in overlay.items():
        if k in res and isinstance(res[k], dict) and isinstance(v, dict):
            res[k] = deep_merge(res[k], v)
        else:
            res[k] = v
    return res

def load_hierarchical_config(default_cfg: dict, user_cfg: dict, env_cfg: dict) -> dict:
    # Bug: does not call migrate_legacy_keys on configs before merging
    merged = deep_merge(default_cfg, user_cfg)
    merged = deep_merge(merged, env_cfg)
    return validate_schema(merged)
'''

    initial_store = '''"""Runtime configuration store with dot-notation lookup."""
class ConfigStore:
    def __init__(self, data: dict):
        self._data = data
        self._watchers = {}

    def get(self, path: str, default=None):
        # Bug: flat lookup only, does not parse dot-notation paths
        return self._data.get(path, default)

    def watch(self, path: str, callback):
        if path not in self._watchers:
            self._watchers[path] = []
        self._watchers[path].append(callback)

    def update(self, path: str, value):
        self._data[path] = value
        for cb in self._watchers.get(path, []):
            cb(value)
'''

    oracle_loader = '''"""Hierarchical configuration loader with legacy key migration."""
from src.schema import migrate_legacy_keys, validate_schema

def deep_merge(base: dict, overlay: dict) -> dict:
    res = dict(base)
    for k, v in overlay.items():
        if k in res and isinstance(res[k], dict) and isinstance(v, dict):
            res[k] = deep_merge(res[k], v)
        else:
            res[k] = v
    return res

def load_hierarchical_config(default_cfg: dict, user_cfg: dict, env_cfg: dict) -> dict:
    m_default = migrate_legacy_keys(default_cfg)
    m_user = migrate_legacy_keys(user_cfg)
    m_env = migrate_legacy_keys(env_cfg)
    merged = deep_merge(m_default, m_user)
    merged = deep_merge(merged, m_env)
    return validate_schema(merged)
'''

    oracle_store = '''"""Runtime configuration store with recursive dot-notation lookup."""
class ConfigStore:
    def __init__(self, data: dict):
        self._data = data
        self._watchers = {}

    def get(self, path: str, default=None):
        parts = path.split(".")
        curr = self._data
        for p in parts:
            if isinstance(curr, dict) and p in curr:
                curr = curr[p]
            else:
                return default
        return curr

    def watch(self, path: str, callback):
        if path not in self._watchers:
            self._watchers[path] = []
        self._watchers[path].append(callback)

    def update(self, path: str, value):
        parts = path.split(".")
        curr = self._data
        for p in parts[:-1]:
            if p not in curr or not isinstance(curr[p], dict):
                curr[p] = {}
            curr = curr[p]
        curr[parts[-1]] = value
        for cb in self._watchers.get(path, []):
            cb(value)
'''

    test_acceptance = '''import pytest
from src.loader import load_hierarchical_config
from src.store import ConfigStore

def test_legacy_config_migration_and_loading():
    defaults = {"server": {"port": 8080}}
    user_cfg = {"db_host": "db.production.local", "http_port": 9000}
    env_cfg = {"database": {"port": 5432}}
    cfg = load_hierarchical_config(defaults, user_cfg, env_cfg)
    store = ConfigStore(cfg)
    assert store.get("database.host") == "db.production.local"
    assert store.get("server.port") == 9000
    assert store.get("database.port") == 5432

def test_dot_notation_path_retrieval():
    data = {"database": {"credentials": {"user": "admin"}}}
    store = ConfigStore(data)
    assert store.get("database.credentials.user") == "admin"
    assert store.get("database.credentials.missing", "default_val") == "default_val"
'''

    test_invariants = '''import pytest
from src.store import ConfigStore
from src.schema import validate_schema

def test_watcher_notification_on_nested_update():
    data = {"database": {"host": "localhost"}}
    store = ConfigStore(data)
    notifications = []
    store.watch("database.host", lambda val: notifications.append(val))
    store.update("database.host", "replica.db.local")
    assert store.get("database.host") == "replica.db.local"
    assert notifications == ["replica.db.local"]

def test_schema_validation_rejection():
    invalid_cfg = {"database": {"host": "localhost"}, "server": {"port": "not-an-int"}}
    with pytest.raises(TypeError, match="server.port must be an integer"):
        validate_schema(invalid_cfg)
'''

    return CandidateTaskPackage(
        task_id="p8e-candidate-02",
        title="Hierarchical Config Layer with Dynamic Fallbacks",
        tier="Tier 1",
        domain_family="Configuration Systems",
        description="Synchronize hierarchical config loader legacy migrations with runtime store dot-notation queries.",
        acceptance_criteria=(
            "load_hierarchical_config must migrate legacy flat keys before schema validation",
            "ConfigStore.get must resolve nested dot-notation paths",
        ),
        invariant_criteria=(
            "Registered watchers on dot-paths must be notified on nested updates",
            "validate_schema must reject non-integer server port with TypeError",
        ),
        initial_files={
            "src/schema.py": initial_schema,
            "src/loader.py": initial_loader,
            "src/store.py": initial_store,
        },
        reference_solution={
            "src/schema.py": initial_schema,
            "src/loader.py": oracle_loader,
            "src/store.py": oracle_store,
        },
        test_acceptance_code=test_acceptance,
        test_invariants_code=test_invariants,
        difficulty_record=diff_rec,
        expected_files=("src/loader.py", "src/store.py"),
    )


def build_candidate_03() -> CandidateTaskPackage:
    diff_rec = StructuredDifficultyRecord(
        task_id="p8e-candidate-03",
        tier="Tier 2",
        domain_family="Distributed Transactions",
        affected_files_count=4,
        relevant_modules_count=4,
        dependency_graph_characteristics="Coordinator executes multi-step DAG with journal tracking and inventory resource allocation",
        cross_boundary_contracts="SagaStep execute/compensate contracts, SagaJournal log records, InventoryService reservation tokens",
        state_concurrency_requirements="Transaction compensation rollback, journal status transitions, and idempotent compensation",
        expected_reasoning_horizon="Coordinating forward step execution with reverse topological compensation order and state cleanup",
        expected_non_local_failure_modes="Forward compensation execution order triggers dependency violations; journal state leaks uncommitted records",
        why_int5_alone_insufficient="INT-5 localized traceback only shows assertion failure in coordinator, leading to an edit that fails journal audit invariants",
        why_not_merely_more_tokens="Involves multi-step state machine rollback and compensation semantics across 4 interacting components",
    )

    initial_step = '''"""SagaStep base definitions."""
class SagaStep:
    def __init__(self, step_id: str):
        self.step_id = step_id

    def execute(self, context: dict) -> dict:
        raise NotImplementedError

    def compensate(self, context: dict) -> None:
        raise NotImplementedError
'''

    initial_journal = '''"""Execution journal tracking saga progress."""
class SagaJournal:
    def __init__(self):
        self.entries = []
        self.status = "INITIAL"

    def record_step(self, step_id: str, action: str):
        self.entries.append({"step_id": step_id, "action": action})

    def mark_completed(self):
        self.status = "COMPLETED"

    # Bug: missing mark_compensated method, leaves journal in ACTIVE state on rollback
'''

    initial_inventory = '''"""Inventory reservation domain service."""
class InventoryService:
    def __init__(self):
        self.reservations = {}
        self.balances = {}

    def reserve(self, item_id: str, qty: int) -> str:
        token = f"tok_{item_id}_{qty}"
        self.reservations[token] = {"item_id": item_id, "qty": qty}
        return token

    def cancel_reservation(self, token: str):
        if token in self.reservations:
            del self.reservations[token]

    def debit(self, account: str, amount: int):
        self.balances[account] = self.balances.get(account, 0) - amount

    def refund(self, account: str, amount: int):
        self.balances[account] = self.balances.get(account, 0) + amount
'''

    initial_coordinator = '''"""Saga coordinator orchestrating execution and rollback."""
from src.journal import SagaJournal

class SagaCoordinator:
    def __init__(self, journal: SagaJournal):
        self.journal = journal
        self.steps = []
        self.compensation_trace = []

    def add_step(self, step):
        self.steps.append(step)

    def run(self, context: dict) -> bool:
        executed_steps = []
        try:
            for step in self.steps:
                self.journal.record_step(step.step_id, "EXECUTE")
                context = step.execute(context)
                executed_steps.append(step)
            self.journal.mark_completed()
            return True
        except Exception:
            # Bug: executes compensations in FORWARD order instead of REVERSE topological order
            for step in executed_steps:
                self.compensation_trace.append(step.step_id)
                self.journal.record_step(step.step_id, "COMPENSATE")
                step.compensate(context)
            # Bug: fails to mark journal as COMPENSATED
            return False
'''

    oracle_journal = '''"""Execution journal tracking saga progress with compensation support."""
class SagaJournal:
    def __init__(self):
        self.entries = []
        self.status = "INITIAL"

    def record_step(self, step_id: str, action: str):
        self.entries.append({"step_id": step_id, "action": action})

    def mark_completed(self):
        self.status = "COMPLETED"

    def mark_compensated(self):
        self.status = "COMPENSATED"
'''

    oracle_coordinator = '''"""Saga coordinator orchestrating execution and reverse topological rollback."""
from src.journal import SagaJournal

class SagaCoordinator:
    def __init__(self, journal: SagaJournal):
        self.journal = journal
        self.steps = []
        self.compensation_trace = []

    def add_step(self, step):
        self.steps.append(step)

    def run(self, context: dict) -> bool:
        executed_steps = []
        try:
            for step in self.steps:
                self.journal.record_step(step.step_id, "EXECUTE")
                context = step.execute(context)
                executed_steps.append(step)
            self.journal.mark_completed()
            return True
        except Exception:
            # Correct: execute compensations in REVERSE topological order
            for step in reversed(executed_steps):
                self.compensation_trace.append(step.step_id)
                self.journal.record_step(step.step_id, "COMPENSATE")
                step.compensate(context)
            self.journal.mark_compensated()
            return False
'''

    test_acceptance = '''import pytest
from src.journal import SagaJournal
from src.step import SagaStep
from src.coordinator import SagaCoordinator

class MockStep(SagaStep):
    def __init__(self, step_id, fail=False):
        super().__init__(step_id)
        self.fail = fail

    def execute(self, ctx):
        if self.fail:
            raise RuntimeError(f"Step {self.step_id} failed")
        ctx[self.step_id] = "done"
        return ctx

    def compensate(self, ctx):
        ctx[self.step_id] = "compensated"

def test_saga_successful_flow():
    journal = SagaJournal()
    coord = SagaCoordinator(journal)
    coord.add_step(MockStep("step_1"))
    coord.add_step(MockStep("step_2"))
    ok = coord.run({})
    assert ok is True
    assert journal.status == "COMPLETED"

def test_saga_rollback_on_step_failure():
    journal = SagaJournal()
    coord = SagaCoordinator(journal)
    coord.add_step(MockStep("step_1"))
    coord.add_step(MockStep("step_2"))
    coord.add_step(MockStep("step_3", fail=True))
    ok = coord.run({})
    assert ok is False
    assert journal.status == "COMPENSATED"
'''

    test_invariants = '''import pytest
from src.journal import SagaJournal
from src.step import SagaStep
from src.coordinator import SagaCoordinator
from src.inventory_service import InventoryService

class ReserveStep(SagaStep):
    def __init__(self, inv_svc, item_id, qty):
        super().__init__("reserve_step")
        self.inv_svc = inv_svc
        self.item_id = item_id
        self.qty = qty
        self.token = None

    def execute(self, ctx):
        self.token = self.inv_svc.reserve(self.item_id, self.qty)
        ctx["token"] = self.token
        return ctx

    def compensate(self, ctx):
        if self.token:
            self.inv_svc.cancel_reservation(self.token)

class PaymentStep(SagaStep):
    def __init__(self, inv_svc, account, amount, fail=False):
        super().__init__("payment_step")
        self.inv_svc = inv_svc
        self.account = account
        self.amount = amount
        self.fail = fail

    def execute(self, ctx):
        if self.fail:
            raise RuntimeError("Payment gateway timeout")
        self.inv_svc.debit(self.account, self.amount)
        return ctx

    def compensate(self, ctx):
        self.inv_svc.refund(self.account, self.amount)

def test_reverse_topological_compensation_order():
    journal = SagaJournal()
    coord = SagaCoordinator(journal)
    inv = InventoryService()
    coord.add_step(ReserveStep(inv, "item-100", 2))
    coord.add_step(PaymentStep(inv, "acc-99", 50, fail=False))
    # Step 3 fails
    class FailingStep(SagaStep):
        def __init__(self):
            super().__init__("delivery_step")
        def execute(self, ctx):
            raise ValueError("Delivery address invalid")
        def compensate(self, ctx):
            pass

    coord.add_step(FailingStep())
    ok = coord.run({})
    assert ok is False
    # Must compensate PaymentStep first, then ReserveStep
    assert coord.compensation_trace == ["payment_step", "reserve_step"]
    assert len(inv.reservations) == 0
    assert inv.balances.get("acc-99", 0) == 0
'''

    return CandidateTaskPackage(
        task_id="p8e-candidate-03",
        title="Two-Phase Saga Orchestrator with Topological Compensation",
        tier="Tier 2",
        domain_family="Distributed Transactions",
        description="Implement reverse topological rollback and journal compensation state in saga coordinator.",
        acceptance_criteria=(
            "SagaCoordinator.run must execute steps and mark journal COMPLETED on success",
            "SagaCoordinator.run must execute compensations and mark journal COMPENSATED on failure",
        ),
        invariant_criteria=(
            "Compensations must execute in strict reverse order of execution (LIFO)",
            "All allocated reservations and debits must be rolled back without resource leaks",
        ),
        initial_files={
            "src/step.py": initial_step,
            "src/journal.py": initial_journal,
            "src/inventory_service.py": initial_inventory,
            "src/coordinator.py": initial_coordinator,
        },
        reference_solution={
            "src/step.py": initial_step,
            "src/journal.py": oracle_journal,
            "src/inventory_service.py": initial_inventory,
            "src/coordinator.py": oracle_coordinator,
        },
        test_acceptance_code=test_acceptance,
        test_invariants_code=test_invariants,
        difficulty_record=diff_rec,
        expected_files=("src/journal.py", "src/coordinator.py"),
    )


def build_candidate_04() -> CandidateTaskPackage:
    diff_rec = StructuredDifficultyRecord(
        task_id="p8e-candidate-04",
        tier="Tier 2",
        domain_family="State-Machine Correctness",
        affected_files_count=4,
        relevant_modules_count=4,
        dependency_graph_characteristics="Monotonic clock drives lease lifecycle across lock manager and heartbeat worker",
        cross_boundary_contracts="Lease state transition enum, HeartbeatWorker renewal callbacks, FencingToken monotonicity",
        state_concurrency_requirements="Time-based lease expiration, mutual exclusion, fencing token generation, and split-brain prevention",
        expected_reasoning_horizon="Synchronizing lease state machine across background heartbeat and lock manager clock checks",
        expected_non_local_failure_modes="Heartbeat renews already expired lease, causing split-brain fencing tokens and invalid lock release",
        why_int5_alone_insufficient="INT-5 localized traceback only shows failure in heartbeat, leading to a patch that violates lock manager mutual exclusion",
        why_not_merely_more_tokens="State-machine transitions require coordinated handling across clock, lease, lock manager, and heartbeat",
    )

    initial_clock = '''"""Deterministic simulated clock."""
class DeterministicClock:
    def __init__(self, start_time: float = 1000.0):
        self._current_time = start_time

    def time(self) -> float:
        return self._current_time

    def advance(self, seconds: float):
        self._current_time += seconds
'''

    initial_lease = '''"""Lease state representation."""
from enum import Enum

class LeaseState(str, Enum):
    ACQUIRED = "ACQUIRED"
    EXPIRED = "EXPIRED"
    RELEASED = "RELEASED"

class Lease:
    def __init__(self, key: str, expires_at: float, fencing_token: int):
        self.key = key
        self.expires_at = expires_at
        self.fencing_token = fencing_token
        self.state = LeaseState.ACQUIRED
'''

    initial_heartbeat = '''"""Heartbeat worker auto-renewing active leases."""
from src.lease import LeaseState

class HeartbeatWorker:
    def __init__(self, lock_manager):
        self.lock_manager = lock_manager
        self.active_leases = []

    def register(self, lease):
        self.active_leases.append(lease)

    def heartbeat_tick(self, extend_seconds: float):
        # Bug: fails to update lease.expires_at on the lease object directly
        for lease in list(self.active_leases):
            if lease.state == LeaseState.ACQUIRED:
                self.lock_manager.renew(lease, extend_seconds)
'''

    initial_lock_manager = '''"""Leased lock manager."""
from src.lease import Lease, LeaseState

class LockManager:
    def __init__(self, clock):
        self.clock = clock
        self.locks = {}  # key -> Lease
        self._token_counter = 0

    def acquire(self, key: str, ttl: float) -> Lease | None:
        now = self.clock.time()
        if key in self.locks:
            curr = self.locks[key]
            # Bug: does not check if current lease is expired before rejecting
            if curr.state == LeaseState.ACQUIRED:
                return None

        self._token_counter += 1
        lease = Lease(key=key, expires_at=now + ttl, fencing_token=self._token_counter)
        self.locks[key] = lease
        return lease

    def renew(self, lease: Lease, extend_seconds: float) -> bool:
        now = self.clock.time()
        if lease.key not in self.locks:
            return False
        curr = self.locks[lease.key]
        if curr != lease:
            return False
        # Bug: does not check if lease already expired at current time
        curr.expires_at = now + extend_seconds
        return True

    def release(self, lease: Lease) -> bool:
        if lease.key not in self.locks:
            return False
        curr = self.locks[lease.key]
        # Bug: allows an expired lease to release a lock that might have been re-acquired
        del self.locks[lease.key]
        lease.state = LeaseState.RELEASED
        return True
'''

    oracle_heartbeat = '''"""Heartbeat worker auto-renewing active leases."""
from src.lease import LeaseState

class HeartbeatWorker:
    def __init__(self, lock_manager):
        self.lock_manager = lock_manager
        self.active_leases = []

    def register(self, lease):
        self.active_leases.append(lease)

    def heartbeat_tick(self, extend_seconds: float):
        for lease in list(self.active_leases):
            if lease.state == LeaseState.ACQUIRED:
                ok = self.lock_manager.renew(lease, extend_seconds)
                if not ok:
                    lease.state = LeaseState.EXPIRED
                    self.active_leases.remove(lease)
'''

    oracle_lock_manager = '''"""Leased lock manager enforcing TTL and fencing."""
from src.lease import Lease, LeaseState

class LockManager:
    def __init__(self, clock):
        self.clock = clock
        self.locks = {}  # key -> Lease
        self._token_counter = 0

    def _purge_if_expired(self, key: str):
        if key in self.locks:
            curr = self.locks[key]
            if self.clock.time() >= curr.expires_at:
                curr.state = LeaseState.EXPIRED
                del self.locks[key]

    def acquire(self, key: str, ttl: float) -> Lease | None:
        self._purge_if_expired(key)
        if key in self.locks:
            return None

        self._token_counter += 1
        now = self.clock.time()
        lease = Lease(key=key, expires_at=now + ttl, fencing_token=self._token_counter)
        self.locks[key] = lease
        return lease

    def renew(self, lease: Lease, extend_seconds: float) -> bool:
        self._purge_if_expired(lease.key)
        if lease.key not in self.locks:
            lease.state = LeaseState.EXPIRED
            return False
        curr = self.locks[lease.key]
        if curr != lease or curr.state != LeaseState.ACQUIRED:
            lease.state = LeaseState.EXPIRED
            return False
        now = self.clock.time()
        curr.expires_at = now + extend_seconds
        lease.expires_at = curr.expires_at
        return True

    def release(self, lease: Lease) -> bool:
        self._purge_if_expired(lease.key)
        if lease.key not in self.locks:
            return False
        curr = self.locks[lease.key]
        if curr != lease:
            return False
        del self.locks[lease.key]
        lease.state = LeaseState.RELEASED
        return True
'''

    test_acceptance = '''import pytest
from src.clock import DeterministicClock
from src.lock_manager import LockManager
from src.heartbeat import HeartbeatWorker

def test_lock_acquire_and_release():
    clock = DeterministicClock(1000.0)
    lm = LockManager(clock)
    lease = lm.acquire("res-1", ttl=10.0)
    assert lease is not None
    assert lease.fencing_token == 1
    assert lm.release(lease) is True
    # Can acquire again after release
    lease2 = lm.acquire("res-1", ttl=10.0)
    assert lease2 is not None
    assert lease2.fencing_token == 2

def test_heartbeat_auto_renewal():
    clock = DeterministicClock(1000.0)
    lm = LockManager(clock)
    hb = HeartbeatWorker(lm)
    lease = lm.acquire("res-hb", ttl=10.0)
    hb.register(lease)
    # Advance time by 8 seconds (within TTL)
    clock.advance(8.0)
    hb.heartbeat_tick(extend_seconds=10.0)
    assert lease.expires_at == 1018.0
    # Advance beyond original 1010.0
    clock.advance(5.0)
    # Still acquired because heartbeat extended to 1018.0
    assert lm.acquire("res-hb", ttl=10.0) is None
'''

    test_invariants = '''import pytest
from src.clock import DeterministicClock
from src.lock_manager import LockManager
from src.lease import LeaseState

def test_mutual_exclusion_invariant():
    clock = DeterministicClock(1000.0)
    lm = LockManager(clock)
    l1 = lm.acquire("mutex-1", ttl=10.0)
    assert l1 is not None
    l2 = lm.acquire("mutex-1", ttl=10.0)
    assert l2 is None

def test_expired_lease_cannot_release_new_holder():
    clock = DeterministicClock(1000.0)
    lm = LockManager(clock)
    l1 = lm.acquire("lease-exp", ttl=5.0)
    # Advance past TTL
    clock.advance(6.0)
    # New client acquires
    l2 = lm.acquire("lease-exp", ttl=10.0)
    assert l2 is not None
    assert l2.fencing_token == 2
    # Client 1 tries to release after expiry
    res = lm.release(l1)
    assert res is False
    # Lock is still held by Client 2
    assert lm.acquire("lease-exp", ttl=5.0) is None
    assert l1.state == LeaseState.EXPIRED

def test_fencing_token_strictly_increasing():
    clock = DeterministicClock(1000.0)
    lm = LockManager(clock)
    tokens = []
    for _ in range(5):
        l = lm.acquire("seq-key", ttl=1.0)
        tokens.append(l.fencing_token)
        clock.advance(2.0)
    assert tokens == [1, 2, 3, 4, 5]
'''

    return CandidateTaskPackage(
        task_id="p8e-candidate-04",
        title="Resilient Leased Lock Manager with Auto-Renewal Heartbeat",
        tier="Tier 2",
        domain_family="State-Machine Correctness",
        description="Synchronize lease state transitions, TTL expirations, and auto-renewal between lock manager and heartbeat worker.",
        acceptance_criteria=(
            "LockManager.acquire must allocate leased locks with monotonic fencing tokens",
            "HeartbeatWorker.heartbeat_tick must auto-renew active leases before TTL expiry",
        ),
        invariant_criteria=(
            "Mutual exclusion must prevent concurrent holders while lease is active",
            "Releasing an expired lease must not release a lock acquired by a subsequent client",
            "Fencing tokens must be strictly monotonically increasing",
        ),
        initial_files={
            "src/clock.py": initial_clock,
            "src/lease.py": initial_lease,
            "src/heartbeat.py": initial_heartbeat,
            "src/lock_manager.py": initial_lock_manager,
        },
        reference_solution={
            "src/clock.py": initial_clock,
            "src/lease.py": initial_lease,
            "src/heartbeat.py": oracle_heartbeat,
            "src/lock_manager.py": oracle_lock_manager,
        },
        test_acceptance_code=test_acceptance,
        test_invariants_code=test_invariants,
        difficulty_record=diff_rec,
        expected_files=("src/heartbeat.py", "src/lock_manager.py"),
    )


def build_candidate_05() -> CandidateTaskPackage:
    diff_rec = StructuredDifficultyRecord(
        task_id="p8e-candidate-05",
        tier="Tier 3",
        domain_family="Plugin Architectures & Hook Registries",
        affected_files_count=5,
        relevant_modules_count=5,
        dependency_graph_characteristics="Middleware pipeline drives priority-ordered hook registry across 5 lifecycle stages with undo rollback",
        cross_boundary_contracts="HookContext undo callback stack, HookRegistry priority-ordered dispatch, Plugin return signatures",
        state_concurrency_requirements="Atomic request-scoped context rollback with LIFO undo order and exception re-raising",
        expected_reasoning_horizon="Reconciling pipeline exception recovery with LIFO undo stack in context and priority ordering in hook registry",
        expected_non_local_failure_modes="Failure in pipeline leaves dirty context; FIFO undo breaks dependent rollbacks; priority inversion breaks auth order",
        why_int5_alone_insufficient="INT-5 localized traceback only shows error in pipeline, causing an edit that neglects LIFO undo order in context and registry priority sorting",
        why_not_merely_more_tokens="High coupling across 5 components governing request lifecycle, plugin prioritization, and rollback safety",
    )

    initial_context = '''"""Request execution context carrying undo stack."""
class RequestContext:
    def __init__(self):
        self.state = {}
        self.undo_stack = []

    def set(self, key: str, val):
        self.state[key] = val

    def get(self, key: str, default=None):
        return self.state.get(key, default)

    def push_undo(self, action):
        self.undo_stack.append(action)

    def rollback(self):
        # Bug: executes undo actions in FIFO order instead of LIFO order
        for action in self.undo_stack:
            action()
        self.undo_stack.clear()
'''

    initial_registry = '''"""Plugin hook registry with priority ordering."""
class HookRegistry:
    def __init__(self):
        self.hooks = {}  # phase -> list of (priority, hook_fn)

    def register(self, phase: str, hook_fn, priority: int = 50):
        if phase not in self.hooks:
            self.hooks[phase] = []
        # Bug: appends without sorting by priority descending (higher priority first)
        self.hooks[phase].append((priority, hook_fn))

    def get_hooks(self, phase: str):
        # Bug: returns unsorted list
        return [fn for _, fn in self.hooks.get(phase, [])]
'''

    initial_auth_plugin = '''"""Authentication plugin."""
class AuthPlugin:
    def __init__(self, valid_tokens: dict):
        self.valid_tokens = valid_tokens

    def execute(self, ctx):
        token = ctx.get("auth_token")
        if token in self.valid_tokens:
            user = self.valid_tokens[token]
            ctx.set("authenticated_user", user)
            ctx.push_undo(lambda: ctx.set("authenticated_user", None))
        else:
            raise PermissionError("Invalid auth token")
'''

    initial_rate_limiter = '''"""Rate limiting plugin."""
class RateLimiterPlugin:
    def __init__(self, quota: int):
        self.quota = quota
        self.consumed = 0

    def execute(self, ctx):
        if self.consumed >= self.quota:
            raise RuntimeError("Rate limit exceeded")
        self.consumed += 1
        ctx.set("rate_limit_consumed", self.consumed)
        ctx.push_undo(lambda: self._decrement(ctx))

    def _decrement(self, ctx):
        self.consumed -= 1
        ctx.set("rate_limit_consumed", self.consumed)
'''

    initial_pipeline = '''"""Middleware execution pipeline."""
class MiddlewarePipeline:
    def __init__(self, registry):
        self.registry = registry

    def process_request(self, ctx):
        # Bug: catches exception but fails to call ctx.rollback(), leaking context state
        for phase in ["AUTH", "RATE_LIMIT", "EXEC"]:
            hooks = self.registry.get_hooks(phase)
            for hook in hooks:
                hook(ctx)
        return ctx
'''

    oracle_context = '''"""Request execution context carrying LIFO undo stack."""
class RequestContext:
    def __init__(self):
        self.state = {}
        self.undo_stack = []

    def set(self, key: str, val):
        self.state[key] = val

    def get(self, key: str, default=None):
        return self.state.get(key, default)

    def push_undo(self, action):
        self.undo_stack.append(action)

    def rollback(self):
        # Correct: executes undo actions in LIFO order
        while self.undo_stack:
            action = self.undo_stack.pop()
            action()
'''

    oracle_registry = '''"""Plugin hook registry with descending priority ordering."""
class HookRegistry:
    def __init__(self):
        self.hooks = {}  # phase -> list of (priority, hook_fn)

    def register(self, phase: str, hook_fn, priority: int = 50):
        if phase not in self.hooks:
            self.hooks[phase] = []
        self.hooks[phase].append((priority, hook_fn))
        # Sort descending by priority (higher numerical priority runs first)
        self.hooks[phase].sort(key=lambda item: item[0], reverse=True)

    def get_hooks(self, phase: str):
        return [fn for _, fn in self.hooks.get(phase, [])]
'''

    oracle_pipeline = '''"""Middleware execution pipeline with rollback guard."""
class MiddlewarePipeline:
    def __init__(self, registry):
        self.registry = registry

    def process_request(self, ctx):
        try:
            for phase in ["AUTH", "RATE_LIMIT", "EXEC"]:
                hooks = self.registry.get_hooks(phase)
                for hook in hooks:
                    hook(ctx)
            return ctx
        except Exception:
            ctx.rollback()
            raise
'''

    test_acceptance = '''import pytest
from src.context import RequestContext
from src.hook_registry import HookRegistry
from src.auth_plugin import AuthPlugin
from src.rate_limiter_plugin import RateLimiterPlugin
from src.pipeline import MiddlewarePipeline

def test_pipeline_happy_path():
    reg = HookRegistry()
    auth = AuthPlugin({"secret_tok": "admin_user"})
    rl = RateLimiterPlugin(quota=10)
    reg.register("AUTH", auth.execute, priority=100)
    reg.register("RATE_LIMIT", rl.execute, priority=50)

    pipe = MiddlewarePipeline(reg)
    ctx = RequestContext()
    ctx.set("auth_token", "secret_tok")
    res_ctx = pipe.process_request(ctx)
    assert res_ctx.get("authenticated_user") == "admin_user"
    assert res_ctx.get("rate_limit_consumed") == 1

def test_pipeline_failure_triggers_undo_stack():
    reg = HookRegistry()
    auth = AuthPlugin({"secret_tok": "admin_user"})
    rl = RateLimiterPlugin(quota=0)  # Will fail immediately
    reg.register("AUTH", auth.execute, priority=100)
    reg.register("RATE_LIMIT", rl.execute, priority=50)

    pipe = MiddlewarePipeline(reg)
    ctx = RequestContext()
    ctx.set("auth_token", "secret_tok")
    with pytest.raises(RuntimeError, match="Rate limit exceeded"):
        pipe.process_request(ctx)
    # Auth user was set then rolled back to None
    assert ctx.get("authenticated_user") is None
'''

    test_invariants = '''import pytest
from src.context import RequestContext
from src.hook_registry import HookRegistry

def test_lifo_undo_order_invariant():
    ctx = RequestContext()
    trace = []
    ctx.push_undo(lambda: trace.append("first_undo"))
    ctx.push_undo(lambda: trace.append("second_undo"))
    ctx.push_undo(lambda: trace.append("third_undo"))
    ctx.rollback()
    assert trace == ["third_undo", "second_undo", "first_undo"]

def test_priority_order_execution_invariant():
    reg = HookRegistry()
    execution_order = []
    reg.register("EXEC", lambda ctx: execution_order.append("prio_10"), priority=10)
    reg.register("EXEC", lambda ctx: execution_order.append("prio_90"), priority=90)
    reg.register("EXEC", lambda ctx: execution_order.append("prio_50"), priority=50)
    hooks = reg.get_hooks("EXEC")
    for h in hooks:
        h(None)
    assert execution_order == ["prio_90", "prio_50", "prio_10"]
'''

    return CandidateTaskPackage(
        task_id="p8e-candidate-05",
        title="Extensible Middleware Hook Engine with Rollback Guard",
        tier="Tier 3",
        domain_family="Plugin Architectures & Hook Registries",
        description="Coordinate middleware pipeline exception rollback with LIFO context undo and priority-ordered hook registry.",
        acceptance_criteria=(
            "MiddlewarePipeline.process_request must execute hooks across phases",
            "Pipeline exceptions must invoke context rollback and undo mutations",
        ),
        invariant_criteria=(
            "Context undo stack must execute in strict LIFO order",
            "HookRegistry must sort hooks by numerical priority descending within each phase",
        ),
        initial_files={
            "src/context.py": initial_context,
            "src/hook_registry.py": initial_registry,
            "src/auth_plugin.py": initial_auth_plugin,
            "src/rate_limiter_plugin.py": initial_rate_limiter,
            "src/pipeline.py": initial_pipeline,
        },
        reference_solution={
            "src/context.py": oracle_context,
            "src/hook_registry.py": oracle_registry,
            "src/auth_plugin.py": initial_auth_plugin,
            "src/rate_limiter_plugin.py": initial_rate_limiter,
            "src/pipeline.py": oracle_pipeline,
        },
        test_acceptance_code=test_acceptance,
        test_invariants_code=test_invariants,
        difficulty_record=diff_rec,
        expected_files=("src/context.py", "src/hook_registry.py", "src/pipeline.py"),
    )


def build_candidate_06() -> CandidateTaskPackage:
    diff_rec = StructuredDifficultyRecord(
        task_id="p8e-candidate-06",
        tier="Tier 3",
        domain_family="Data Pipelines & Schema Evolution",
        affected_files_count=5,
        relevant_modules_count=5,
        dependency_graph_characteristics="Multi-stage stream ETL: parser -> transform -> sink with parallel quarantine error tap",
        cross_boundary_contracts="StreamRecord data contracts across v1/v2, QuarantineEntry provenance records, Sink batch commits",
        state_concurrency_requirements="Stream buffering, partial batch commit, dead-letter routing without halting pipeline",
        expected_reasoning_horizon="Reconciling schema v2 record parsing with transformation transformations and non-halting quarantine routing",
        expected_non_local_failure_modes="Transform crashes on v2 records; sink halts entire batch on single corrupt record, dropping valid records",
        why_int5_alone_insufficient="INT-5 localized traceback only shows exception in transform, resulting in a local patch that fails dead-letter quarantine invariants in sink",
        why_not_merely_more_tokens="Requires coordinated schema evolution across parser, transform, sink, and quarantine modules",
    )

    initial_record = '''"""Stream record data model."""
from dataclasses import dataclass, field

@dataclass
class StreamRecord:
    record_id: str
    version: int
    data: dict
    metadata: dict = field(default_factory=dict)
    errors: list = field(default_factory=list)
'''

    initial_parser = '''"""Stage 1: Record ingestion parser."""
from src.record import StreamRecord

def parse_record(raw: dict) -> StreamRecord:
    rec_id = raw.get("id", "unknown")
    version = raw.get("v", 1)
    # Bug: rejects version 2 records with ValueError
    if version != 1:
        raise ValueError(f"Unsupported schema version: {version}")
    return StreamRecord(record_id=rec_id, version=1, data=raw.get("payload", {}))
'''

    initial_transform = '''"""Stage 2: Record transformation."""
def transform_record(record):
    # Bug: assumes flat v1 payload only; crashes on v2 nested structures
    data = dict(record.data)
    data["amount_cents"] = int(data["amount"] * 100)
    data["masked_email"] = data["email"][0] + "***@" + data["email"].split("@")[1]
    record.data = data
    return record
'''

    initial_quarantine = '''"""Dead-letter quarantine manager."""
class QuarantineManager:
    def __init__(self):
        self.quarantined = []

    def quarantine(self, raw_input, stage: str, error: str):
        self.quarantined.append({
            "raw": raw_input,
            "stage": stage,
            "error": error,
        })
'''

    initial_sink = '''"""Stage 3: Output batch sink."""
class StreamSink:
    def __init__(self, quarantine_mgr):
        self.quarantine_mgr = quarantine_mgr
        self.committed = []

    def process_stream(self, raw_records: list[dict], parser_fn, transform_fn):
        # Bug: halts entire stream on any exception instead of routing to quarantine
        for raw in raw_records:
            rec = parser_fn(raw)
            rec = transform_fn(rec)
            self.committed.append(rec)
'''

    oracle_parser = '''"""Stage 1: Record ingestion parser supporting v1 and v2."""
from src.record import StreamRecord

def parse_record(raw: dict) -> StreamRecord:
    rec_id = raw.get("id", "unknown")
    version = raw.get("v", 1)
    if version not in (1, 2):
        raise ValueError(f"Unsupported schema version: {version}")
    return StreamRecord(record_id=rec_id, version=version, data=raw.get("payload", {}))
'''

    oracle_transform = '''"""Stage 2: Record transformation supporting v1 and v2."""
def transform_record(record):
    data = dict(record.data)
    # v2 has nested user object: {"user": {"email": ...}, "transaction": {"amount": ...}}
    if record.version == 2:
        user = data.get("user", {})
        tx = data.get("transaction", {})
        email = user.get("email", "")
        amount = tx.get("amount", 0)
        data["amount_cents"] = int(amount * 100)
        if "@" in email:
            data["masked_email"] = email[0] + "***@" + email.split("@")[1]
        else:
            data["masked_email"] = "invalid"
    else:
        # v1 flat schema
        data["amount_cents"] = int(data.get("amount", 0) * 100)
        email = data.get("email", "")
        if "@" in email:
            data["masked_email"] = email[0] + "***@" + email.split("@")[1]
        else:
            data["masked_email"] = "invalid"

    record.data = data
    return record
'''

    oracle_sink = '''"""Stage 3: Output batch sink with quarantine tap."""
class StreamSink:
    def __init__(self, quarantine_mgr):
        self.quarantine_mgr = quarantine_mgr
        self.committed = []

    def process_stream(self, raw_records: list[dict], parser_fn, transform_fn):
        for raw in raw_records:
            try:
                rec = parser_fn(raw)
            except Exception as e:
                self.quarantine_mgr.quarantine(raw, "parser", str(e))
                continue

            try:
                rec = transform_fn(rec)
                self.committed.append(rec)
            except Exception as e:
                self.quarantine_mgr.quarantine(raw, "transform", str(e))
'''

    test_acceptance = '''import pytest
from src.stage_parser import parse_record
from src.stage_transform import transform_record
from src.quarantine import QuarantineManager
from src.stage_sink import StreamSink

def test_mixed_v1_v2_stream_processing():
    q = QuarantineManager()
    sink = StreamSink(q)
    stream = [
        {"id": "r1", "v": 1, "payload": {"amount": 25.5, "email": "alice@corp.com"}},
        {"id": "r2", "v": 2, "payload": {"user": {"email": "bob@domain.org"}, "transaction": {"amount": 100.0}}},
    ]
    sink.process_stream(stream, parse_record, transform_record)
    assert len(sink.committed) == 2
    assert sink.committed[0].data["amount_cents"] == 2550
    assert sink.committed[1].data["amount_cents"] == 10000
    assert len(q.quarantined) == 0

def test_malformed_record_quarantined():
    q = QuarantineManager()
    sink = StreamSink(q)
    stream = [
        {"id": "good", "v": 1, "payload": {"amount": 10.0, "email": "test@test.com"}},
        {"id": "bad_v", "v": 99, "payload": {}},  # Unsupported version
    ]
    sink.process_stream(stream, parse_record, transform_record)
    assert len(sink.committed) == 1
    assert len(q.quarantined) == 1
    assert q.quarantined[0]["stage"] == "parser"
'''

    test_invariants = '''import pytest
from src.stage_parser import parse_record
from src.stage_transform import transform_record
from src.quarantine import QuarantineManager
from src.stage_sink import StreamSink

def test_v1_legacy_compatibility_unbroken():
    rec = parse_record({"id": "v1_pure", "v": 1, "payload": {"amount": 12.0, "email": "legacy@old.org"}})
    res = transform_record(rec)
    assert res.data["amount_cents"] == 1200
    assert res.data["masked_email"] == "l***@old.org"

def test_no_record_loss_invariant():
    q = QuarantineManager()
    sink = StreamSink(q)
    stream = [
        {"id": "ok1", "v": 1, "payload": {"amount": 5.0, "email": "a@b.com"}},
        {"id": "err1", "v": 999, "payload": {}},
        {"id": "ok2", "v": 2, "payload": {"user": {"email": "c@d.com"}, "transaction": {"amount": 15.0}}},
        {"id": "err2", "v": 404, "payload": {}},
    ]
    sink.process_stream(stream, parse_record, transform_record)
    assert len(sink.committed) + len(q.quarantined) == len(stream)
    assert len(sink.committed) == 2
    assert len(q.quarantined) == 2
'''

    return CandidateTaskPackage(
        task_id="p8e-candidate-06",
        title="Multi-Stage ETL Stream Pipeline with Dead-Letter Quarantine",
        tier="Tier 3",
        domain_family="Data Pipelines & Schema Evolution",
        description="Implement schema v2 support across parser and transform stages with dead-letter quarantine routing in sink.",
        acceptance_criteria=(
            "StreamSink.process_stream must handle mixed v1 and v2 streams without halting",
            "Malformed records must be routed to QuarantineManager with failure stage",
        ),
        invariant_criteria=(
            "Pure v1 streams must preserve exact legacy behavior without regression",
            "Zero record loss: total input records must equal committed records plus quarantined records",
        ),
        initial_files={
            "src/record.py": initial_record,
            "src/stage_parser.py": initial_parser,
            "src/stage_transform.py": initial_transform,
            "src/stage_sink.py": initial_sink,
            "src/quarantine.py": initial_quarantine,
        },
        reference_solution={
            "src/record.py": initial_record,
            "src/stage_parser.py": oracle_parser,
            "src/stage_transform.py": oracle_transform,
            "src/stage_sink.py": oracle_sink,
            "src/quarantine.py": initial_quarantine,
        },
        test_acceptance_code=test_acceptance,
        test_invariants_code=test_invariants,
        difficulty_record=diff_rec,
        expected_files=("src/stage_parser.py", "src/stage_transform.py", "src/stage_sink.py"),
    )


def get_all_candidate_packages() -> list[CandidateTaskPackage]:
    return [
        build_candidate_01(),
        build_candidate_02(),
        build_candidate_03(),
        build_candidate_04(),
        build_candidate_05(),
        build_candidate_06(),
    ]


def write_candidate_packages_to_disk(base_dir: str = "scratch/phase8e_authoring"):
    candidates = get_all_candidate_packages()
    candidates_dir = os.path.join(base_dir, "candidates")
    manifests_dir = os.path.join(base_dir, "manifests")
    os.makedirs(candidates_dir, exist_ok=True)
    os.makedirs(manifests_dir, exist_ok=True)

    pilot_manifest = []

    for pkg in candidates:
        pkg_dir = os.path.join(candidates_dir, pkg.task_id)
        ws_dir = os.path.join(pkg_dir, "workspace")
        oracle_dir = os.path.join(pkg_dir, "oracle")
        os.makedirs(ws_dir, exist_ok=True)
        os.makedirs(oracle_dir, exist_ok=True)

        # 1. Write task_spec.json
        spec_dict = pkg.to_manifest_dict()
        with open(os.path.join(pkg_dir, "task_spec.json"), "w", encoding="utf-8") as f:
            json.dump(spec_dict, f, indent=2)

        # 2. Write difficulty_record.json
        with open(os.path.join(pkg_dir, "difficulty_record.json"), "w", encoding="utf-8") as f:
            json.dump(pkg.difficulty_record.to_dict(), f, indent=2)

        # 3. Write initial workspace files
        for rel_path, content in pkg.initial_files.items():
            dest = os.path.join(ws_dir, rel_path)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "w", encoding="utf-8") as f:
                f.write(content)

        # Write test files into workspace/tests
        ws_tests = os.path.join(ws_dir, "tests")
        os.makedirs(ws_tests, exist_ok=True)
        with open(os.path.join(ws_tests, "test_acceptance.py"), "w", encoding="utf-8") as f:
            f.write(pkg.test_acceptance_code)
        with open(os.path.join(ws_tests, "test_invariants.py"), "w", encoding="utf-8") as f:
            f.write(pkg.test_invariants_code)

        # 4. Write reference solution files into oracle
        for rel_path, content in pkg.reference_solution.items():
            dest = os.path.join(oracle_dir, rel_path)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "w", encoding="utf-8") as f:
                f.write(content)

        pilot_manifest.append(spec_dict)

    # Write pilot manifest
    manifest_path = os.path.join(manifests_dir, "pilot_candidates_manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(pilot_manifest, f, indent=2)

    print(f"Successfully generated 6 candidate task packages in {candidates_dir}")
    print(f"Wrote pilot manifest to {manifest_path}")


if __name__ == "__main__":
    write_candidate_packages_to_disk()
