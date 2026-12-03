"""Invariant tests for token security and tampering rejection."""

import pytest
from src.key_vault import KeyVault
from src.token_codec import TokenCodec
from src.auth_validator import AuthValidator

def test_tampered_payload_rejected_with_value_error():
    vault = KeyVault("k1", "secret-alpha-99")
    validator = AuthValidator(vault)
    token = TokenCodec.encode({"user": "alice"}, "secret-alpha-99", "k1")
    
    envelope = TokenCodec.decode(token)
    envelope["payload"]["user"] = "mallory"
    import base64, json
    tampered = base64.urlsafe_b64encode(json.dumps(envelope).encode()).decode()
    
    with pytest.raises(ValueError, match="Invalid signature"):
        validator.validate_token(tampered)

def test_expired_key_token_rejected_with_value_error():
    vault = KeyVault("k1", "secret-alpha-99")
    validator = AuthValidator(vault)
    token = TokenCodec.encode({"user": "alice"}, "secret-alpha-99", "k1")
    
    vault.rotate_key("k2", "secret-beta-100")
    vault.expire_key("k1")
    
    with pytest.raises(ValueError, match="Unknown or expired key identifier"):
        validator.validate_token(token)
