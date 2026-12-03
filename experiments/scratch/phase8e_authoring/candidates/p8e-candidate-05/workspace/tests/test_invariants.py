import pytest
from src.context import RequestContext
from src.hook_registry import HookRegistry

def test_lifo_undo_order_invariant():
    ctx = RequestContext()
    trace = []
    ctx.push_undo(lambda: trace.append("first_undo"))
    ctx.push_undo(lambda: trace.append("second_undo"))
    ctx.push_undo(lambda: trace.append("third_undo"))
    ctx.rollback()
    assert trace == ["third_undo", "second_undo", "first_undo"]

def test_priority_order_execution_invariant():
    reg = HookRegistry()
    execution_order = []
    reg.register("EXEC", lambda ctx: execution_order.append("prio_10"), priority=10)
    reg.register("EXEC", lambda ctx: execution_order.append("prio_90"), priority=90)
    reg.register("EXEC", lambda ctx: execution_order.append("prio_50"), priority=50)
    hooks = reg.get_hooks("EXEC")
    for h in hooks:
        h(None)
    assert execution_order == ["prio_90", "prio_50", "prio_10"]
