"""Acceptance tests for hierarchical topic wildcard matching and delivery."""

from src.pubsub_dispatcher import PubSubDispatcher

def test_multi_level_wildcard_matching():
    dispatcher = PubSubDispatcher()
    dispatcher.subscribe("sensors/#", "sub_all_sensors")
    dispatcher.subscribe("sensors/us/+", "sub_us_devices")

    p1 = {"temp": 72.5}
    p2 = {"temp": 80.0}

    assert dispatcher.publish("sensors/us/temp_1", p1) == 2
    assert dispatcher.publish("sensors/eu/frankfurt/pressure", p2) == 1

    all_msgs = dispatcher.get_messages("sub_all_sensors")
    assert len(all_msgs) == 2
    assert all_msgs[0][1] == p1
    assert all_msgs[1][1] == p2

    us_msgs = dispatcher.get_messages("sub_us_devices")
    assert len(us_msgs) == 1
    assert us_msgs[0][1] == p1

def test_single_level_wildcard_exact_depth():
    dispatcher = PubSubDispatcher()
    dispatcher.subscribe("logs/+/error", "err_sub")

    # logs/app/error matches (depth 3)
    assert dispatcher.publish("logs/app/error", {"msg": "crash"}) == 1
    
    # logs/app/db/error does NOT match + (depth 4)
    assert dispatcher.publish("logs/app/db/error", {"msg": "timeout"}) == 0
