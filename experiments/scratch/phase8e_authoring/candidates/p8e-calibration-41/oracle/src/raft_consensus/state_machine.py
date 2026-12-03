"""Replicated state machine engine."""

class StateMachineError(Exception):
    pass


class KeyValueStateMachine:
    def __init__(self):
        self.data: dict[str, str] = {}
        self.applied_index: int = 0

    def apply(self, command: dict) -> str | None:
        if not isinstance(command, dict) or "op" not in command:
            raise StateMachineError("Command must be a dictionary with an 'op' key")

        op = command["op"]
        key = command.get("key")
        val = command.get("value")

        if op == "SET":
            if key is None or val is None:
                raise StateMachineError("SET command requires key and value")
            self.data[key] = str(val)
            self.applied_index += 1
            return str(val)
        elif op == "DEL":
            if key is None:
                raise StateMachineError("DEL command requires key")
            res = self.data.pop(key, None)
            self.applied_index += 1
            return res
        elif op == "GET":
            self.applied_index += 1
            return self.data.get(key)
        else:
            raise StateMachineError(f"Unsupported operation: {op}")

    def get(self, key: str) -> str | None:
        return self.data.get(key)
