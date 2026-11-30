"""Invariant tests for event subscription filter routing."""
from src.event_schema import Event
from src.subscription_router import SubscriptionRouter

def test_empty_attributes_backward_compatibility():
    router = SubscriptionRouter()
    delivered = []
    router.subscribe("sub_all", {}, lambda e: delivered.append(e.event_id))
    
    e_legacy = Event("e_leg", "telemetry", {"v": 1})
    res = router.route(e_legacy)
    assert "sub_all" in res

def test_unregistered_subscriber_receives_zero_events():
    router = SubscriptionRouter()
    calls = []
    router.subscribe("sub_temp", {}, lambda e: calls.append(e))
    router.unsubscribe("sub_temp")
    
    e = Event("e1", "test", {})
    res = router.route(e)
    assert len(res) == 0
    assert len(calls) == 0
