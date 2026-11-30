"""Reviewer identity provider abstraction and local operator resolution."""

import getpass
import os
from abc import ABC, abstractmethod


class ReviewerIdentityProvider(ABC):
    """Abstract provider for resolving the authenticated reviewer identity."""

    @abstractmethod
    def get_current_reviewer(self) -> str:
        """Returns the identifier of the current human reviewer."""
        ...


class LocalOperatorIdentityProvider(ReviewerIdentityProvider):
    """Resolves the trusted local single-operator identity from environment or OS username."""

    def __init__(self, override_operator_id: str | None = None):
        self._override_id = override_operator_id

    def get_current_reviewer(self) -> str:
        """Resolves identity in order: override -> OPERATOR_ID env -> OS user -> default."""
        if self._override_id and self._override_id.strip():
            return self._override_id.strip()

        env_operator = os.environ.get("OPERATOR_ID")
        if env_operator and env_operator.strip():
            return env_operator.strip()

        try:
            os_user = getpass.getuser()
            if os_user and os_user.strip():
                return f"local-user:{os_user.strip()}"
        except Exception:
            pass

        return "local-operator"
