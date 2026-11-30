"""Protocol message envelope codec."""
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
