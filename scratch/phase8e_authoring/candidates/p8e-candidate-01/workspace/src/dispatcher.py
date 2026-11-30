"""Legacy message dispatcher expecting raw dictionaries."""
import json

class Dispatcher:
    def __init__(self):
        self.handlers = {}

    def register(self, action: str, handler):
        self.handlers[action] = handler

    def dispatch_raw(self, raw_bytes: bytes) -> bytes:
        # Legacy unpack: assumes raw json dict
        data = json.loads(raw_bytes.decode("utf-8"))
        action = data["action"]
        if action not in self.handlers:
            raise KeyError(f"Unknown action: {action}")
        res = self.handlers[action](data["payload"])
        return json.dumps({"status": "OK", "result": res}).encode("utf-8")
