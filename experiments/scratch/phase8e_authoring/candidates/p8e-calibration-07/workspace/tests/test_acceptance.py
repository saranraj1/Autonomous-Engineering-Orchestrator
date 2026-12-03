"""Acceptance tests for event subscription filter routing."""
from src.event_schema import Event
from src.subscription_router import SubscriptionRouter

def test_attribute_filter_matching():
    router = SubscriptionRouter()
    received_a = []
    received_b = []
    
    router.subscribe("sub_gold", {"attributes": {"tier": {"eq": "gold"}, "score": {"gte": 50}}}, lambda e: received_a.append(e.event_id))
    router.subscribe("sub_silver", {"attributes": {"tier": {"in": ["silver", "gold"]}}}, lambda e: received_b.append(e.event_id))
    
    e1 = Event("e1", "orders", {"amount": 100}, attributes={"tier": "gold", "score": 80})
    e2 = Event("e2", "orders", {"amount": 50}, attributes={"tier": "silver", "score": 40})
    
    res1 = router.route(e1)
    res2 = router.route(e2)
    
    assert "sub_gold" in res1 and "sub_silver" in res1
    assert "sub_gold" not in res2 and "sub_silver" in res2

def test_priority_ordered_dispatch():
    router = SubscriptionRouter()
    order = []
    
    router.subscribe("low_priority", {}, lambda e: order.append("low"), priority=10)
    router.subscribe("high_priority", {}, lambda e: order.append("high"), priority=100)
    router.subscribe("mid_priority", {}, lambda e: order.append("mid"), priority=50)
    
    e = Event("e1", "alerts", {}, attributes={}, priority=1)
    router.route(e)
    assert order == ["high", "mid", "low"]
