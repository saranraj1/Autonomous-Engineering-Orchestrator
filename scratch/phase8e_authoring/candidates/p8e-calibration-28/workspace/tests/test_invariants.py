"""Invariant tests for lease ownership security and unauthorized release rejection."""

import pytest
from src.ownership_token import OwnershipToken
from src.leased_resource_pool import LeasedResourcePool, UnauthorizedReleaseError

def test_unauthorized_token_release_rejected():
    pool = LeasedResourcePool(["gpu_1"])
    legit_token = pool.acquire("gpu_1", owner_id="tenant_1", ttl_sec=10.0, now=1.0)
    
    # Rogue caller presents foreign token
    fake_token = OwnershipToken("fake_tok", owner_id="rogue", expires_epoch=11.0)
    with pytest.raises(UnauthorizedReleaseError, match="Caller does not hold valid lease"):
        pool.release("gpu_1", fake_token)
    
    # Resource remains held by tenant_1
    assert pool.is_available("gpu_1") is False

def test_releasing_unacquired_resource_rejected():
    pool = LeasedResourcePool(["free_resource"])
    token = OwnershipToken("tok_free", "user_1", expires_epoch=5.0)
    with pytest.raises(UnauthorizedReleaseError):
        pool.release("free_resource", token)
