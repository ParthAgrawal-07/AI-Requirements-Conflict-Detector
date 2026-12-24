"""Rounds of delivery: order, waiting, giving up, switching off (ADR-53)."""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.webhook import Webhook, WebhookDelivery
from app.webhooks import delivery
from app.webhooks.sender import Message, Result
from tests.webhooks.conftest import Receiver

OK = Result(ok=True, status=200)
BUSY = Result(ok=False, status=503, error="busy", retry=True)
GONE = Result(ok=False, status=404, error="gone")
PAST = datetime.now(UTC) - timedelta(hours=1)


@pytest.fixture
def queue(db_session: Session) -> Callable[..., list[WebhookDelivery]]:
    def build(webhook: Webhook, count: int = 1, **fields: Any) -> list[WebhookDelivery]:
        rows = [
            WebhookDelivery(
                webhook_id=webhook.id,
                event_id=uuid.uuid4(),
                event="issue.opened",
                body={"title": f"message {n}", "project": {"name": "P"}, "url": None},
                created_at=PAST + timedelta(seconds=n),
                **{"next_attempt_at": PAST, **fields},
            )
            for n in range(count)
        ]
        db_session.add_all(rows)
        db_session.commit()
        return rows

    return build


def answering(*results: Result) -> tuple[Callable[[Message], Result], list[str]]:
    left, seen = list(results), []

    def post(message: Message) -> Result:
        seen.append(message.body["title"])
        return left.pop(0) if left else OK

    return post, seen


def waits(row: WebhookDelivery) -> float:
    return (row.next_attempt_at - datetime.now(UTC)).total_seconds()


def test_messages_arrive_in_order_and_only_once(
    db_session: Session, make_webhook: Any, queue: Any, receiver: Receiver
) -> None:
    rows = queue(make_webhook(), 3)

    assert delivery.deliver_due(db_session) == 3
    assert delivery.deliver_due(db_session) == 0

    assert [b["title"] for b in receiver.bodies] == ["message 0", "message 1", "message 2"]
    assert {(r.status, r.attempts, r.response_status) for r in rows} == {("delivered", 1, 200)}


def test_a_busy_receiver_is_tried_later_and_the_rest_waits_behind(
    db_session: Session, make_webhook: Any, queue: Any
) -> None:
    first, second = queue(make_webhook(), 2)
    post, seen = answering(BUSY)

    assert delivery.deliver_due(db_session, post=post) == 0

    assert seen == ["message 0"]
    assert (first.status, first.attempts, first.last_error) == ("pending", 1, "busy")
    assert 20 < waits(first) < 40
    assert (second.status, second.attempts) == ("pending", 0)
    assert second.next_attempt_at == first.next_attempt_at


def test_one_receiver_does_not_hold_up_another(
    db_session: Session, make_webhook: Any, queue: Any
) -> None:
    slow, fine = make_webhook(name="slow"), make_webhook(name="fine")
    queue(slow, 2)
    queue(fine, 2)

    def post(message: Message) -> Result:
        return BUSY if message.webhook_id == slow.id else OK

    assert delivery.deliver_due(db_session, post=post) == 2


def test_the_wait_grows_and_ends(db_session: Session, make_webhook: Any, queue: Any) -> None:
    (row,) = queue(make_webhook())
    for _ in range(delivery.MAX_ATTEMPTS):
        row.next_attempt_at = PAST
        db_session.commit()
        delivery.deliver_due(db_session, post=answering(BUSY)[0])
    assert (row.status, row.attempts) == ("failed", delivery.MAX_ATTEMPTS)

    seconds = [delivery.wait_after(n).total_seconds() for n in range(1, 8)]
    for got, wanted in zip(seconds, [30, 120, 480, 1920, 7680, 28800, 28800], strict=True):
        assert 0.8 * wanted <= got <= 1.2 * wanted
    assert delivery.wait_after(1, 900) == timedelta(seconds=900)
    assert delivery.wait_after(1, 10**9) == delivery.MAX_WAIT


def test_a_dead_address_is_switched_off(db_session: Session, make_webhook: Any, queue: Any) -> None:
    webhook = make_webhook()
    rows = queue(webhook, delivery.MAX_FAILURES + 2)
    for _ in range(delivery.MAX_FAILURES):
        delivery.deliver_due(db_session, post=answering(GONE)[0])

    db_session.refresh(webhook)
    assert not webhook.active
    assert webhook.paused_reason == delivery.SWITCHED_OFF.format(count=5, error="gone")
    db_session.expire_all()
    assert {r.status for r in rows} == {"failed"}
    assert [r.last_error for r in rows[-2:]] == [delivery.WAS_OFF] * 2


def test_one_success_forgets_earlier_failures(
    db_session: Session, make_webhook: Any, queue: Any
) -> None:
    webhook = make_webhook()
    webhook.failures = delivery.MAX_FAILURES - 1
    queue(webhook)

    delivery.deliver_due(db_session)

    assert (webhook.failures, webhook.active) == (0, True)


def test_a_lost_round_is_repeated(db_session: Session, make_webhook: Any, queue: Any) -> None:
    (row,) = queue(make_webhook())
    assert len(delivery._claim(db_session)) == 1  # and then the worker is gone

    assert delivery.deliver_due(db_session) == 0
    assert waits(row) > 500
    row.next_attempt_at = PAST
    db_session.commit()
    assert delivery.deliver_due(db_session) == 1


def test_a_webhook_removed_meanwhile_is_no_problem(
    db_session: Session, make_webhook: Any, queue: Any
) -> None:
    webhook = make_webhook()
    queue(webhook)
    groups = delivery._claim(db_session)
    db_session.delete(webhook)
    db_session.commit()

    assert delivery._write_down(db_session, [(groups[0][0][0], OK)]) == 0


def test_old_messages_are_forgotten(db_session: Session, make_webhook: Any, queue: Any) -> None:
    webhook = make_webhook()
    long_ago = datetime.now(UTC) - delivery.KEEP - timedelta(days=1)
    queue(webhook, status="failed", finished_at=long_ago)
    (recent,) = queue(webhook, status="delivered", finished_at=PAST)
    (waiting,) = queue(webhook)

    assert delivery.forget_old(db_session) == 1
    left = set(db_session.scalars(select(WebhookDelivery.id)))
    assert left == {recent.id, waiting.id}
