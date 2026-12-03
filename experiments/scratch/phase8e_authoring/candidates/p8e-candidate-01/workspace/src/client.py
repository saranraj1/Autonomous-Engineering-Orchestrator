"""Legacy client sending raw dictionaries."""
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
