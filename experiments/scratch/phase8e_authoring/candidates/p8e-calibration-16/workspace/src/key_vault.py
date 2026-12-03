"""Key vault managing active and retired secret keys."""

class KeyVault:
    def __init__(self, initial_key_id: str, secret: str):
        self._keys = {initial_key_id: {"secret": secret, "status": "ACTIVE"}}
        self.active_key_id = initial_key_id

    def get_key(self, key_id: str) -> str | None:
        entry = self._keys.get(key_id)
        if entry and entry["status"] == "ACTIVE":
            return entry["secret"]
        return None

    def rotate_key(self, new_key_id: str, new_secret: str):
        # Defect: immediately deletes old key rather than retiring it for grace period
        self._keys.clear()
        self._keys[new_key_id] = {"secret": new_secret, "status": "ACTIVE"}
        self.active_key_id = new_key_id
