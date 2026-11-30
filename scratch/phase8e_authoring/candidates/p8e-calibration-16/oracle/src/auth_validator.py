"""Authentication validator enforcing token integrity and key status."""

import hmac
import hashlib
import json
from src.token_codec import TokenCodec
from src.key_vault import KeyVault

class AuthValidator:
    def __init__(self, vault: KeyVault):
        self.vault = vault

    def validate_token(self, token_str: str) -> dict:
        envelope = TokenCodec.decode(token_str)
        kid = envelope["kid"]
        payload = envelope["payload"]
        sig = envelope["sig"]

        secret = self.vault.get_key(kid)
        if not secret:
            raise ValueError(f"Unknown or expired key identifier: {kid}")

        data_bytes = json.dumps(payload, sort_keys=True).encode("utf-8")
        expected_sig = hmac.new(secret.encode("utf-8"), data_bytes, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected_sig):
            raise ValueError("Invalid signature")

        return payload
