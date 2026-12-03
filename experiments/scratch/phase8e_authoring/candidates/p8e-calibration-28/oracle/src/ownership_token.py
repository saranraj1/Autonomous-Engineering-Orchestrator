"""Ownership token model with expiration tracking."""

class OwnershipToken:
    def __init__(self, token_id: str, owner_id: str, expires_epoch: float):
        self.token_id = token_id
        self.owner_id = owner_id
        self.expires_epoch = expires_epoch

    def is_expired(self, now: float) -> bool:
        return now >= self.expires_epoch

    def matches(self, other_token) -> bool:
        if not isinstance(other_token, OwnershipToken):
            return False
        return self.token_id == other_token.token_id and self.owner_id == other_token.owner_id
