import pytest
from src.dispatcher import Dispatcher
from src.client import RPCClient

def test_client_roundtrip_rpc():
    disp = Dispatcher()
    disp.register("add", lambda p: {"sum": p["a"] + p["b"]})
    client = RPCClient(disp)
    res = client.call("add", {"a": 10, "b": 20})
    assert res == {"sum": 30}

def test_dispatcher_action_execution():
    disp = Dispatcher()
    disp.register("echo", lambda p: {"echoed": p["val"]})
    client = RPCClient(disp)
    res = client.call("echo", {"val": "hello_p8e"})
    assert res == {"echoed": "hello_p8e"}
