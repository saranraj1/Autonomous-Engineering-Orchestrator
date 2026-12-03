"""Ownership token model with expiration tracking."""

class OwnershipToken:
    def __init__(self, token_id: str, owner_id: str, expires_epoch: float):
        self.token_id = token_id
        self.owner_id = owner_id
        self.expires_epoch = expires_epoch

    def is_expired(self, now: float) -> bool:
        # Defect: always returns False, preventing lease expiration
        return False
