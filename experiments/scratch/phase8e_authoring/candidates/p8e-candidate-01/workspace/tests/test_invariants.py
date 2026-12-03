import pytest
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
