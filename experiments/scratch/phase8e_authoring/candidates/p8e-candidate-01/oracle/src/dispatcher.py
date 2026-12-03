"""Message dispatcher handling MessageEnvelope."""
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
