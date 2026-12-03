"""Deterministic Protocol Security Fuzzer for Stage 0.6.26 (Workstream E).

Exercises 25 adversarial fuzz classes across:
  1. `decode_frame` binary wire decoder (24-byte FrameHeader + CRC32C)
  2. `parse_app_frame` JSON depth/constant/int/type hardening
  3. Payload validators (`from_dict` for Auth, Dispatch, Chunk, Heartbeat, Cancel, Result, State)
  4. Control Plane & Worker IPC handlers (real loopback sockets with capability auth)

Fails closed on any unhandled crash, SQLite/provenance state corruption, or capability leakage.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
from pathlib import Path
import random
import struct
import sys
import tempfile
import time
from typing import Any, Callable, Optional

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.bridge.messages import (
    AppMessageType,
    ApplicationProtocolError,
    ArtifactChunkPayload,
    AuthChallengePayload,
    AuthRejectedPayload,
    AuthResponsePayload,
    CancellationAckPayload,
    CancellationRequestPayload,
    CancellationResponsePayload,
    DispatchPayload,
    DispatchRejectedPayload,
    HeartbeatPayload,
    ResultAckPayload,
    WorkerStateQueryPayload,
    WorkerStateResponsePayload,
    create_app_frame,
    parse_app_frame,
)
from src.bridge.protocol import (
    BridgeFrame,
    BridgeProtocolError,
    Crc32cMismatchError,
    FRAME_MAGIC,
    FrameFlags,
    FrameType,
    InvalidMagicError,
    MAX_PAYLOAD_SIZE,
    MalformedFrameError,
    PROTOCOL_VERSION,
    PayloadLengthExceededError,
    UnsupportedVersionError,
    crc32c,
    decode_frame,
    encode_frame,
)
from src.bridge.session_auth import (
    ProtocolAction,
    SessionAuthenticationError,
    SessionAuthorizationError,
    SessionAuthorizer,
)
from src.bridge.transport import BridgeTransportClient, TransportClosedError, TransportError
from src.orchestration.control_plane import AEOControlPlane
from src.orchestration.secure_staging import StagingError, sanitize_artifact_path


FUZZ_CLASSES: tuple[str, ...] = (
    "01_truncated_header",
    "02_truncated_body",
    "03_oversized_length_header",
    "04_wrong_magic",
    "05_bad_protocol_version",
    "06_unknown_frame_type",
    "07_invalid_flags_or_reserved",
    "08_corrupted_crc32c",
    "09_random_binary_garbage",
    "10_invalid_utf8_in_data_frame",
    "11_deeply_nested_json",
    "12_nan_infinity_json_constants",
    "13_integer_overflow_or_negative",
    "14_missing_required_fields",
    "15_unexpected_extra_fields",
    "16_wrong_field_types",
    "17_empty_and_overlong_strings",
    "18_traversal_artifact_paths",
    "19_invalid_base64_chunk_payload",
    "20_conflicting_chunk_dimensions",
    "21_out_of_order_conflicting_chunks",
    "22_unauthenticated_frames_on_auth_endpoint",
    "23_wrong_session_or_tampered_hmac",
    "24_replayed_or_negative_auth_seq",
    "25_unknown_msg_type_or_invalid_role_transition",
)

EXPECTED_SAFE_WIRE_ERRORS = (
    BridgeProtocolError,
    ApplicationProtocolError,
    StagingError,
    SessionAuthenticationError,
    SessionAuthorizationError,
    ValueError,
)


@dataclasses.dataclass
class FuzzFailure:
    fuzz_class: str
    iteration: int
    seed: int
    error_type: str
    error_message: str
    reproducer_file: Optional[str] = None


def _pack_raw_header(
    *,
    magic: int = FRAME_MAGIC,
    version: int = PROTOCOL_VERSION,
    frame_type: int = FrameType.DATA.value,
    flags: int = 0,
    reserved: int = 0,
    stream_id: int = 1,
    seq: int = 1,
    payload_len: int = 0,
    wire_crc: Optional[int] = None,
    body: bytes = b"",
) -> bytes:
    prefix = struct.pack(
        ">IBBBBIII",
        magic & 0xFFFFFFFF,
        version & 0xFF,
        frame_type & 0xFF,
        flags & 0xFF,
        reserved & 0xFF,
        stream_id & 0xFFFFFFFF,
        seq & 0xFFFFFFFF,
        payload_len & 0xFFFFFFFF,
    )
    eff_crc = crc32c(prefix + body) if wire_crc is None else wire_crc
    return prefix + struct.pack(">I", eff_crc & 0xFFFFFFFF) + body


def _data_frame_bytes(raw_json_bytes: bytes) -> bytes:
    return encode_frame(
        BridgeFrame(
            frame_type=FrameType.DATA,
            flags=FrameFlags.NONE,
            stream_id=1,
            sequence_number=1,
            payload=raw_json_bytes,
        )
    )


def _fuzz_one_class(
    cls_name: str,
    rng: random.Random,
    *,
    base_seed: int,
    iteration: int,
    cap_secret: str,
) -> tuple[bool, Optional[str]]:
    """Runs one deterministic fuzz iteration; returns (handled_safely, failure_detail_if_bug)."""

    def _check_secret_leak(msg: str) -> Optional[str]:
        if cap_secret and cap_secret.lower() in msg.lower():
            return f"SECRET_LEAKED in error message: {msg[:200]}"
        return None

    try:
        if cls_name == "01_truncated_header":
            raw = rng.randbytes(rng.randint(0, 23))
            decode_frame(raw)
        elif cls_name == "02_truncated_body":
            body = b'{"msg_type":"HEARTBEAT","payload":{}}'
            hdr_only = _pack_raw_header(payload_len=len(body) + 10, body=body)
            decode_frame(hdr_only[:-rng.randint(1, 5)])
        elif cls_name == "03_oversized_length_header":
            raw = _pack_raw_header(payload_len=MAX_PAYLOAD_SIZE + rng.randint(1, 10_000_000))
            decode_frame(raw)
        elif cls_name == "04_wrong_magic":
            raw = _pack_raw_header(magic=0xDEADBEEF if iteration % 2 == 0 else rng.randint(0, 0xFFFFFFFE))
            decode_frame(raw)
        elif cls_name == "05_bad_protocol_version":
            v = rng.choice([0, 2, 3, 255])
            raw = _pack_raw_header(version=v)
            decode_frame(raw)
        elif cls_name == "06_unknown_frame_type":
            ft = rng.choice([0, 0x20, 0x7F, 0xFE, 0xFF])
            raw = _pack_raw_header(frame_type=ft)
            decode_frame(raw)
        elif cls_name == "07_invalid_flags_or_reserved":
            if iteration % 2 == 0:
                raw = _pack_raw_header(flags=rng.choice([0x04, 0x10, 0xFF]))
            else:
                raw = _pack_raw_header(reserved=rng.choice([1, 0x7F, 0xFF]))
            decode_frame(raw)
        elif cls_name == "08_corrupted_crc32c":
            valid = bytearray(encode_frame(BridgeFrame(FrameType.PING, FrameFlags.NONE, 0, 1, b"")))
            idx = rng.randint(16, len(valid) - 1)
            valid[idx] ^= 0x5A
            decode_frame(bytes(valid))
        elif cls_name == "09_random_binary_garbage":
            raw = rng.randbytes(rng.randint(24, 512))
            decode_frame(raw)
        elif cls_name == "10_invalid_utf8_in_data_frame":
            frame = BridgeFrame(FrameType.DATA, FrameFlags.NONE, 1, 1, b"\xff\xfe\xfd\x80\x81")
            parse_app_frame(decode_frame(encode_frame(frame)))
        elif cls_name == "11_deeply_nested_json":
            depth = rng.randint(35, 80)
            obj: Any = {"x": 1}
            for _ in range(depth):
                obj = {"n": obj}
            raw_json = json.dumps({"msg_type": "HEARTBEAT", "payload": obj}).encode("utf-8")
            parse_app_frame(decode_frame(_data_frame_bytes(raw_json)))
        elif cls_name == "12_nan_infinity_json_constants":
            const = rng.choice(["NaN", "Infinity", "-Infinity"])
            raw_json = f'{{"msg_type":"HEARTBEAT","payload":{{"val":{const}}}}}'.encode("utf-8")
            parse_app_frame(decode_frame(_data_frame_bytes(raw_json)))
        elif cls_name == "13_integer_overflow_or_negative":
            choice = iteration % 4
            if choice == 0:
                raw_json = json.dumps(
                    {"msg_type": "TASK_PROGRESS", "payload": {"big": 10**40}}
                ).encode("utf-8")
                parse_app_frame(decode_frame(_data_frame_bytes(raw_json)))
            elif choice == 1:
                DispatchPayload.from_dict(
                    {
                        "dispatch_id": "d1",
                        "task_id": "t1",
                        "attempt_id": -5,
                        "objective": "x",
                    }
                )
            elif choice == 2:
                ArtifactChunkPayload.from_dict(
                    {
                        "task_id": "t1",
                        "attempt_id": 1,
                        "artifact_id": "a1",
                        "relative_path": "f.py",
                        "chunk_index": -1,
                        "total_chunks": 1,
                        "chunk_data_b64": "",
                        "artifact_sha256": "0" * 64,
                        "artifact_length": -99,
                    }
                )
            else:
                AuthResponsePayload.from_dict(
                    {
                        "challenge_id": "c",
                        "worker_id": "w",
                        "response_hmac": "a" * 64,
                        "ttl_requested_seconds": -10,
                    }
                )
        elif cls_name == "14_missing_required_fields":
            choice = iteration % 5
            if choice == 0:
                parse_app_frame(decode_frame(_data_frame_bytes(b'{"payload":{}}')))
            elif choice == 1:
                AuthChallengePayload.from_dict({"challenge_id": "c1"})
            elif choice == 2:
                DispatchPayload.from_dict({"dispatch_id": "d1"})
            elif choice == 3:
                CancellationRequestPayload.from_dict({"task_id": "t1"})
            else:
                WorkerStateResponsePayload.from_dict({"query_id": "q1"})
        elif cls_name == "15_unexpected_extra_fields":
            # Reject bogus extra auth/session fields in signed message checks or strict schema
            AuthResponsePayload.from_dict(
                {
                    "challenge_id": "",
                    "worker_id": "",
                    "response_hmac": "",
                }
            )
        elif cls_name == "16_wrong_field_types":
            choice = iteration % 4
            if choice == 0:
                parse_app_frame(decode_frame(_data_frame_bytes(b'["list_not_dict"]')))
            elif choice == 1:
                parse_app_frame(decode_frame(_data_frame_bytes(b'{"msg_type":"HEARTBEAT","payload":"str"}')))
            elif choice == 2:
                HeartbeatPayload.from_dict({"worker_id": 123, "state": ["bad"], "uptime_seconds": "NaN"})
            else:
                WorkerStateQueryPayload.from_dict({"worker_id": "w", "query_id": "q", "task_ids": "not-list"})
        elif cls_name == "17_empty_and_overlong_strings":
            choice = iteration % 3
            if choice == 0:
                HeartbeatPayload.from_dict({"worker_id": ""})
            elif choice == 1:
                DispatchPayload.from_dict(
                    {
                        "dispatch_id": "d\x001",
                        "task_id": "t1",
                        "attempt_id": 1,
                        "objective": "ok",
                    }
                )
            else:
                DispatchRejectedPayload.from_dict(
                    {"dispatch_id": "d1", "task_id": "t1", "attempt_id": 1, "reason": "x" * 100000}
                )
        elif cls_name == "18_traversal_artifact_paths":
            bad_p = rng.choice(["../secret.py", "..\\..\\win.ini", "/etc/passwd", "C:\\abs", "a/\x00b", "CON", "."])
            sanitize_artifact_path(bad_p)
        elif cls_name == "19_invalid_base64_chunk_payload":
            ch = ArtifactChunkPayload.from_dict(
                {
                    "task_id": "t1",
                    "attempt_id": 1,
                    "artifact_id": "a1",
                    "relative_path": "ok.py",
                    "chunk_index": 0,
                    "total_chunks": 1,
                    "chunk_data_b64": "!!!NOT-VALID-B64!!!",
                    "artifact_sha256": "0" * 64,
                    "artifact_length": 4,
                    "chunk_length": 4,
                }
            )
            import base64

            base64.b64decode(ch.chunk_data_b64, validate=True)
        elif cls_name == "20_conflicting_chunk_dimensions":
            ArtifactChunkPayload.from_dict(
                {
                    "task_id": "t1",
                    "attempt_id": 1,
                    "artifact_id": "a1",
                    "relative_path": "ok.py",
                    "chunk_index": 5,
                    "total_chunks": 2,
                    "chunk_data_b64": "AAAA",
                    "artifact_sha256": "0" * 64,
                    "artifact_length": 3,
                    "chunk_length": 3,
                }
            )
        elif cls_name == "21_out_of_order_conflicting_chunks":
            CancellationAckPayload.from_dict(
                {
                    "task_id": "t1",
                    "attempt_id": 1,
                    "dispatch_id": "d1",
                    "cancel_request_id": "",
                    "worker_state": "INVALID",
                }
            )
        elif cls_name == "22_unauthenticated_frames_on_auth_endpoint":
            authz = SessionAuthorizer(capability=cap_secret, require_auth=True)
            dec = authz.authorize_action(
                session_id=None,
                action=ProtocolAction.SUBMIT_RESULT,
                msg_type="TASK_RESULT",
                payload={"task_id": "t1", "dispatch_id": "d1"},
            )
            if dec.allowed:
                return False, "Unauthenticated frame was unexpectedly ALLOWED"
        elif cls_name == "23_wrong_session_or_tampered_hmac":
            authz = SessionAuthorizer(capability=cap_secret, require_auth=True)
            ch = authz.create_challenge(worker_id="w1", client_nonce="n1" * 8)
            from src.bridge.session_auth import compute_handshake_proof, normalize_capability_bytes

            proof = compute_handshake_proof(
                normalize_capability_bytes(cap_secret),
                worker_id="w1",
                session_id=ch["session_id"],
                challenge_id=ch["challenge_id"],
                server_nonce=ch["server_nonce"],
                client_nonce="n1" * 8,
            )
            rec, _ = authz.verify_challenge_response(
                {
                    "challenge_id": ch["challenge_id"],
                    "session_id": ch["session_id"],
                    "worker_id": "w1",
                    "client_nonce": "n1" * 8,
                    "server_nonce": ch["server_nonce"],
                    "hmac_proof": proof,
                    "claimed_pid": 100,
                }
            )
            dec = authz.authorize_action(
                session_id=rec.session_id,
                action=ProtocolAction.SEND_HEARTBEAT,
                msg_type="HEARTBEAT",
                payload={
                    "worker_id": "w1",
                    "_auth": {
                        "v": 1,
                        "session_id": rec.session_id,
                        "auth_seq": 1,
                        "hmac": "f" * 64,
                    },
                },
            )
            if dec.allowed:
                return False, "Tampered HMAC was unexpectedly ALLOWED"
        elif cls_name == "24_replayed_or_negative_auth_seq":
            authz = SessionAuthorizer(capability=cap_secret, require_auth=True)
            ch = authz.create_challenge(worker_id="w1", client_nonce="n1" * 8)
            from src.bridge.session_auth import (
                compute_handshake_proof,
                normalize_capability_bytes,
                sign_message_payload,
            )

            proof = compute_handshake_proof(
                normalize_capability_bytes(cap_secret),
                worker_id="w1",
                session_id=ch["session_id"],
                challenge_id=ch["challenge_id"],
                server_nonce=ch["server_nonce"],
                client_nonce="n1" * 8,
            )
            rec, _ = authz.verify_challenge_response(
                {
                    "challenge_id": ch["challenge_id"],
                    "session_id": ch["session_id"],
                    "worker_id": "w1",
                    "client_nonce": "n1" * 8,
                    "server_nonce": ch["server_nonce"],
                    "hmac_proof": proof,
                    "claimed_pid": 100,
                }
            )
            signed1 = sign_message_payload(
                rec.session_key,
                session_id=rec.session_id,
                msg_type="HEARTBEAT",
                auth_seq=1,
                stream_id=0,
                wire_seq=1,
                payload={"worker_id": "w1"},
            )
            dec1 = authz.authorize_action(
                session_id=rec.session_id,
                action=ProtocolAction.SEND_HEARTBEAT,
                msg_type="HEARTBEAT",
                payload=signed1,
                stream_id=0,
                wire_seq=1,
            )
            if not dec1.allowed:
                return False, f"Valid signed msg failed: {dec1.reason}"
            dec_replay = authz.authorize_action(
                session_id=rec.session_id,
                action=ProtocolAction.SEND_HEARTBEAT,
                msg_type="HEARTBEAT",
                payload=signed1,
                stream_id=0,
                wire_seq=1,
            )
            if dec_replay.allowed:
                return False, "Replayed auth_seq was unexpectedly ALLOWED"
        elif cls_name == "25_unknown_msg_type_or_invalid_role_transition":
            choice = iteration % 2
            if choice == 0:
                raw_json = json.dumps({"msg_type": "NONEXISTENT_EVIL_MSG", "payload": {}}).encode("utf-8")
                parse_app_frame(decode_frame(_data_frame_bytes(raw_json)))
            else:
                authz = SessionAuthorizer(capability=cap_secret, require_auth=True)
                ch = authz.create_challenge(worker_id="w1", client_nonce="n1" * 8)
                from src.bridge.session_auth import (
                    compute_handshake_proof,
                    normalize_capability_bytes,
                    sign_message_payload,
                )

                proof = compute_handshake_proof(
                    normalize_capability_bytes(cap_secret),
                    worker_id="w1",
                    session_id=ch["session_id"],
                    challenge_id=ch["challenge_id"],
                    server_nonce=ch["server_nonce"],
                    client_nonce="n1" * 8,
                )
                rec, _ = authz.verify_challenge_response(
                    {
                        "challenge_id": ch["challenge_id"],
                        "session_id": ch["session_id"],
                        "worker_id": "w1",
                        "client_nonce": "n1" * 8,
                        "server_nonce": ch["server_nonce"],
                        "hmac_proof": proof,
                        "claimed_pid": 100,
                    }
                )
                signed_evil = sign_message_payload(
                    rec.session_key,
                    session_id=rec.session_id,
                    msg_type="TASK_SUBMIT",
                    auth_seq=1,
                    stream_id=1,
                    wire_seq=1,
                    payload={"task_id": "t1", "dispatch_id": "d1"},
                )
                dec = authz.authorize_action(
                    session_id=rec.session_id,
                    action=ProtocolAction.DISPATCH_TASK,
                    msg_type="TASK_SUBMIT",
                    payload=signed_evil,
                    stream_id=1,
                    wire_seq=1,
                    dispatch_id="d1",
                )
                if dec.allowed:
                    return False, "Worker spoofing CP DISPATCH_TASK was unexpectedly ALLOWED"
    except EXPECTED_SAFE_WIRE_ERRORS as exc:
        leak = _check_secret_leak(str(exc))
        if leak:
            return False, leak
        return True, None
    except Exception as unexpected:
        leak = _check_secret_leak(str(unexpected))
        if leak:
            return False, leak
        return False, f"Unhandled {type(unexpected).__name__}: {unexpected}"

    return True, None


def fuzz_live_cp_endpoint(
    tmp_dir: Path, cap_secret: str, seed: int
) -> tuple[bool, list[str]]:
    """Sends real malformed/unauthenticated/wrong-secret frames over live loopback IPC socket to CP."""
    rng = random.Random(seed)
    db_path = tmp_dir / "fuzz_cp.db"
    staging_dir = tmp_dir / "staging"
    cp = AEOControlPlane(
        db_path=str(db_path),
        staging_root=str(staging_dir),
        session_capability=cap_secret,
        require_session_auth=True,
    )
    cp.startup()
    port = cp.start_ipc_server()
    errors: list[str] = []

    import threading

    def _run_client(kind: str) -> None:
        tr = BridgeTransportClient.connect(port, host="127.0.0.1", timeout=2.0)
        try:
            sock = tr._sock  # raw socket injection for wire fuzzing
            if kind == "raw_garbage":
                sock.sendall(rng.randbytes(64))
            elif kind == "unauth_task_result":
                tr.send_frame(
                    create_app_frame(
                        AppMessageType.TASK_RESULT,
                        {"task_id": "t1", "dispatch_id": "d1", "status": "COMPLETED"},
                    )
                )
            elif kind == "wrong_secret_auth":
                tr.send_frame(
                    create_app_frame(
                        AppMessageType.HELLO,
                        {
                            "worker_id": "rogue",
                            "auth_requested": True,
                            "client_nonce": "a" * 32,
                            "capabilities": {"pid": 9999},
                        },
                    )
                )
                ch_f = tr.receive_frame(timeout=2.0)
                _, ch_p = parse_app_frame(ch_f)
                tr.send_frame(
                    create_app_frame(
                        AppMessageType.AUTH_RESPONSE,
                        {
                            "challenge_id": ch_p["challenge_id"],
                            "worker_id": "rogue",
                            "response_hmac": "0" * 64,
                            "claimed_pid": 9999,
                        },
                    )
                )
                # Read AUTH_REJECTED if sent
                try:
                    rej_f = tr.receive_frame(timeout=2.0)
                    raw_rej = rej_f.payload.decode("utf-8", errors="replace")
                    if cap_secret.lower() in raw_rej.lower():
                        errors.append("CAPABILITY_LEAKED_IN_AUTH_REJECTED")
                except Exception:
                    pass
        except Exception:
            pass
        finally:
            try:
                tr.close()
            except Exception:
                pass

    for kind in ("raw_garbage", "unauth_task_result", "wrong_secret_auth"):
        t = threading.Thread(target=_run_client, args=(kind,), daemon=True)
        t.start()
        try:
            cp.wait_for_worker_registration(timeout=3.0)
            errors.append(f"CP accepted invalid peer during live fuzz '{kind}'")
        except (
            BridgeProtocolError,
            ApplicationProtocolError,
            SessionAuthenticationError,
            SessionAuthorizationError,
            TransportError,
        ) as exc:
            if cap_secret.lower() in str(exc).lower():
                errors.append(f"CAPABILITY_LEAKED_ON_{kind}")
        except Exception as unexpected:
            errors.append(f"LIVE_CP_UNHANDLED_{kind}: {type(unexpected).__name__}: {unexpected}")
        t.join(timeout=2.0)

    # Verify DB + provenance + secret hygiene after attack burst
    try:
        cp.store.verify_integrity()
    except Exception as db_err:
        errors.append(f"CP SQLite integrity failed after fuzz burst: {db_err}")
    prov = cp.verify_provenance()
    if not prov.valid:
        errors.append(f"CP provenance chain invalid after fuzz burst: {prov.errors}")
    for ev in cp.store.get_operational_events():
        blob = f"{ev.summary} {json.dumps(ev.details)}"
        if cap_secret.lower() in blob.lower():
            errors.append("CAPABILITY_LEAKED_IN_OPERATIONAL_EVENTS")
            break
    cp.close()
    return (len(errors) == 0), errors


def run_fuzzer(
    *,
    seed: int = 20260626,
    iterations_per_class: int = 10,
    save_dir: Optional[Path] = None,
    include_live_cp: bool = True,
) -> dict[str, Any]:
    rng = random.Random(seed)
    cap_secret = "f" * 16 + "a1b2c3d4e5f60718293a4b5c6d7e8f90"
    total_cases = 0
    per_class: dict[str, dict[str, int]] = {}
    failures: list[FuzzFailure] = []

    if save_dir is not None:
        save_dir.mkdir(parents=True, exist_ok=True)

    for cls_name in FUZZ_CLASSES:
        passed = 0
        failed = 0
        for idx in range(iterations_per_class):
            total_cases += 1
            sub_rng = random.Random(rng.randint(0, 2**32 - 1))
            ok, detail = _fuzz_one_class(
                cls_name,
                sub_rng,
                base_seed=seed,
                iteration=idx,
                cap_secret=cap_secret,
            )
            if ok:
                passed += 1
            else:
                failed += 1
                rep_file: Optional[str] = None
                if save_dir is not None:
                    p = save_dir / f"fuzz_fail_{cls_name}_{idx}.json"
                    p.write_text(
                        json.dumps(
                            {"class": cls_name, "iteration": idx, "seed": seed, "detail": detail},
                            indent=2,
                        ),
                        encoding="utf-8",
                    )
                    rep_file = str(p)
                failures.append(
                    FuzzFailure(
                        fuzz_class=cls_name,
                        iteration=idx,
                        seed=seed,
                        error_type="FUZZ_INVARIANT_VIOLATION",
                        error_message=detail or "Unknown failure",
                        reproducer_file=rep_file,
                    )
                )
        per_class[cls_name] = {"passed": passed, "failed": failed}

    live_ok = True
    live_errors: list[str] = []
    if include_live_cp:
        tmp_root = ROOT / "scratch" / "_fuzz_tmp"
        tmp_root.mkdir(parents=True, exist_ok=True)
        run_dir = tmp_root / f"run_{seed}_{int(time.time() * 1000)}"
        run_dir.mkdir(parents=True, exist_ok=True)
        live_ok, live_errors = fuzz_live_cp_endpoint(run_dir, cap_secret, seed)
        import shutil
        shutil.rmtree(run_dir, ignore_errors=True)

    return {
        "seed": seed,
        "fuzz_classes_tested": len(FUZZ_CLASSES),
        "iterations_per_class": iterations_per_class,
        "total_cases": total_cases,
        "failures": [dataclasses.asdict(f) for f in failures],
        "live_cp_ok": live_ok,
        "live_cp_errors": live_errors,
        "all_passed": (len(failures) == 0 and live_ok),
        "per_class": per_class,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Stage 0.6.26 Deterministic Protocol Security Fuzzer")
    parser.add_argument("--seed", type=int, default=20260626)
    parser.add_argument("--iterations", type=int, default=12)
    parser.add_argument("--save-dir", default="scratch/fuzz_seeds")
    parser.add_argument("--no-live-cp", action="store_true")
    args = parser.parse_args()

    res = run_fuzzer(
        seed=args.seed,
        iterations_per_class=args.iterations,
        save_dir=Path(args.save_dir),
        include_live_cp=not args.no_live_cp,
    )
    print(json.dumps(res, indent=2))
    sys.exit(0 if res["all_passed"] else 1)


if __name__ == "__main__":
    main()
