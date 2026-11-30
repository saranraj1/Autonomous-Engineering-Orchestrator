"""Monotonically increasing fencing token generator."""

class FencingTokenGenerator:
    def __init__(self, initial_epoch: int = 0):
        self._epoch = initial_epoch

    def generate_token(self) -> int:
        self._epoch += 1
        return self._epoch

    def validate_fencing_token(self, token: int, required_epoch: int) -> bool:
        return token >= required_epoch
