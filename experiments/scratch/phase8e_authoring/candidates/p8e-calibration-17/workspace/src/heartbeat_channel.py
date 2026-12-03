"""Heartbeat communication channel for lease maintenance."""

class HeartbeatChannel:
    def __init__(self):
        self._renewals = []

    def broadcast_heartbeat(self, leader_id: str, term: int, fencing_token: int, lease_sec: float) -> dict:
        self._renewals.append({"leader": leader_id, "term": term, "token": fencing_token})
        return {"acknowledged": True, "lease_granted": lease_sec}

    def total_heartbeats(self) -> int:
        return len(self._renewals)
