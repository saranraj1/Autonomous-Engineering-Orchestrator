"""Token codec for encoding and decoding signed tokens."""

import hmac
import hashlib
import json
import base64

class TokenCodec:
    @staticmethod
    def encode(payload: dict, secret: str, key_id: str) -> str:
        # Embed key_id (kid) into token envelope
        data_bytes = json.dumps(payload, sort_keys=True).encode("utf-8")
        sig = hmac.new(secret.encode("utf-8"), data_bytes, hashlib.sha256).hexdigest()
        envelope = {"kid": key_id, "payload": payload, "sig": sig}
        raw = json.dumps(envelope).encode("utf-8")
        return base64.urlsafe_b64encode(raw).decode("utf-8")

    @staticmethod
    def decode(token_str: str) -> dict:
        try:
            raw = base64.urlsafe_b64decode(token_str.encode("utf-8"))
            data = json.loads(raw.decode("utf-8"))
            if "kid" not in data or "payload" not in data or "sig" not in data:
                raise ValueError("Incomplete token envelope: missing required fields")
            return data
        except Exception as e:
            raise ValueError(f"Malformed token: {e}")
