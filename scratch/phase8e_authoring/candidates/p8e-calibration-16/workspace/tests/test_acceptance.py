"""Acceptance tests for cryptographic key rotation and token validation."""

from src.key_vault import KeyVault
from src.token_codec import TokenCodec
from src.auth_validator import AuthValidator

def test_token_encode_decode_with_active_key():
    vault = KeyVault("k1", "secret-alpha-99")
    validator = AuthValidator(vault)
    token = TokenCodec.encode({"user": "alice", "role": "admin"}, "secret-alpha-99", "k1")
    
    payload = validator.validate_token(token)
    assert payload["user"] == "alice"
    assert payload["role"] == "admin"

def test_token_validation_during_key_rotation_grace_period():
    vault = KeyVault("k1", "secret-alpha-99")
    validator = AuthValidator(vault)
    old_token = TokenCodec.encode({"user": "bob", "role": "user"}, "secret-alpha-99", "k1")
    
    # Rotate to k2
    vault.rotate_key("k2", "secret-beta-100")
    new_token = TokenCodec.encode({"user": "charlie", "role": "dev"}, "secret-beta-100", "k2")
    
    # Both old token (retiring) and new token (active) must validate
    assert validator.validate_token(new_token)["user"] == "charlie"
    assert validator.validate_token(old_token)["user"] == "bob"
