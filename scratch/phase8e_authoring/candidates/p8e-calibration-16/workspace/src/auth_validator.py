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
        # Defect: assumes token only uses active key and does not inspect key_id
        envelope = TokenCodec.decode(token_str)
        payload = envelope["payload"]
        sig = envelope["sig"]

        active_secret = self.vault.get_key(self.vault.active_key_id)
        if not active_secret:
            raise ValueError("No active key in vault")

        data_bytes = json.dumps(payload, sort_keys=True).encode("utf-8")
        expected_sig = hmac.new(active_secret.encode("utf-8"), data_bytes, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected_sig):
            raise ValueError("Invalid signature")

        return payload
