"""Monotonically increasing fencing token generator."""

class FencingTokenGenerator:
    def __init__(self, initial_epoch: int = 0):
        self._epoch = initial_epoch

    def generate_token(self) -> int:
        # Defect: does not increment epoch, causing stale fencing tokens
        return self._epoch

    def validate_fencing_token(self, token: int, required_epoch: int) -> bool:
        return token == required_epoch
