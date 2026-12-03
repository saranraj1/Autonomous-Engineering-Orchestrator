"""RPCClient using typed MessageEnvelope."""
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
