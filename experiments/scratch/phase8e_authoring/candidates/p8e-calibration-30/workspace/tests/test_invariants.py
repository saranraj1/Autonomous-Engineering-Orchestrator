"""Invariant tests for unroutable message dead-letter quarantine isolation."""

from src.pubsub_dispatcher import PubSubDispatcher

def test_unroutable_messages_routed_to_dead_letter_queue():
    dispatcher = PubSubDispatcher()
    dispatcher.subscribe("telemetry/metrics", "sub1")

    # Publish to unrouted topic
    orphan_payload = {"alert": "cpu_high"}
    count = dispatcher.publish("unregistered/path/alert", orphan_payload)
    assert count == 0

    assert dispatcher.dlq.total_count() == 1
    record = dispatcher.dlq.dead_letters[0]
    assert record["topic"] == "unregistered/path/alert"
    assert record["payload"] == orphan_payload
    assert record["reason"] == "NO_MATCHING_SUBSCRIBERS"

def test_clean_subscriber_isolation():
    dispatcher = PubSubDispatcher()
    dispatcher.subscribe("orders/+", "orders_sub")
    dispatcher.publish("billing/invoice", {"amount": 50})

    assert len(dispatcher.get_messages("orders_sub")) == 0
    assert dispatcher.dlq.total_count() == 1
