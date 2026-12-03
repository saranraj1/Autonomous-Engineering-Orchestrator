import pytest
from src.context import RequestContext
from src.hook_registry import HookRegistry
from src.auth_plugin import AuthPlugin
from src.rate_limiter_plugin import RateLimiterPlugin
from src.pipeline import MiddlewarePipeline

def test_pipeline_happy_path():
    reg = HookRegistry()
    auth = AuthPlugin({"secret_tok": "admin_user"})
    rl = RateLimiterPlugin(quota=10)
    reg.register("AUTH", auth.execute, priority=100)
    reg.register("RATE_LIMIT", rl.execute, priority=50)

    pipe = MiddlewarePipeline(reg)
    ctx = RequestContext()
    ctx.set("auth_token", "secret_tok")
    res_ctx = pipe.process_request(ctx)
    assert res_ctx.get("authenticated_user") == "admin_user"
    assert res_ctx.get("rate_limit_consumed") == 1

def test_pipeline_failure_triggers_undo_stack():
    reg = HookRegistry()
    auth = AuthPlugin({"secret_tok": "admin_user"})
    rl = RateLimiterPlugin(quota=0)  # Will fail immediately
    reg.register("AUTH", auth.execute, priority=100)
    reg.register("RATE_LIMIT", rl.execute, priority=50)

    pipe = MiddlewarePipeline(reg)
    ctx = RequestContext()
    ctx.set("auth_token", "secret_tok")
    with pytest.raises(RuntimeError, match="Rate limit exceeded"):
        pipe.process_request(ctx)
    # Auth user was set then rolled back to None
    assert ctx.get("authenticated_user") is None
