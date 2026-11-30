"""Key vault managing active and retired secret keys."""

class KeyVault:
    def __init__(self, initial_key_id: str, secret: str):
        self._keys = {initial_key_id: {"secret": secret, "status": "ACTIVE"}}
        self.active_key_id = initial_key_id

    def get_key(self, key_id: str) -> str | None:
        entry = self._keys.get(key_id)
        if entry and entry["status"] in ("ACTIVE", "RETIRING"):
            return entry["secret"]
        return None

    def rotate_key(self, new_key_id: str, new_secret: str):
        # Retire current active key instead of deleting it
        if self.active_key_id in self._keys:
            self._keys[self.active_key_id]["status"] = "RETIRING"
        self._keys[new_key_id] = {"secret": new_secret, "status": "ACTIVE"}
        self.active_key_id = new_key_id

    def expire_key(self, key_id: str):
        if key_id in self._keys:
            self._keys[key_id]["status"] = "EXPIRED"
