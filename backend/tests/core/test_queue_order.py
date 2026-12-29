"""A free worker takes quick work first (Parth — US-45, ADR-73)."""

import uuid

import pytest
from kombu import Connection, Queue

from app.core.celery_app import celery_app
from app.core.config import get_settings
from app.core.queue_order import QUICK_FIRST, QuickFirst


@pytest.mark.unit
def test_every_queue_has_its_place() -> None:
    routed = {route["queue"] for route in celery_app.conf.task_routes.values()}
    assert routed | {celery_app.conf.task_default_queue} == set(QUICK_FIRST)
    order = QuickFirst()
    order.update({"new", *QUICK_FIRST})
    assert order.consume(5) == [*QUICK_FIRST, "new"]
    order.rotate("celery")
    assert order.consume(1) == ["celery"]


@pytest.mark.integration
def test_redis_hands_out_the_quick_job_although_it_came_last() -> None:
    """With the options of the real app, through the real transport."""
    options = {
        **celery_app.conf.broker_transport_options,
        "global_keyprefix": f"test-{uuid.uuid4().hex}:",
    }
    taken: list[str] = []
    with Connection(get_settings().redis_url, transport_options=options) as connection:
        with connection.SimpleQueue("unused"):  # opens the connection
            pass
        channel = connection.channel()
        producer = connection.Producer(channel)
        queues = [Queue(name, channel=channel) for name in reversed(QUICK_FIRST)]
        for queue in queues:
            for number in (1, 2):
                producer.publish(number, routing_key=queue.name, declare=[queue])

        def take(_body: object, message: object) -> None:
            taken.append(message.delivery_info["routing_key"])  # type: ignore[attr-defined]
            message.ack()  # type: ignore[attr-defined]

        with connection.Consumer(queues, callbacks=[take]) as consumer:
            consumer.qos(prefetch_count=1)  # like the worker: one job at a time
            while len(taken) < 8:
                connection.drain_events(timeout=5)
        for queue in queues:
            queue.delete()
    assert taken == [name for name in QUICK_FIRST for _ in range(2)]
