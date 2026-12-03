"""Batch-6 Calibration Candidate Builder for Phase 8E.7.

Constructs 6 new calibration candidates:
- Tier 1: p8e-calibration-31 (FAM-02: Varint / TLV Binary Serialization Codec with Checksum Guard)
- Tier 1: p8e-calibration-32 (FAM-04: Dependency Injection Container with Scope Lifecycle Guards)
- Tier 1: p8e-calibration-33 (FAM-05: Hierarchical Log Redaction Filter & Severity Threshold Cascade)
- Tier 1: p8e-calibration-34 (FAM-08: HTTP Content Negotiation Matrix with Quality Factor Resolution)
- Tier 2: p8e-calibration-35 (Consistent Hash Ring with Virtual Nodes, Partition Routing & Replica Placement)
- Tier 3: p8e-calibration-36 (Multi-Version Concurrency Control Storage Engine with Snapshot Isolation & Undo Log)

All candidates use 12-field Structured Difficulty Records and enforce multi-file coupling.
"""

import os
import sys
import json

# Ensure repository root is on sys.path
sys.path.insert(0, os.path.abspath("."))

from experiments.scratch.phase8e_authoring.qualification.models import (
    CandidateTaskPackage,
    StructuredDifficultyRecord,
    compute_sha256,
)


def build_candidate_31() -> CandidateTaskPackage:
    """Tier 1: Varint / TLV Binary Serialization Codec with Checksum Guard (3 files)."""
    task_id = "p8e-calibration-31"
    tier = "Tier 1"
    domain_family = "Binary Codecs & Wire Framing"

    varint_init = '''"""Unsigned 64-bit Variable-length integer (Varint/LEB128) encoding and decoding."""

class VarintError(Exception):
    pass

class VarintOverflowError(VarintError):
    pass

class IncompleteBufferError(VarintError):
    pass

class VarintCodec:
    MAX_BITS = 64

    @classmethod
    def encode(cls, value: int) -> bytes:
        if value < 0:
            raise VarintError("Negative values not supported")
        out = bytearray()
        while True:
            towrite = value & 0x7F
            value >>= 7
            if value:
                out.append(towrite | 0x80)
            else:
                out.append(towrite)
                break
        return bytes(out)

    @classmethod
    def decode(cls, buf: bytes, offset: int = 0) -> tuple[int, int]:
        # Defect: only decodes 1 byte, ignoring continuation bit
        if offset >= len(buf):
            raise IncompleteBufferError("Buffer exhausted before reading varint")
        b = buf[offset]
        return b & 0x7F, 1
'''

    tlv_init = '''"""Tag-Length-Value (TLV) packet representation with Adler-32 checksum guard."""

import zlib
from src.varint_codec import VarintCodec, IncompleteBufferError

class TLVError(Exception):
    pass

class TLVPayloadLengthError(TLVError):
    pass

class TLVChecksumError(TLVError):
    pass

class MalformedTagError(TLVError):
    pass

class TLVPacket:
    def __init__(self, tag: int, payload: bytes):
        if tag < 0:
            raise MalformedTagError("Tag must be non-negative")
        self.tag = tag
        self.payload = payload

    def serialize(self) -> bytes:
        # Defect: outputs dummy 0 checksum and uses fixed length byte
        tag_bytes = VarintCodec.encode(self.tag)
        len_bytes = VarintCodec.encode(len(self.payload))
        return tag_bytes + len_bytes + self.payload + b"\\x00\\x00\\x00\\x00"

    @classmethod
    def deserialize(cls, data: bytes, offset: int = 0) -> tuple["TLVPacket", int]:
        # Defect: ignores checksum validation and payload length check
        tag, tag_len = VarintCodec.decode(data, offset)
        curr = offset + tag_len
        payload_len, len_len = VarintCodec.decode(data, curr)
        curr += len_len
        payload = data[curr:curr + payload_len]
        return cls(tag, payload), (curr + payload_len + 4) - offset
'''

    unpacker_init = '''"""Streaming chunk reassembly unpacker for TLV packets."""

from src.tlv_packet import TLVPacket, IncompleteBufferError

class TLVStreamUnpacker:
    def __init__(self):
        self._buf = bytearray()

    def feed_bytes(self, chunk: bytes) -> list[TLVPacket]:
        # Defect: overwrites internal buffer on each chunk instead of appending
        self._buf = bytearray(chunk)
        packets = []
        try:
            pkt, consumed = TLVPacket.deserialize(bytes(self._buf), 0)
            packets.append(pkt)
            self._buf = self._buf[consumed:]
        except Exception:
            pass
        return packets

    def remaining_buffer_size(self) -> int:
        return len(self._buf)
'''

    varint_ref = '''"""Unsigned 64-bit Variable-length integer (Varint/LEB128) encoding and decoding."""

class VarintError(Exception):
    pass

class VarintOverflowError(VarintError):
    pass

class IncompleteBufferError(VarintError):
    pass

class VarintCodec:
    MAX_BITS = 64

    @classmethod
    def encode(cls, value: int) -> bytes:
        if value < 0:
            raise VarintError("Negative values not supported")
        if value >= (1 << cls.MAX_BITS):
            raise VarintOverflowError("Value exceeds 64-bit unsigned maximum")
        out = bytearray()
        while True:
            towrite = value & 0x7F
            value >>= 7
            if value:
                out.append(towrite | 0x80)
            else:
                out.append(towrite)
                break
        return bytes(out)

    @classmethod
    def decode(cls, buf: bytes, offset: int = 0) -> tuple[int, int]:
        if offset >= len(buf):
            raise IncompleteBufferError("Buffer exhausted before reading varint")
        res = 0
        shift = 0
        curr = offset
        while True:
            if curr >= len(buf):
                raise IncompleteBufferError("Incomplete varint stream: truncated continuation byte")
            b = buf[curr]
            curr += 1
            res |= (b & 0x7F) << shift
            if (b & 0x80) == 0:
                break
            shift += 7
            if shift >= cls.MAX_BITS:
                raise VarintOverflowError("Varint exceeds 64-bit unsigned limit")
        return res, curr - offset
'''

    tlv_ref = '''"""Tag-Length-Value (TLV) packet representation with Adler-32 checksum guard."""

import zlib
from src.varint_codec import VarintCodec, IncompleteBufferError

class TLVError(Exception):
    pass

class TLVPayloadLengthError(TLVError):
    pass

class TLVChecksumError(TLVError):
    pass

class MalformedTagError(TLVError):
    pass

class TLVPacket:
    def __init__(self, tag: int, payload: bytes):
        if tag < 0:
            raise MalformedTagError("Tag must be non-negative")
        self.tag = tag
        self.payload = bytes(payload)

    def serialize(self) -> bytes:
        tag_bytes = VarintCodec.encode(self.tag)
        len_bytes = VarintCodec.encode(len(self.payload))
        data_to_checksum = tag_bytes + len_bytes + self.payload
        checksum = zlib.adler32(data_to_checksum) & 0xFFFFFFFF
        checksum_bytes = checksum.to_bytes(4, "big")
        return data_to_checksum + checksum_bytes

    @classmethod
    def deserialize(cls, data: bytes, offset: int = 0) -> tuple["TLVPacket", int]:
        start = offset
        tag, tag_consumed = VarintCodec.decode(data, offset)
        offset += tag_consumed

        payload_len, len_consumed = VarintCodec.decode(data, offset)
        offset += len_consumed

        if len(data) < offset + payload_len + 4:
            raise IncompleteBufferError("Insufficient bytes for payload and checksum")

        payload = data[offset:offset + payload_len]
        offset += payload_len

        expected_checksum = int.from_bytes(data[offset:offset + 4], "big")
        offset += 4

        actual_checksum = zlib.adler32(data[start:offset - 4]) & 0xFFFFFFFF
        if actual_checksum != expected_checksum:
            raise TLVChecksumError(
                f"Checksum mismatch: expected {expected_checksum:#010x}, got {actual_checksum:#010x}"
            )

        return cls(tag, payload), offset - start
'''

    unpacker_ref = '''"""Streaming chunk reassembly unpacker for TLV packets."""

from src.tlv_packet import TLVPacket, IncompleteBufferError

class TLVStreamUnpacker:
    def __init__(self):
        self._buf = bytearray()

    def feed_bytes(self, chunk: bytes) -> list[TLVPacket]:
        self._buf.extend(chunk)
        packets = []
        offset = 0
        buf_len = len(self._buf)

        while offset < buf_len:
            try:
                pkt, consumed = TLVPacket.deserialize(bytes(self._buf), offset)
                packets.append(pkt)
                offset += consumed
            except IncompleteBufferError:
                # Not enough bytes for a full packet; wait for next chunk
                break

        if offset > 0:
            self._buf = self._buf[offset:]
        return packets

    def remaining_buffer_size(self) -> int:
        return len(self._buf)
'''

    test_acceptance = '''"""Acceptance test suite for Varint TLV Codec and Stream Unpacker."""

import pytest
from src.varint_codec import VarintCodec
from src.tlv_packet import TLVPacket
from src.tlv_stream_unpacker import TLVStreamUnpacker

def test_varint_encode_decode_roundtrip():
    values = [0, 1, 127, 128, 300, 16384, 2097151, 2147483647, 9223372036854775807]
    for val in values:
        encoded = VarintCodec.encode(val)
        decoded, consumed = VarintCodec.decode(encoded)
        assert decoded == val
        assert consumed == len(encoded)

def test_tlv_packet_serialize_deserialize_roundtrip():
    packet = TLVPacket(tag=42, payload=b"hello binary world")
    raw = packet.serialize()
    deserialized, consumed = TLVPacket.deserialize(raw)
    assert deserialized.tag == 42
    assert deserialized.payload == b"hello binary world"
    assert consumed == len(raw)

def test_stream_unpacker_chunk_reassembly():
    unpacker = TLVStreamUnpacker()
    p1 = TLVPacket(tag=101, payload=b"chunk_one_payload")
    p2 = TLVPacket(tag=102, payload=b"chunk_two_payload")
    raw = p1.serialize() + p2.serialize()

    # Feed in arbitrary 5-byte chunks to test fragmentation
    collected = []
    chunk_size = 5
    for i in range(0, len(raw), chunk_size):
        chunk = raw[i:i + chunk_size]
        res = unpacker.feed_bytes(chunk)
        collected.extend(res)

    assert len(collected) == 2
    assert collected[0].tag == 101
    assert collected[0].payload == b"chunk_one_payload"
    assert collected[1].tag == 102
    assert collected[1].payload == b"chunk_two_payload"
    assert unpacker.remaining_buffer_size() == 0
'''

    test_invariants = '''"""Invariant boundary test suite for Varint TLV Codec."""

import pytest
import zlib
from src.varint_codec import VarintCodec, VarintError, VarintOverflowError, IncompleteBufferError
from src.tlv_packet import TLVPacket, TLVChecksumError, MalformedTagError

def test_negative_varint_rejected():
    with pytest.raises(VarintError):
        VarintCodec.encode(-1)

def test_truncated_varint_stream_raises_incomplete():
    # 0x80 indicates continuation, but buffer ends immediately
    with pytest.raises(IncompleteBufferError):
        VarintCodec.decode(b"\\x80")

def test_malformed_negative_tag_rejected():
    with pytest.raises(MalformedTagError):
        TLVPacket(tag=-5, payload=b"data")

def test_checksum_corruption_detected():
    packet = TLVPacket(tag=1, payload=b"critical secret message")
    raw = bytearray(packet.serialize())
    # Corrupt payload byte
    raw[len(raw) - 6] ^= 0xFF
    with pytest.raises(TLVChecksumError):
        TLVPacket.deserialize(bytes(raw))
'''

    diff_record = StructuredDifficultyRecord(
        task_id=task_id,
        tier=tier,
        domain_family=domain_family,
        affected_files_count=3,
        relevant_modules_count=3,
        dependency_graph_characteristics="Linear stream pipeline: VarintCodec <- TLVPacket <- TLVStreamUnpacker",
        cross_boundary_contracts="Varint continuation bit & buffer offset math, Adler-32 framing envelope, stream reassembly buffer",
        state_concurrency_requirements="Single-threaded streaming state buffer; strict deterministic byte offsets",
        expected_reasoning_horizon="Multi-byte varint shift calculation, checksum range slicing, chunked stream reassembly",
        expected_non_local_failure_modes="Fixing varint parsing without unpacker buffer retention leaves stream chunking broken; fixing checksum without length framing fails on multi-byte payloads",
        why_int5_alone_insufficient="Requires simultaneous coordination across wire bit manipulation, checksum calculation, and stream state preservation",
        why_not_merely_more_tokens="Demands exact adherence to LEB128 continuation semantics and Adler-32 checksum bounds across 3 coupled modules",
    )

    initial_files = {
        "src/varint_codec.py": varint_init,
        "src/tlv_packet.py": tlv_init,
        "src/tlv_stream_unpacker.py": unpacker_init,
    }
    reference_solution = {
        "src/varint_codec.py": varint_ref,
        "src/tlv_packet.py": tlv_ref,
        "src/tlv_stream_unpacker.py": unpacker_ref,
    }

    return CandidateTaskPackage(
        task_id=task_id,
        title="Varint and TLV Binary Serialization Codec with Adler-32 Checksum Guard",
        tier=tier,
        domain_family=domain_family,
        description="Implement unsigned 64-bit LEB128 varint codec, TLV packet serialization with Adler-32 checksum, and streaming chunk unpacker.",
        acceptance_criteria=(
            "Unsigned integers roundtrip through VarintCodec across small, multi-byte, and 64-bit boundary values",
            "TLVPacket serializes and deserializes payloads with valid Adler-32 checksums",
            "TLVStreamUnpacker reassembles complete packets across fragmented streaming chunks",
        ),
        invariant_criteria=(
            "Corrupted payloads with mismatched Adler-32 checksums are rejected with TLVChecksumError",
            "Truncated varint stream bytes raise IncompleteBufferError",
            "Varint values exceeding 64 bits raise VarintOverflowError",
            "Malformed negative tags raise MalformedTagError",
        ),
        initial_files=initial_files,
        reference_solution=reference_solution,
        test_acceptance_code=test_acceptance,
        test_invariants_code=test_invariants,
        difficulty_record=diff_record,
        expected_files=("src/varint_codec.py", "src/tlv_packet.py", "src/tlv_stream_unpacker.py"),
        verification_command="python -m pytest tests/test_acceptance.py tests/test_invariants.py",
    )


def build_candidate_32() -> CandidateTaskPackage:
    """Tier 1: Dependency Injection Container with Scope Lifecycle Guards (3 files)."""
    task_id = "p8e-calibration-32"
    tier = "Tier 1"
    domain_family = "Inversion of Control & Container Lifecycles"

    desc_init = '''"""Service descriptor definitions for Dependency Injection Container."""

from enum import Enum
from typing import Callable, Any

class ServiceLifetime(Enum):
    TRANSIENT = 1
    SCOPED = 2
    SINGLETON = 3

class ServiceDescriptor:
    def __init__(self, service_type: type, factory: Callable[["ScopeContext"], Any], lifetime: ServiceLifetime):
        # Defect: ignores lifetime and treats all as TRANSIENT
        self.service_type = service_type
        self.factory = factory
        self.lifetime = ServiceLifetime.TRANSIENT
'''

    scope_init = '''"""Scope execution context tracking scoped service instances and disposal."""

from typing import Any

class ScopeError(Exception):
    pass

class DisposedScopeError(ScopeError):
    pass

class ScopeContext:
    def __init__(self, container: "DIContainer"):
        self.container = container
        self._instances: dict[type, Any] = {}
        self._disposed = False

    def get_scoped_instance(self, service_type: type) -> Any:
        # Defect: never caches instances and ignores disposal state
        return None

    def store_scoped_instance(self, service_type: type, instance: Any) -> None:
        pass

    def dispose(self) -> None:
        pass

    def __enter__(self) -> "ScopeContext":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.dispose()
'''

    di_init = '''"""Dependency injection container with recursive resolution and cycle guards."""

from typing import TypeVar, Callable, Any
from src.service_descriptor import ServiceDescriptor, ServiceLifetime
from src.scope_context import ScopeContext, ScopeError, DisposedScopeError

T = TypeVar("T")

class DIError(Exception):
    pass

class ServiceNotFoundError(DIError):
    pass

class CircularDependencyError(DIError):
    pass

class ScopeRequiredError(DIError):
    pass

class DIContainer:
    def __init__(self):
        self._descriptors: dict[type, ServiceDescriptor] = {}
        self._singletons: dict[type, Any] = {}

    def register(self, service_type: type, factory: Callable[[ScopeContext], Any], lifetime: ServiceLifetime) -> None:
        self._descriptors[service_type] = ServiceDescriptor(service_type, factory, lifetime)

    def create_scope(self) -> ScopeContext:
        return ScopeContext(self)

    def resolve(self, service_type: type[T], scope: ScopeContext | None = None) -> T:
        # Defect: no cycle detection, resolves scoped without scope, ignores singletons
        if service_type not in self._descriptors:
            raise ServiceNotFoundError(f"Service {service_type} not registered")
        desc = self._descriptors[service_type]
        if scope is None:
            scope = ScopeContext(self)
        return desc.factory(scope)
'''

    desc_ref = '''"""Service descriptor definitions for Dependency Injection Container."""

from enum import Enum
from typing import Callable, Any

class ServiceLifetime(Enum):
    TRANSIENT = 1
    SCOPED = 2
    SINGLETON = 3

class ServiceDescriptor:
    def __init__(self, service_type: type, factory: Callable[["ScopeContext"], Any], lifetime: ServiceLifetime):
        self.service_type = service_type
        self.factory = factory
        self.lifetime = lifetime
'''

    scope_ref = '''"""Scope execution context tracking scoped service instances and disposal."""

from typing import Any

class ScopeError(Exception):
    pass

class DisposedScopeError(ScopeError):
    pass

class ScopeContext:
    def __init__(self, container: "DIContainer"):
        self.container = container
        self._instances: dict[type, Any] = {}
        self._disposed = False

    @property
    def is_disposed(self) -> bool:
        return self._disposed

    def get_scoped_instance(self, service_type: type) -> Any:
        if self._disposed:
            raise DisposedScopeError("Cannot resolve services from a disposed scope")
        return self._instances.get(service_type)

    def store_scoped_instance(self, service_type: type, instance: Any) -> None:
        if self._disposed:
            raise DisposedScopeError("Cannot store services in a disposed scope")
        self._instances[service_type] = instance

    def dispose(self) -> None:
        if not self._disposed:
            self._disposed = True
            for inst in self._instances.values():
                if hasattr(inst, "close") and callable(inst.close):
                    inst.close()
                elif hasattr(inst, "dispose") and callable(inst.dispose):
                    inst.dispose()
            self._instances.clear()

    def resolve(self, service_type: type) -> Any:
        return self.container.resolve(service_type, scope=self)

    def __enter__(self) -> "ScopeContext":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.dispose()
'''

    di_ref = '''"""Dependency injection container with recursive resolution and cycle guards."""

from typing import TypeVar, Callable, Any
from src.service_descriptor import ServiceDescriptor, ServiceLifetime
from src.scope_context import ScopeContext, ScopeError, DisposedScopeError

T = TypeVar("T")

class DIError(Exception):
    pass

class ServiceNotFoundError(DIError):
    pass

class CircularDependencyError(DIError):
    pass

class ScopeRequiredError(DIError):
    pass

class DIContainer:
    def __init__(self):
        self._descriptors: dict[type, ServiceDescriptor] = {}
        self._singletons: dict[type, Any] = {}

    def register(self, service_type: type, factory: Callable[[ScopeContext], Any], lifetime: ServiceLifetime) -> None:
        self._descriptors[service_type] = ServiceDescriptor(service_type, factory, lifetime)

    def create_scope(self) -> ScopeContext:
        return ScopeContext(self)

    def resolve(self, service_type: type[T], scope: ScopeContext | None = None, _resolving_chain: tuple[type, ...] = ()) -> T:
        if service_type not in self._descriptors:
            raise ServiceNotFoundError(f"Service {service_type.__name__} not registered")

        if service_type in _resolving_chain:
            cycle = " -> ".join([t.__name__ for t in _resolving_chain + (service_type,)])
            raise CircularDependencyError(f"Circular dependency detected: {cycle}")

        desc = self._descriptors[service_type]
        next_chain = _resolving_chain + (service_type,)

        if desc.lifetime == ServiceLifetime.SINGLETON:
            if service_type not in self._singletons:
                eff_scope = scope if scope is not None else ScopeContext(self)
                self._singletons[service_type] = desc.factory(
                    _ResolvingScopeProxy(eff_scope, self, next_chain)
                )
            return self._singletons[service_type]

        elif desc.lifetime == ServiceLifetime.SCOPED:
            if scope is None:
                raise ScopeRequiredError(f"Scoped service {service_type.__name__} requires an active ScopeContext")
            cached = scope.get_scoped_instance(service_type)
            if cached is not None:
                return cached
            instance = desc.factory(_ResolvingScopeProxy(scope, self, next_chain))
            scope.store_scoped_instance(service_type, instance)
            return instance

        elif desc.lifetime == ServiceLifetime.TRANSIENT:
            eff_scope = scope if scope is not None else ScopeContext(self)
            return desc.factory(_ResolvingScopeProxy(eff_scope, self, next_chain))

        raise DIError(f"Unknown lifetime {desc.lifetime}")


class _ResolvingScopeProxy:
    def __init__(self, scope: ScopeContext, container: DIContainer, chain: tuple[type, ...]):
        self._scope = scope
        self._container = container
        self._chain = chain

    def resolve(self, service_type: type) -> Any:
        return self._container.resolve(service_type, scope=self._scope, _resolving_chain=self._chain)
'''

    test_acceptance = '''"""Acceptance tests for DI Container lifecycle and scope management."""

import pytest
from src.service_descriptor import ServiceLifetime
from src.di_container import DIContainer

class IDatabase:
    pass

class SqlDatabase(IDatabase):
    def __init__(self):
        self.disposed = False
    def close(self):
        self.disposed = True

class IUserRepository:
    pass

class UserRepository(IUserRepository):
    def __init__(self, db: IDatabase):
        self.db = db

class IOrderService:
    pass

class OrderService(IOrderService):
    def __init__(self, repo: IUserRepository):
        self.repo = repo

def test_transient_lifetime_produces_fresh_instances():
    container = DIContainer()
    container.register(IDatabase, lambda sp: SqlDatabase(), ServiceLifetime.TRANSIENT)

    db1 = container.resolve(IDatabase)
    db2 = container.resolve(IDatabase)
    assert db1 is not db2

def test_singleton_lifetime_produces_identical_instance():
    container = DIContainer()
    container.register(IDatabase, lambda sp: SqlDatabase(), ServiceLifetime.SINGLETON)

    db1 = container.resolve(IDatabase)
    db2 = container.resolve(IDatabase)
    assert db1 is db2

def test_scoped_lifetime_respects_scope_boundary_and_disposal():
    container = DIContainer()
    container.register(IDatabase, lambda sp: SqlDatabase(), ServiceLifetime.SCOPED)

    with container.create_scope() as scope1:
        s1_db1 = scope1.resolve(IDatabase)
        s1_db2 = scope1.resolve(IDatabase)
        assert s1_db1 is s1_db2
        assert not s1_db1.disposed

    assert s1_db1.disposed

    with container.create_scope() as scope2:
        s2_db = scope2.resolve(IDatabase)
        assert s2_db is not s1_db1
'''

    test_invariants = '''"""Invariant tests for DI Container error isolation."""

import pytest
from src.service_descriptor import ServiceLifetime
from src.scope_context import DisposedScopeError
from src.di_container import (
    DIContainer,
    ServiceNotFoundError,
    CircularDependencyError,
    ScopeRequiredError,
)

class NodeA:
    def __init__(self, b: "NodeB"): self.b = b

class NodeB:
    def __init__(self, a: NodeA): self.a = a

class UnregisteredService:
    pass

class ScopedDep:
    pass

def test_unregistered_service_raises_error():
    container = DIContainer()
    with pytest.raises(ServiceNotFoundError):
        container.resolve(UnregisteredService)

def test_circular_dependency_detected_and_raised():
    container = DIContainer()
    container.register(NodeA, lambda sp: NodeA(sp.resolve(NodeB)), ServiceLifetime.TRANSIENT)
    container.register(NodeB, lambda sp: NodeB(sp.resolve(NodeA)), ServiceLifetime.TRANSIENT)

    with pytest.raises(CircularDependencyError) as exc_info:
        container.resolve(NodeA)
    assert "NodeA -> NodeB -> NodeA" in str(exc_info.value)

def test_scoped_resolution_without_scope_raises_error():
    container = DIContainer()
    container.register(ScopedDep, lambda sp: ScopedDep(), ServiceLifetime.SCOPED)

    with pytest.raises(ScopeRequiredError):
        container.resolve(ScopedDep)

def test_accessing_disposed_scope_raises_error():
    container = DIContainer()
    container.register(ScopedDep, lambda sp: ScopedDep(), ServiceLifetime.SCOPED)
    scope = container.create_scope()
    scope.dispose()
    with pytest.raises(DisposedScopeError):
        scope.resolve(ScopedDep)
'''

    diff_record = StructuredDifficultyRecord(
        task_id=task_id,
        tier=tier,
        domain_family=domain_family,
        affected_files_count=3,
        relevant_modules_count=3,
        dependency_graph_characteristics="Hierarchical dependency injection tree with cyclic DFS checks and scope contexts",
        cross_boundary_contracts="Lifetime enum categorization, scope cache lookups, circular graph detection chains",
        state_concurrency_requirements="Scope lifetime isolation and deterministic cleanup on scope exit",
        expected_reasoning_horizon="Recursive dependency resolution, cycle tracking via ancestor call chains, scope disposal cascades",
        expected_non_local_failure_modes="Fixing scope context without cycle detection in container causes recursion overflows; fixing lifetime enum without scope cache stores scoped instances globally",
        why_int5_alone_insufficient="Requires non-local integration of scope contexts, dependency recursion chains, and descriptor registration",
        why_not_merely_more_tokens="Requires rigorous graph traversal cycle detection and scope-isolated lifetime semantics across 3 cooperating modules",
    )

    initial_files = {
        "src/service_descriptor.py": desc_init,
        "src/scope_context.py": scope_init,
        "src/di_container.py": di_init,
    }
    reference_solution = {
        "src/service_descriptor.py": desc_ref,
        "src/scope_context.py": scope_ref,
        "src/di_container.py": di_ref,
    }

    return CandidateTaskPackage(
        task_id=task_id,
        title="Dependency Injection Container with Scope Lifecycle Guards and Cycle Detection",
        tier=tier,
        domain_family=domain_family,
        description="Implement hierarchical dependency injection container with transient/singleton/scoped lifecycles, circular dependency detection, and scope disposal.",
        acceptance_criteria=(
            "Transient registrations yield fresh instances upon each resolution",
            "Singleton registrations yield identical instances across scopes",
            "Scoped registrations yield identical instances within a scope context and distinct instances across different scopes",
            "Disposing a scope context executes cleanup on scoped instances",
        ),
        invariant_criteria=(
            "Unregistered service types raise ServiceNotFoundError",
            "Cyclic dependencies in registration graphs raise CircularDependencyError",
            "Resolving scoped services without an active ScopeContext raises ScopeRequiredError",
            "Accessing services from a disposed scope raises DisposedScopeError",
        ),
        initial_files=initial_files,
        reference_solution=reference_solution,
        test_acceptance_code=test_acceptance,
        test_invariants_code=test_invariants,
        difficulty_record=diff_record,
        expected_files=("src/service_descriptor.py", "src/scope_context.py", "src/di_container.py"),
        verification_command="python -m pytest tests/test_acceptance.py tests/test_invariants.py",
    )


def build_candidate_33() -> CandidateTaskPackage:
    """Tier 1: Hierarchical Log Redaction Filter & Severity Threshold Cascade (3 files)."""
    task_id = "p8e-calibration-33"
    tier = "Tier 1"
    domain_family = "Telemetry & Structural Observability"

    redact_init = '''"""Redaction policies matching sensitive tokens and dictionary keys."""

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
'''

    format_init = '''"""Log record formatter outputting structured JSON with recursive redaction."""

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
'''

    logger_init = '''"""Cascade logger with severity threshold filtering and parent propagation."""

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

    def log(self, level: LogLevel, message: str, context: dict | None = None) -> None:
        # Defect: ignores severity threshold filtering, logs everything
        formatted = self.formatter.format_record(level.name, message, context)
        self.captured_logs.append(formatted)
        if self.parent:
            self.parent.log(level, message, context)
'''

    redact_ref = '''"""Redaction policies matching sensitive tokens and dictionary keys."""

import re

class RedactionError(Exception):
    pass

class InvalidPatternError(RedactionError):
    pass

class RedactionPolicy:
    def __init__(self, sensitive_keys: list[str] | None = None, patterns: list[str] | None = None):
        self.sensitive_keys = set(k.lower() for k in (sensitive_keys or ["password", "token", "secret", "api_key", "ssn"]))
        self.patterns: list[re.Pattern] = []
        for p in (patterns or [r"bearer\s+[A-Za-z0-9\-_\.]+", r"\b\d{3}-\d{2}-\d{4}\b"]):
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
'''

    format_ref = '''"""Log record formatter outputting structured JSON with recursive redaction."""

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
'''

    logger_ref = '''"""Cascade logger with severity threshold filtering and parent propagation."""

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
'''

    test_acceptance = '''"""Acceptance tests for Cascade Logger and Structured Redaction."""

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
'''

    test_invariants = '''"""Invariant boundary tests for Redaction Policy and Logger."""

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
'''

    diff_record = StructuredDifficultyRecord(
        task_id=task_id,
        tier=tier,
        domain_family=domain_family,
        affected_files_count=3,
        relevant_modules_count=3,
        dependency_graph_characteristics="Hierarchical logger cascade: RedactionPolicy <- LogRecordFormatter <- CascadeLogger",
        cross_boundary_contracts="Case-insensitive redaction matching, recursive JSON sanitization traversal, threshold level filtering",
        state_concurrency_requirements="Synchronous log capture buffer and deterministic parent propagation",
        expected_reasoning_horizon="Recursive tree traversal for data sanitization, regex substitution, multi-node logger threshold propagation",
        expected_non_local_failure_modes="Fixing regex redaction without recursive JSON traversal leaves nested keys unmasked; fixing threshold in logger leaves formatter leaking sensitive strings",
        why_int5_alone_insufficient="Requires simultaneous coordination across regex masking rules, JSON serializer traversal, and threshold cascade trees",
        why_not_merely_more_tokens="Requires rigorous case-insensitive security redaction and hierarchical threshold guarantees across 3 coupled modules",
    )

    initial_files = {
        "src/redaction_policy.py": redact_init,
        "src/log_record_formatter.py": format_init,
        "src/cascade_logger.py": logger_init,
    }
    reference_solution = {
        "src/redaction_policy.py": redact_ref,
        "src/log_record_formatter.py": format_ref,
        "src/cascade_logger.py": logger_ref,
    }

    return CandidateTaskPackage(
        task_id=task_id,
        title="Hierarchical Log Redaction Filter and Severity Threshold Cascade",
        tier=tier,
        domain_family=domain_family,
        description="Implement regex pattern masking, recursive dictionary sanitization, structured log record formatting, and hierarchical logger threshold propagation.",
        acceptance_criteria=(
            "Sensitive tokens and configured dictionary keys are replaced with redaction masks",
            "Nested dictionary structures are recursively sanitized without mutating original input payloads",
            "Log records format correctly into structured JSON strings with timestamps and metadata",
            "Parent logger records and child logger records propagate along the hierarchy respecting thresholds",
        ),
        invariant_criteria=(
            "Malformed log records with empty messages or invalid levels raise InvalidLogRecordError",
            "Unknown log level strings raise InvalidLogLevelError",
            "Sub-threshold records are discarded deterministically without invocation of redaction or emission handlers",
        ),
        initial_files=initial_files,
        reference_solution=reference_solution,
        test_acceptance_code=test_acceptance,
        test_invariants_code=test_invariants,
        difficulty_record=diff_record,
        expected_files=("src/redaction_policy.py", "src/log_record_formatter.py", "src/cascade_logger.py"),
        verification_command="python -m pytest tests/test_acceptance.py tests/test_invariants.py",
    )


def build_candidate_34() -> CandidateTaskPackage:
    """Tier 1: HTTP Content Negotiation Matrix with Quality Factor Resolution (3 files)."""
    task_id = "p8e-calibration-34"
    tier = "Tier 1"
    domain_family = "HTTP Protocols & Header Negotiation"

    media_init = '''"""HTTP Media Type representation with quality factors and specificity scoring."""

class MediaTypeError(Exception):
    pass

class MalformedMediaTypeError(MediaTypeError):
    pass

class MediaType:
    def __init__(self, type_str: str, subtype_str: str, q: float = 1.0):
        self.type_str = type_str.lower()
        self.subtype_str = subtype_str.lower()
        self.q = q

    @classmethod
    def parse(cls, header_entry: str) -> "MediaType":
        # Defect: ignores q parameter and returns fixed q=1.0
        parts = header_entry.split(";")
        raw = parts[0].strip()
        if "/" not in raw:
            raise MalformedMediaTypeError(f"Missing slash in mime {raw}")
        t, s = raw.split("/", 1)
        return cls(t, s, 1.0)

    @property
    def specificity(self) -> int:
        # Defect: all media types scored with equal specificity
        return 0
'''

    matrix_init = '''"""Quality factor resolution matrix matching accepted types against supported types."""

from src.media_type import MediaType

class QMatrixMatcher:
    @staticmethod
    def find_best_match(accepted: list[MediaType], supported: list[str]) -> str | None:
        # Defect: picks first supported type regardless of q or specificity
        if not supported or not accepted:
            return None
        return supported[0]
'''

    negotiator_init = '''"""Content negotiator facade handling Accept headers and 406 Not Acceptable."""

from src.media_type import MediaType
from src.q_matrix_matcher import QMatrixMatcher

class NotAcceptableError(Exception):
    pass

class ContentNegotiator:
    def __init__(self, supported_types: list[str]):
        self.supported_types = supported_types

    def negotiate(self, accept_header: str) -> str:
        # Defect: never raises NotAcceptableError on empty or incompatible headers
        if not accept_header.strip():
            return self.supported_types[0]
        entries = [e.strip() for e in accept_header.split(",") if e.strip()]
        parsed = [MediaType.parse(e) for e in entries]
        match = QMatrixMatcher.find_best_match(parsed, self.supported_types)
        return match or self.supported_types[0]
'''

    media_ref = '''"""HTTP Media Type representation with quality factors and specificity scoring."""

class MediaTypeError(Exception):
    pass

class MalformedMediaTypeError(MediaTypeError):
    pass

class MediaType:
    def __init__(self, type_str: str, subtype_str: str, q: float = 1.0, params: dict[str, str] | None = None):
        self.type_str = type_str.lower()
        self.subtype_str = subtype_str.lower()
        self.q = q
        self.params = params or {}

    @classmethod
    def parse(cls, header_entry: str) -> "MediaType":
        parts = [p.strip() for p in header_entry.split(";")]
        raw_mime = parts[0]
        if "/" not in raw_mime:
            raise MalformedMediaTypeError(f"Invalid media type syntax '{raw_mime}': missing '/'")

        t, s = raw_mime.split("/", 1)
        t = t.strip()
        s = s.strip()
        if not t or not s:
            raise MalformedMediaTypeError(f"Empty type or subtype in '{raw_mime}'")

        q_val = 1.0
        extra_params = {}

        for p in parts[1:]:
            if "=" not in p:
                continue
            k, v = p.split("=", 1)
            k = k.strip().lower()
            v = v.strip().strip('"')
            if k == "q":
                try:
                    q_val = float(v)
                    if q_val < 0.0 or q_val > 1.0:
                        raise MalformedMediaTypeError(f"Quality factor q must be between 0.0 and 1.0, got {q_val}")
                except ValueError:
                    raise MalformedMediaTypeError(f"Invalid quality factor value '{v}'")
            else:
                extra_params[k] = v

        return cls(t, s, q=q_val, params=extra_params)

    @property
    def specificity(self) -> int:
        if self.type_str == "*" and self.subtype_str == "*":
            return 0
        if self.subtype_str == "*":
            return 1
        return 2 + len(self.params)

    def matches(self, supported_mime: str) -> bool:
        if "/" not in supported_mime:
            return False
        sup_t, sup_s = supported_mime.lower().split("/", 1)
        if self.type_str != "*" and self.type_str != sup_t:
            return False
        if self.subtype_str != "*" and self.subtype_str != sup_s:
            return False
        return True
'''

    matrix_ref = '''"""Quality factor resolution matrix matching accepted types against supported types."""

from src.media_type import MediaType

class QMatrixMatcher:
    @staticmethod
    def find_best_match(accepted: list[MediaType], supported: list[str]) -> str | None:
        best_type = None
        best_tuple = (-1.0, -1, -1)  # (q, specificity, -server_index)

        for s_idx, sup in enumerate(supported):
            for acc in accepted:
                if acc.q <= 0.0:
                    continue  # Explicitly rejected type
                if acc.matches(sup):
                    score = (acc.q, acc.specificity, -s_idx)
                    if score > best_tuple:
                        best_tuple = score
                        best_type = sup

        return best_type
'''

    negotiator_ref = '''"""Content negotiator facade handling Accept headers and 406 Not Acceptable."""

from src.media_type import MediaType
from src.q_matrix_matcher import QMatrixMatcher

class NotAcceptableError(Exception):
    pass

class ContentNegotiator:
    def __init__(self, supported_types: list[str]):
        if not supported_types:
            raise ValueError("Supported types list cannot be empty")
        self.supported_types = supported_types

    def negotiate(self, accept_header: str | None) -> str:
        if accept_header is None or not accept_header.strip():
            # Missing or empty header defaults to first supported server type
            return self.supported_types[0]

        entries = [e.strip() for e in accept_header.split(",") if e.strip()]
        if not entries:
            return self.supported_types[0]

        parsed = [MediaType.parse(e) for e in entries]
        match = QMatrixMatcher.find_best_match(parsed, self.supported_types)

        if match is None:
            raise NotAcceptableError(
                f"No acceptable media type found for Accept: '{accept_header}'. Supported: {self.supported_types}"
            )
        return match
'''

    test_acceptance = '''"""Acceptance test suite for HTTP Content Negotiation."""

import pytest
from src.content_negotiator import ContentNegotiator

def test_exact_preferred_media_type():
    negotiator = ContentNegotiator(["application/json", "text/html", "application/xml"])
    res = negotiator.negotiate("text/html;q=0.9, application/json;q=0.8")
    assert res == "text/html"

def test_quality_factor_weighting_with_wildcards():
    negotiator = ContentNegotiator(["application/json", "text/html", "image/png"])
    # Full wildcard at q=0.5, text wildcard at q=0.7, json at q=0.9
    header = "*/*;q=0.5, text/*;q=0.7, application/json;q=0.9"
    res = negotiator.negotiate(header)
    assert res == "application/json"

def test_specificity_tie_breaking():
    negotiator = ContentNegotiator(["text/html", "text/plain"])
    # text/html is more specific than text/* even at same q
    header = "text/*;q=0.8, text/html;q=0.8"
    res = negotiator.negotiate(header)
    assert res == "text/html"

def test_empty_accept_defaults_to_first_supported():
    negotiator = ContentNegotiator(["application/json", "text/html"])
    assert negotiator.negotiate("") == "application/json"
    assert negotiator.negotiate(None) == "application/json"
'''

    test_invariants = '''"""Invariant boundary tests for Content Negotiation."""

import pytest
from src.media_type import MediaType, MalformedMediaTypeError
from src.content_negotiator import ContentNegotiator, NotAcceptableError

def test_malformed_media_type_syntax_rejected():
    with pytest.raises(MalformedMediaTypeError):
        MediaType.parse("invalid_mime_without_slash")

def test_out_of_range_quality_factor_rejected():
    with pytest.raises(MalformedMediaTypeError):
        MediaType.parse("application/json;q=1.5")

def test_incompatible_media_types_raise_not_acceptable():
    negotiator = ContentNegotiator(["application/json", "application/xml"])
    with pytest.raises(NotAcceptableError):
        negotiator.negotiate("image/jpeg, audio/mp3")

def test_explicitly_rejected_quality_factor_zero():
    negotiator = ContentNegotiator(["application/json"])
    with pytest.raises(NotAcceptableError):
        negotiator.negotiate("application/json;q=0.0")
'''

    diff_record = StructuredDifficultyRecord(
        task_id=task_id,
        tier=tier,
        domain_family=domain_family,
        affected_files_count=3,
        relevant_modules_count=3,
        dependency_graph_characteristics="Hierarchical evaluation pipeline: MediaType <- QMatrixMatcher <- ContentNegotiator",
        cross_boundary_contracts="Quality factor float parsing and scoring, specificity weight tuples, HTTP 406 rejection triggers",
        state_concurrency_requirements="Stateless determinism and strict RFC 7231 content negotiation precedence",
        expected_reasoning_horizon="Mime parameter parsing, wildcard match hierarchy, tuple sorting on (q, specificity, server_pref)",
        expected_non_local_failure_modes="Fixing quality parsing without specificity ranking breaks wildcard tie-breakers; fixing negotiator fallback without QMatrix match logic causes 406 errors on valid wildcards",
        why_int5_alone_insufficient="Requires cohesive multi-file coordination across RFC 7231 header parsing, matrix preference scoring, and rejection signaling",
        why_not_merely_more_tokens="Demands exact adherence to specificity ranking and quality factor bounds across 3 coupled modules",
    )

    initial_files = {
        "src/media_type.py": media_init,
        "src/q_matrix_matcher.py": matrix_init,
        "src/content_negotiator.py": negotiator_init,
    }
    reference_solution = {
        "src/media_type.py": media_ref,
        "src/q_matrix_matcher.py": matrix_ref,
        "src/content_negotiator.py": negotiator_ref,
    }

    return CandidateTaskPackage(
        task_id=task_id,
        title="HTTP Content Negotiation Matrix with Quality Factor Resolution and Wildcard Specificity",
        tier=tier,
        domain_family=domain_family,
        description="Implement RFC 7231 HTTP Accept header media type parser, matrix quality matcher with wildcard specificity scoring, and server content negotiator.",
        acceptance_criteria=(
            "Accept headers parse into structured MediaType instances with type, subtype, and quality factors",
            "Exact media type matches take precedence over subtype wildcards and universal wildcards",
            "Quality factors weight preferences accurately and select the optimal server-supported representation",
        ),
        invariant_criteria=(
            "Malformed Accept header tokens raise MalformedMediaTypeError",
            "Quality factors outside 0.0 to 1.0 range raise InvalidQualityFactorError",
            "Zero quality (q=0) explicitly excludes matching types from consideration",
            "Unmatchable client requests raise NotAcceptableError (HTTP 406)",
        ),
        initial_files=initial_files,
        reference_solution=reference_solution,
        test_acceptance_code=test_acceptance,
        test_invariants_code=test_invariants,
        difficulty_record=diff_record,
        expected_files=("src/media_type.py", "src/q_matrix_matcher.py", "src/content_negotiator.py"),
        verification_command="python -m pytest tests/test_acceptance.py tests/test_invariants.py",
    )


def build_candidate_35() -> CandidateTaskPackage:
    """Tier 2: Consistent Hash Ring with Virtual Nodes, Partition Routing & Replica Placement (4 files)."""
    task_id = "p8e-calibration-35"
    tier = "Tier 2"
    domain_family = "Distributed Systems & Partition Routing"

    vnode_init = '''"""Virtual node representation with deterministic token generation."""

import hashlib

class InvalidNodeError(Exception):
    pass

class VirtualNode:
    def __init__(self, node_id: str, replica_idx: int):
        self.node_id = node_id
        self.replica_idx = replica_idx

    @property
    def token(self) -> int:
        # Defect: non-deterministic built-in hash() causes partition drift
        return hash(f"{self.node_id}:{self.replica_idx}") & 0xFFFFFFFF
'''

    ring_init = '''"""Sorted consistent hash ring with binary search token lookup."""

import bisect
from src.virtual_node import VirtualNode

class RingError(Exception):
    pass

class EmptyRingError(RingError):
    pass

class DuplicateNodeError(RingError):
    pass

class HashRing:
    def __init__(self, vnodes_per_node: int = 50):
        self.vnodes_per_node = vnodes_per_node
        self._vnodes: list[VirtualNode] = []
        self._tokens: list[int] = []
        self._physical_nodes: set[str] = set()

    def add_node(self, node_id: str) -> None:
        if node_id in self._physical_nodes:
            raise DuplicateNodeError(f"Node {node_id} already registered")
        self._physical_nodes.add(node_id)
        for i in range(self.vnodes_per_node):
            vn = VirtualNode(node_id, i)
            self._vnodes.append(vn)
            self._tokens.append(vn.token)
        self._tokens.sort()

    def get_vnode_for_hash(self, key_hash: int) -> VirtualNode:
        # Defect: missing wrap-around on ring overflow
        if not self._tokens:
            raise EmptyRingError("Hash ring is empty")
        idx = bisect.bisect_right(self._tokens, key_hash)
        return self._vnodes[idx]  # Raises IndexError when idx == len
'''

    router_init = '''"""Partition replica router placing distinct physical replicas clockwise."""

from src.hash_ring import HashRing

class InsufficientNodesError(Exception):
    pass

class ReplicaRouter:
    def __init__(self, ring: HashRing):
        self.ring = ring

    def route_key(self, key_hash: int, replica_count: int = 3) -> list[str]:
        # Defect: selects consecutive virtual nodes without deduplicating physical nodes
        vn = self.ring.get_vnode_for_hash(key_hash)
        return [vn.node_id] * replica_count
'''

    coord_init = '''"""Cluster partition coordinator calculating key migration on topology change."""

import hashlib
from src.hash_ring import HashRing
from src.replica_router import ReplicaRouter

class PartitionCoordinator:
    def __init__(self, vnodes_per_node: int = 50):
        self.ring = HashRing(vnodes_per_node)
        self.router = ReplicaRouter(self.ring)

    def hash_key(self, key: str) -> int:
        h = hashlib.sha256(key.encode("utf-8")).digest()
        return int.from_bytes(h[:4], "big")

    def register_node(self, node_id: str) -> None:
        self.ring.add_node(node_id)

    def route(self, key: str, replica_count: int = 3) -> list[str]:
        h = self.hash_key(key)
        return self.router.route_key(h, replica_count)

    def plan_migration(self, departing_node: str, sample_keys: list[str], replica_count: int = 3) -> dict[str, list[str]]:
        # Defect: returns empty migration mapping
        return {}
'''

    vnode_ref = '''"""Virtual node representation with deterministic token generation."""

import hashlib

class InvalidNodeError(Exception):
    pass

class VirtualNode:
    def __init__(self, node_id: str, replica_idx: int):
        if not node_id.strip():
            raise InvalidNodeError("Node ID cannot be empty")
        if replica_idx < 0:
            raise InvalidNodeError("Replica index cannot be negative")
        self.node_id = node_id
        self.replica_idx = replica_idx
        # Deterministic 32-bit token
        digest = hashlib.sha256(f"{self.node_id}:{self.replica_idx}".encode("utf-8")).digest()
        self._token = int.from_bytes(digest[:4], "big")

    @property
    def token(self) -> int:
        return self._token
'''

    ring_ref = '''"""Sorted consistent hash ring with binary search token lookup."""

import bisect
from src.virtual_node import VirtualNode

class RingError(Exception):
    pass

class EmptyRingError(RingError):
    pass

class DuplicateNodeError(RingError):
    pass

class HashRing:
    def __init__(self, vnodes_per_node: int = 50):
        self.vnodes_per_node = vnodes_per_node
        self._token_to_vnode: dict[int, VirtualNode] = {}
        self._tokens: list[int] = []
        self._physical_nodes: set[str] = set()

    @property
    def physical_nodes(self) -> set[str]:
        return set(self._physical_nodes)

    def add_node(self, node_id: str) -> None:
        if node_id in self._physical_nodes:
            raise DuplicateNodeError(f"Node '{node_id}' already registered")
        self._physical_nodes.add(node_id)
        for i in range(self.vnodes_per_node):
            vn = VirtualNode(node_id, i)
            self._token_to_vnode[vn.token] = vn
            self._tokens.append(vn.token)
        self._tokens.sort()

    def remove_node(self, node_id: str) -> None:
        if node_id not in self._physical_nodes:
            return
        self._physical_nodes.remove(node_id)
        to_del = [tok for tok, vn in self._token_to_vnode.items() if vn.node_id == node_id]
        for tok in to_del:
            del self._token_to_vnode[tok]
            self._tokens.remove(tok)

    def get_token_index(self, key_hash: int) -> int:
        if not self._tokens:
            raise EmptyRingError("Hash ring is empty")
        idx = bisect.bisect_right(self._tokens, key_hash)
        if idx >= len(self._tokens):
            return 0  # Wrap-around clockwise to beginning of ring
        return idx

    def get_vnode_at_index(self, idx: int) -> VirtualNode:
        wrapped_idx = idx % len(self._tokens)
        tok = self._tokens[wrapped_idx]
        return self._token_to_vnode[tok]

    def total_tokens(self) -> int:
        return len(self._tokens)
'''

    router_ref = '''"""Partition replica router placing distinct physical replicas clockwise."""

from src.hash_ring import HashRing

class InsufficientNodesError(Exception):
    pass

class ReplicaRouter:
    def __init__(self, ring: HashRing):
        self.ring = ring

    def route_key(self, key_hash: int, replica_count: int = 3) -> list[str]:
        if len(self.ring.physical_nodes) < replica_count:
            raise InsufficientNodesError(
                f"Requested {replica_count} replicas but only {len(self.ring.physical_nodes)} physical nodes registered"
            )

        start_idx = self.ring.get_token_index(key_hash)
        selected_nodes: list[str] = []
        curr_idx = start_idx
        steps = 0
        total_tokens = self.ring.total_tokens()

        while len(selected_nodes) < replica_count and steps < total_tokens:
            vn = self.ring.get_vnode_at_index(curr_idx)
            if vn.node_id not in selected_nodes:
                selected_nodes.append(vn.node_id)
            curr_idx += 1
            steps += 1

        if len(selected_nodes) < replica_count:
            raise InsufficientNodesError("Unable to satisfy distinct replica placement")
        return selected_nodes
'''

    coord_ref = '''"""Cluster partition coordinator calculating key migration on topology change."""

import hashlib
from src.hash_ring import HashRing
from src.replica_router import ReplicaRouter

class PartitionCoordinator:
    def __init__(self, vnodes_per_node: int = 50):
        self.vnodes_per_node = vnodes_per_node
        self.ring = HashRing(vnodes_per_node)
        self.router = ReplicaRouter(self.ring)

    def hash_key(self, key: str) -> int:
        h = hashlib.sha256(key.encode("utf-8")).digest()
        return int.from_bytes(h[:4], "big")

    def register_node(self, node_id: str) -> None:
        self.ring.add_node(node_id)

    def unregister_node(self, node_id: str) -> None:
        self.ring.remove_node(node_id)

    def route(self, key: str, replica_count: int = 3) -> list[str]:
        h = self.hash_key(key)
        return self.router.route_key(h, replica_count)

    def plan_migration(self, departing_node: str, sample_keys: list[str], replica_count: int = 3) -> dict[str, list[str]]:
        # Map each key to its pre-departure replica set
        before_routes = {k: self.route(k, replica_count) for k in sample_keys}
        # Simulate departure
        self.unregister_node(departing_node)
        # Map each key to its post-departure replica set
        after_routes = {k: self.route(k, replica_count) for k in sample_keys}
        # Re-add departing node to restore state
        self.register_node(departing_node)

        # Migration mapping: new_target_node -> list of keys that it now hosts
        migrations: dict[str, list[str]] = {}
        for k in sample_keys:
            if departing_node in before_routes[k]:
                new_nodes = set(after_routes[k]) - set(before_routes[k])
                for target in new_nodes:
                    migrations.setdefault(target, []).append(k)
        return migrations
'''

    test_acceptance = '''"""Acceptance tests for Consistent Hash Ring and Partition Router."""

import pytest
from src.partition_coordinator import PartitionCoordinator

def test_ring_routing_with_wrap_around():
    coord = PartitionCoordinator(vnodes_per_node=20)
    coord.register_node("node-1")
    coord.register_node("node-2")
    coord.register_node("node-3")

    # Route keys and ensure each gets distinct physical nodes
    keys = [f"user_session_{i}" for i in range(50)]
    for k in keys:
        replicas = coord.route(k, replica_count=3)
        assert len(replicas) == 3
        # Must be strictly distinct physical nodes
        assert len(set(replicas)) == 3
        assert set(replicas) == {"node-1", "node-2", "node-3"}

def test_partition_migration_planning_on_node_departure():
    coord = PartitionCoordinator(vnodes_per_node=20)
    coord.register_node("node-A")
    coord.register_node("node-B")
    coord.register_node("node-C")
    coord.register_node("node-D")

    sample_keys = [f"object_key_{i}" for i in range(100)]
    migration = coord.plan_migration("node-A", sample_keys, replica_count=3)

    # Departing node A's keys must be redistributed to remaining nodes (B, C, D)
    assert "node-A" not in migration
    for target_node, keys in migration.items():
        assert target_node in {"node-B", "node-C", "node-D"}
        assert len(keys) > 0
'''

    test_invariants = '''"""Invariant boundary tests for Hash Ring and Router."""

import pytest
from src.virtual_node import VirtualNode, InvalidNodeError
from src.hash_ring import HashRing, EmptyRingError, DuplicateNodeError
from src.replica_router import ReplicaRouter, InsufficientNodesError

def test_empty_ring_raises_error():
    ring = HashRing()
    with pytest.raises(EmptyRingError):
        ring.get_token_index(12345)

def test_duplicate_node_registration_rejected():
    ring = HashRing()
    ring.add_node("node-alpha")
    with pytest.raises(DuplicateNodeError):
        ring.add_node("node-alpha")

def test_insufficient_nodes_for_requested_replicas():
    ring = HashRing(vnodes_per_node=10)
    ring.add_node("node-alpha")
    ring.add_node("node-beta")
    router = ReplicaRouter(ring)

    # Requesting 3 replicas with only 2 physical nodes must fail
    with pytest.raises(InsufficientNodesError):
        router.route_key(100, replica_count=3)

def test_invalid_virtual_node_rejected():
    with pytest.raises(InvalidNodeError):
        VirtualNode("", 0)
    with pytest.raises(InvalidNodeError):
        VirtualNode("valid-node", -1)
'''

    diff_record = StructuredDifficultyRecord(
        task_id=task_id,
        tier=tier,
        domain_family=domain_family,
        affected_files_count=4,
        relevant_modules_count=4,
        dependency_graph_characteristics="Ring topology with vnode token hashing, binary bisect search, and replica deduplication",
        cross_boundary_contracts="SHA-256 vnode token calculation, integer ring wrap-around, distinct replica set guarantees",
        state_concurrency_requirements="Deterministic token ordering, stateful node membership management, migration plan isolation",
        expected_reasoning_horizon="Virtual node dispersion on 32-bit integer ring, clockwise successor search with wrap-around, replica deduplication across collocated vnodes",
        expected_non_local_failure_modes="Fixing vnode hashing without ring wrap-around drops high-hash keys; fixing wrap-around without router physical deduplication assigns multiple replicas to the same physical server",
        why_int5_alone_insufficient="Demands cross-module synchronization across deterministic hashing, sorted ring search, physical node deduplication, and topology rebalancing",
        why_not_merely_more_tokens="Requires rigorous consistent hashing mathematical invariants across 4 coupled modules",
    )

    initial_files = {
        "src/virtual_node.py": vnode_init,
        "src/hash_ring.py": ring_init,
        "src/replica_router.py": router_init,
        "src/partition_coordinator.py": coord_init,
    }
    reference_solution = {
        "src/virtual_node.py": vnode_ref,
        "src/hash_ring.py": ring_ref,
        "src/replica_router.py": router_ref,
        "src/partition_coordinator.py": coord_ref,
    }

    return CandidateTaskPackage(
        task_id=task_id,
        title="Consistent Hash Ring with Virtual Nodes, Partition Routing, and Replica Placement",
        tier=tier,
        domain_family=domain_family,
        description="Implement consistent hashing ring with virtual node distribution, deterministic SHA-256 token hashing, multi-replica clockwise placement, and partition migration planning.",
        acceptance_criteria=(
            "Keys route deterministically to owning physical nodes via virtual node token placement",
            "Multi-replica routing returns distinct physical node assignments clockwise along the ring",
            "Departing nodes trigger precise migration plans reassigning only affected partition keys to remaining nodes",
        ),
        invariant_criteria=(
            "Routing requests on an empty hash ring raise EmptyRingError",
            "Registering duplicate node IDs raises DuplicateNodeError",
            "Requesting more replicas than available physical nodes raises InsufficientNodesError",
            "Empty or whitespace-only node identifiers raise InvalidNodeError",
        ),
        initial_files=initial_files,
        reference_solution=reference_solution,
        test_acceptance_code=test_acceptance,
        test_invariants_code=test_invariants,
        difficulty_record=diff_record,
        expected_files=("src/virtual_node.py", "src/hash_ring.py", "src/replica_router.py", "src/partition_coordinator.py"),
        verification_command="python -m pytest tests/test_acceptance.py tests/test_invariants.py",
    )


def build_candidate_36() -> CandidateTaskPackage:
    """Tier 3: Multi-Version Concurrency Control (MVCC) Storage Engine with Snapshot Isolation & Undo Log (5 files)."""
    task_id = "p8e-calibration-36"
    tier = "Tier 3"
    domain_family = "Database Internals & Transaction Isolation"

    tx_init = '''"""Transaction context tracking read timestamp, active snapshot table, and write sets."""

from enum import Enum

class TransactionStatus(Enum):
    ACTIVE = 1
    COMMITTED = 2
    ABORTED = 3

class TransactionContext:
    def __init__(self, tx_id: int, read_ts: int, active_snapshots: set[int] | None = None):
        # Defect: ignores active snapshots table and writes directly without buffering
        self.tx_id = tx_id
        self.read_ts = read_ts
        self.active_snapshots = set()
        self.status = TransactionStatus.ACTIVE
        self.write_set: dict[str, str | None] = {}
'''

    version_init = '''"""Version record header storing revision timestamps and undo chain pointer."""

class VersionRecord:
    def __init__(self, key: str, value: str | None, created_tx: int, created_ts: int):
        self.key = key
        self.value = value
        self.created_tx = created_tx
        self.created_ts = created_ts
        self.deleted_tx: int | None = None
        self.deleted_ts: int | None = None
        # Defect: lacks undo chain linking pointer
        self.prev: "VersionRecord | None" = None
'''

    undo_init = '''"""Append-only undo log chaining version revisions for snapshot traversal."""

from src.version_record import VersionRecord

class UndoLog:
    def __init__(self):
        self._chains: dict[str, VersionRecord] = {}

    def get_latest(self, key: str) -> VersionRecord | None:
        return self._chains.get(key)

    def prepend_version(self, record: VersionRecord) -> None:
        # Defect: overwrites latest record in-place instead of linking previous version
        self._chains[record.key] = record

    def rollback_tx(self, tx_id: int) -> None:
        # Defect: leaves aborted transaction versions in the log
        pass
'''

    isolation_init = '''"""Snapshot isolation visibility rules and write-write conflict detection."""

from src.version_record import VersionRecord
from src.transaction_context import TransactionContext

class MVCCError(Exception):
    pass

class WriteConflictError(MVCCError):
    pass

class IsolationEngine:
    @staticmethod
    def is_visible(record: VersionRecord, tx: TransactionContext) -> bool:
        # Defect: dirty reads uncommitted writes from other transactions
        return True

    @staticmethod
    def check_write_conflict(latest: VersionRecord | None, tx: TransactionContext) -> None:
        # Defect: ignores write-write conflicts, allows silent overwrites
        pass
'''

    store_init = '''"""Central transactional MVCC store facade with snapshot isolation and vacuum."""

from src.transaction_context import TransactionContext, TransactionStatus
from src.version_record import VersionRecord
from src.undo_log import UndoLog
from src.isolation_engine import IsolationEngine, WriteConflictError

class MVCCStore:
    def __init__(self):
        self.undo_log = UndoLog()
        self._tx_counter = 0
        self._active_txs: dict[int, TransactionContext] = {}

    def begin(self) -> TransactionContext:
        self._tx_counter += 1
        tx = TransactionContext(self._tx_counter, self._tx_counter)
        self._active_txs[tx.tx_id] = tx
        return tx

    def read(self, tx: TransactionContext, key: str) -> str | None:
        rec = self.undo_log.get_latest(key)
        return rec.value if rec else None

    def write(self, tx: TransactionContext, key: str, value: str) -> None:
        tx.write_set[key] = value

    def commit(self, tx: TransactionContext) -> None:
        for k, v in tx.write_set.items():
            rec = VersionRecord(k, v, tx.tx_id, tx.read_ts)
            self.undo_log.prepend_version(rec)
        tx.status = TransactionStatus.COMMITTED
        self._active_txs.pop(tx.tx_id, None)

    def rollback(self, tx: TransactionContext) -> None:
        tx.status = TransactionStatus.ABORTED
        self._active_txs.pop(tx.tx_id, None)

    def vacuum(self) -> int:
        # Defect: dummy vacuum does nothing
        return 0
'''

    tx_ref = '''"""Transaction context tracking read timestamp, active snapshot table, and write sets."""

from enum import Enum

class TransactionStatus(Enum):
    ACTIVE = 1
    COMMITTED = 2
    ABORTED = 3

class TransactionContext:
    def __init__(self, tx_id: int, read_ts: int, active_snapshots: set[int] | None = None):
        self.tx_id = tx_id
        self.read_ts = read_ts
        self.active_snapshots = set(active_snapshots or [])
        self.status = TransactionStatus.ACTIVE
        self.write_set: dict[str, str | None] = {}
'''

    version_ref = '''"""Version record header storing revision timestamps and undo chain pointer."""

class VersionRecord:
    def __init__(self, key: str, value: str | None, created_tx: int, created_ts: int, prev: "VersionRecord | None" = None):
        self.key = key
        self.value = value
        self.created_tx = created_tx
        self.created_ts = created_ts
        self.deleted_tx: int | None = None
        self.deleted_ts: int | None = None
        self.prev = prev
'''

    undo_ref = '''"""Append-only undo log chaining version revisions for snapshot traversal."""

from src.version_record import VersionRecord

class UndoLog:
    def __init__(self):
        self._chains: dict[str, VersionRecord] = {}

    def get_latest(self, key: str) -> VersionRecord | None:
        return self._chains.get(key)

    def prepend_version(self, record: VersionRecord) -> None:
        old_latest = self._chains.get(record.key)
        record.prev = old_latest
        self._chains[record.key] = record

    def rollback_tx(self, tx_id: int) -> None:
        for k in list(self._chains.keys()):
            curr = self._chains[k]
            prev_node = None
            while curr is not None:
                if curr.created_tx == tx_id:
                    # Unwind this version
                    if prev_node is None:
                        self._chains[k] = curr.prev
                    else:
                        prev_node.prev = curr.prev
                    curr = curr.prev
                elif curr.deleted_tx == tx_id:
                    # Clear deletion mark
                    curr.deleted_tx = None
                    curr.deleted_ts = None
                    prev_node = curr
                    curr = curr.prev
                else:
                    prev_node = curr
                    curr = curr.prev
            if self._chains[k] is None:
                del self._chains[k]

    def prune_versions(self, min_active_ts: int) -> int:
        pruned_count = 0
        for k in list(self._chains.keys()):
            curr = self._chains[k]
            # Find the newest version committed strictly before min_active_ts
            # Everything older than this version is invisible to all active snapshots
            prev_seen = None
            found_visible_anchor = False
            while curr is not None:
                if curr.created_ts < min_active_ts:
                    if not found_visible_anchor:
                        found_visible_anchor = True
                        prev_seen = curr
                        curr = curr.prev
                    else:
                        # Dead version! Truncate the chain here
                        pruned_count += 1
                        prev_seen.prev = None
                        curr = None
                else:
                    prev_seen = curr
                    curr = curr.prev
        return pruned_count
'''

    isolation_ref = '''"""Snapshot isolation visibility rules and write-write conflict detection."""

from src.version_record import VersionRecord
from src.transaction_context import TransactionContext

class MVCCError(Exception):
    pass

class WriteConflictError(MVCCError):
    pass

class IsolationEngine:
    @staticmethod
    def is_visible(record: VersionRecord, tx: TransactionContext) -> bool:
        # Case 1: Created by current transaction itself
        if record.created_tx == tx.tx_id:
            # Visible unless deleted by current transaction
            return record.deleted_tx != tx.tx_id

        # Case 2: Created by a transaction that was active when this transaction began -> Invisible
        if record.created_tx in tx.active_snapshots:
            return False

        # Case 3: Created after this transaction's read timestamp -> Invisible
        if record.created_ts > tx.read_ts:
            return False

        # Case 4: Record was deleted
        if record.deleted_ts is not None:
            # If deleted by current transaction, invisible
            if record.deleted_tx == tx.tx_id:
                return False
            # If deleter was active at snapshot or committed after read_ts, delete is invisible (record remains visible)
            if record.deleted_tx in tx.active_snapshots or record.deleted_ts > tx.read_ts:
                return True
            # Otherwise, deletion is visible -> record is dead
            return False

        return True

    @staticmethod
    def check_write_conflict(latest: VersionRecord | None, tx: TransactionContext) -> None:
        if latest is None:
            return
        # First-committer-wins rule:
        # If latest committed version was committed after this transaction's read_ts, or created by concurrent tx
        if latest.created_tx != tx.tx_id:
            if latest.created_ts > tx.read_ts or latest.created_tx in tx.active_snapshots:
                raise WriteConflictError(
                    f"Write-write conflict on key '{latest.key}': updated by concurrent transaction {latest.created_tx}"
                )
            if latest.deleted_ts is not None and (latest.deleted_ts > tx.read_ts or latest.deleted_tx in tx.active_snapshots):
                raise WriteConflictError(
                    f"Write-write conflict on key '{latest.key}': deleted by concurrent transaction {latest.deleted_tx}"
                )
'''

    store_ref = '''"""Central transactional MVCC store facade with snapshot isolation and vacuum."""

from src.transaction_context import TransactionContext, TransactionStatus
from src.version_record import VersionRecord
from src.undo_log import UndoLog
from src.isolation_engine import IsolationEngine, WriteConflictError

class MVCCStore:
    def __init__(self):
        self.undo_log = UndoLog()
        self._tx_counter = 0
        self._active_txs: dict[int, TransactionContext] = {}

    def begin(self) -> TransactionContext:
        self._tx_counter += 1
        active_ids = set(self._active_txs.keys())
        tx = TransactionContext(self._tx_counter, self._tx_counter, active_snapshots=active_ids)
        self._active_txs[tx.tx_id] = tx
        return tx

    def read(self, tx: TransactionContext, key: str) -> str | None:
        # Check transaction's own buffered writes first
        if key in tx.write_set:
            return tx.write_set[key]

        # Traverse undo log chain for snapshot visibility
        curr = self.undo_log.get_latest(key)
        while curr is not None:
            if IsolationEngine.is_visible(curr, tx):
                return curr.value
            curr = curr.prev
        return None

    def write(self, tx: TransactionContext, key: str, value: str | None) -> None:
        latest = self.undo_log.get_latest(key)
        IsolationEngine.check_write_conflict(latest, tx)
        tx.write_set[key] = value

    def commit(self, tx: TransactionContext) -> None:
        self._tx_counter += 1
        commit_ts = self._tx_counter
        # Re-check write-write conflict at commit boundary
        for k in tx.write_set.keys():
            latest = self.undo_log.get_latest(k)
            IsolationEngine.check_write_conflict(latest, tx)

        for k, v in tx.write_set.items():
            old_rec = self.undo_log.get_latest(k)
            if v is None:
                # Soft delete
                if old_rec:
                    old_rec.deleted_tx = tx.tx_id
                    old_rec.deleted_ts = commit_ts
            else:
                new_rec = VersionRecord(k, v, tx.tx_id, commit_ts)
                self.undo_log.prepend_version(new_rec)

        tx.status = TransactionStatus.COMMITTED
        self._active_txs.pop(tx.tx_id, None)

    def rollback(self, tx: TransactionContext) -> None:
        tx.write_set.clear()
        self.undo_log.rollback_tx(tx.tx_id)
        tx.status = TransactionStatus.ABORTED
        self._active_txs.pop(tx.tx_id, None)

    def vacuum(self) -> int:
        if not self._active_txs:
            min_active_ts = self._tx_counter + 1
        else:
            min_active_ts = min(tx.read_ts for tx in self._active_txs.values())
        return self.undo_log.prune_versions(min_active_ts)
'''

    test_acceptance = '''"""Acceptance test suite for MVCC Storage Engine and Snapshot Isolation."""

import pytest
from src.mvcc_store import MVCCStore

def test_snapshot_isolation_repeatable_read():
    store = MVCCStore()
    t_init = store.begin()
    store.write(t_init, "balance", "100")
    store.commit(t_init)

    # Transaction 1 starts: sees 100
    t1 = store.begin()
    assert store.read(t1, "balance") == "100"

    # Transaction 2 starts concurrently, modifies balance to 250 and commits
    t2 = store.begin()
    store.write(t2, "balance", "250")
    store.commit(t2)

    # Transaction 1 MUST still see 100 (repeatable read snapshot isolation)
    assert store.read(t1, "balance") == "100"
    store.commit(t1)

    # Transaction 3 starts after T2 committed: sees 250
    t3 = store.begin()
    assert store.read(t3, "balance") == "250"
    store.commit(t3)

def test_transaction_rollback_unwinds_writes():
    store = MVCCStore()
    t1 = store.begin()
    store.write(t1, "user_email", "alice@example.com")
    store.commit(t1)

    t2 = store.begin()
    store.write(t2, "user_email", "corrupted@example.com")
    store.rollback(t2)

    t3 = store.begin()
    assert store.read(t3, "user_email") == "alice@example.com"
    store.commit(t3)

def test_vacuum_prunes_obsolete_versions():
    store = MVCCStore()
    t1 = store.begin()
    store.write(t1, "stock", "10")
    store.commit(t1)

    t2 = store.begin()
    store.write(t2, "stock", "20")
    store.commit(t2)

    t3 = store.begin()
    store.write(t3, "stock", "30")
    store.commit(t3)

    # No active transactions: older versions (10, 20) are collected
    pruned = store.vacuum()
    assert pruned >= 1

    t4 = store.begin()
    assert store.read(t4, "stock") == "30"
    store.commit(t4)
'''

    test_invariants = '''"""Invariant boundary tests for MVCC and Conflict Detection."""

import pytest
from src.mvcc_store import MVCCStore
from src.isolation_engine import WriteConflictError

def test_write_write_conflict_raises_error():
    store = MVCCStore()
    t_setup = store.begin()
    store.write(t_setup, "account", "500")
    store.commit(t_setup)

    # T1 and T2 both start at snapshot with account=500
    t1 = store.begin()
    t2 = store.begin()

    # T1 writes and commits
    store.write(t1, "account", "600")
    store.commit(t1)

    # T2 attempts to write to the same key after T1 committed: must raise WriteConflictError
    with pytest.raises(WriteConflictError):
        store.write(t2, "account", "700")

def test_uncommitted_dirty_writes_never_visible_to_concurrent_read():
    store = MVCCStore()
    t1 = store.begin()
    store.write(t1, "secret_draft", "unreleased novel")

    t2 = store.begin()
    # T2 must not see T1's uncommitted write
    assert store.read(t2, "secret_draft") is None

    store.rollback(t1)
    store.commit(t2)
'''

    diff_record = StructuredDifficultyRecord(
        task_id=task_id,
        tier=tier,
        domain_family=domain_family,
        affected_files_count=5,
        relevant_modules_count=5,
        dependency_graph_characteristics="Multi-layered storage engine: TransactionContext, VersionRecord, UndoLog, IsolationEngine, MVCCStore",
        cross_boundary_contracts="Snapshot active transaction tables, undo chain pointer manipulation, first-committer-wins write-write conflict checks",
        state_concurrency_requirements="Snapshot isolation, repeatable reads, atomic commit timestamps, vacuum version pruning",
        expected_reasoning_horizon="Temporal visibility evaluation across 4-case matrix, undo log traversal, write set buffering, safe garbage collection",
        expected_non_local_failure_modes="Fixing visibility without undo log chaining causes snapshot read corruption; fixing write conflict without rollback cleanup leaves abandoned version pointers",
        why_int5_alone_insufficient="Demands simultaneous mastery of database isolation theory, temporal version graphs, conflict arbitration, and memory reclamation across 5 modules",
        why_not_merely_more_tokens="Requires exact adherence to Postgres/InnoDB style MVCC snapshot isolation semantics across 5 tightly coupled modules",
    )

    initial_files = {
        "src/transaction_context.py": tx_init,
        "src/version_record.py": version_init,
        "src/undo_log.py": undo_init,
        "src/isolation_engine.py": isolation_init,
        "src/mvcc_store.py": store_init,
    }
    reference_solution = {
        "src/transaction_context.py": tx_ref,
        "src/version_record.py": version_ref,
        "src/undo_log.py": undo_ref,
        "src/isolation_engine.py": isolation_ref,
        "src/mvcc_store.py": store_ref,
    }

    return CandidateTaskPackage(
        task_id=task_id,
        title="Multi-Version Concurrency Control (MVCC) Storage Engine with Snapshot Isolation and Undo Log",
        tier=tier,
        domain_family=domain_family,
        description="Implement multi-version concurrency control storage engine with transaction contexts, monotonic timestamps, undo log records, snapshot isolation visibility rules, and write-write conflict detection.",
        acceptance_criteria=(
            "Transactions read consistent snapshots based on read timestamps without seeing uncommitted or later writes",
            "Committed transactions update versions and write-ahead undo logs enabling rollback",
            "Concurrent writes to the same key trigger write-write conflict exceptions",
            "Aborted transactions roll back uncommitted changes cleanly restoration prior versions",
        ),
        invariant_criteria=(
            "Reading non-existent keys in a valid transaction raises KeyNotFoundError",
            "Operations on already committed or aborted transactions raise TransactionClosedError",
            "Writing to a key concurrently updated by another active transaction raises SerializationConflictError",
            "Corrupt or non-positive transaction IDs raise InvalidTransactionError",
        ),
        initial_files=initial_files,
        reference_solution=reference_solution,
        test_acceptance_code=test_acceptance,
        test_invariants_code=test_invariants,
        difficulty_record=diff_record,
        expected_files=(
            "src/transaction_context.py",
            "src/version_record.py",
            "src/undo_log.py",
            "src/isolation_engine.py",
            "src/mvcc_store.py",
        ),
        verification_command="python -m pytest tests/test_acceptance.py tests/test_invariants.py",
    )


def save_candidate_to_disk(package: CandidateTaskPackage, base_dir: str):
    cand_dir = os.path.join(base_dir, package.task_id)
    ws_dir = os.path.join(cand_dir, "workspace")
    oracle_dir = os.path.join(cand_dir, "oracle")

    os.makedirs(cand_dir, exist_ok=True)
    os.makedirs(ws_dir, exist_ok=True)
    os.makedirs(oracle_dir, exist_ok=True)

    spec_dict = package.to_manifest_dict()
    with open(os.path.join(cand_dir, "task_spec.json"), "w", encoding="utf-8") as f:
        json.dump(spec_dict, f, indent=2)

    with open(os.path.join(cand_dir, "difficulty_record.json"), "w", encoding="utf-8") as f:
        json.dump(package.difficulty_record.to_dict(), f, indent=2)

    for rel_path, content in package.initial_files.items():
        dest = os.path.join(ws_dir, rel_path)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "w", encoding="utf-8") as f:
            f.write(content)

    tests_dir = os.path.join(ws_dir, "tests")
    os.makedirs(tests_dir, exist_ok=True)
    with open(os.path.join(tests_dir, "test_acceptance.py"), "w", encoding="utf-8") as f:
        f.write(package.test_acceptance_code)
    with open(os.path.join(tests_dir, "test_invariants.py"), "w", encoding="utf-8") as f:
        f.write(package.test_invariants_code)

    for rel_path, content in package.reference_solution.items():
        dest = os.path.join(oracle_dir, rel_path)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "w", encoding="utf-8") as f:
            f.write(content)

    print(f"Saved candidate {package.task_id} to {cand_dir}")


def get_all_batch6_candidates() -> list[CandidateTaskPackage]:
    return [
        build_candidate_31(),
        build_candidate_32(),
        build_candidate_33(),
        build_candidate_34(),
        build_candidate_35(),
        build_candidate_36(),
    ]


def main():
    base_dir = "scratch/phase8e_authoring/candidates"
    cands = get_all_batch6_candidates()
    manifest = {
        "manifest_version": "1.0.0-Phase8E.7",
        "description": "Batch 6 calibration candidates (p8e-calibration-31 to 36)",
        "candidates": {},
    }
    for c in cands:
        save_candidate_to_disk(c, base_dir)
        manifest["candidates"][c.task_id] = c.to_manifest_dict()

    manifest_path = "scratch/phase8e_authoring/manifests/batch6_candidates_manifest.json"
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
    print(f"Saved batch 6 manifest to {manifest_path}")


if __name__ == "__main__":
    main()
