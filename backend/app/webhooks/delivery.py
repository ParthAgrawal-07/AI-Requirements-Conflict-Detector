"""Getting the messages there (ADR-53): ``webhooks.deliver``, every ten seconds.

The rows are the queue. A round claims what is due, sends it without holding a transaction, and
writes down how it went. If the worker dies in between, the claim runs out and the message is sent
again: receivers may see a message twice (with the same ``webhook-id``), never not at all.

* Each webhook's messages go out one after the other, oldest first, and webhooks do not wait for
  each other: a receiver that hangs delays only itself.
* What may pass (no answer, 429, 5xx) is tried again after 30 seconds, 2, 8, 32 minutes, 2 and
  8 hours. What will not (404, a redirect) is given up at once.
* After :data:`MAX_FAILURES` messages given up in a row the webhook is switched off, with the
  reason, so a forgotten address is not called for ever.
"""

import logging
import random
import uuid
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime, timedelta
from itertools import groupby
from time import monotonic

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.models.webhook import DELIVERED, FAILED, PENDING, Webhook, WebhookDelivery
from app.services import flags
from app.services.flags import Flag
from app.webhooks import secrets
from app.webhooks.sender import Message, Result, send

logger = logging.getLogger(__name__)

BATCH = 100
AT_ONCE = 8
GROUP_SECONDS = 25.0  # one webhook's share of a round
LEASE = timedelta(minutes=10)  # longer than any round
MAX_ATTEMPTS = 7
FIRST_WAIT = timedelta(seconds=30)
MAX_WAIT = timedelta(hours=8)
MAX_FAILURES = 5
KEEP = timedelta(days=30)

SWITCHED_OFF = "Switched off after {count} messages in a row did not arrive. Last problem: {error}"
WAS_OFF = "The alert was switched off before this message was sent."

Send = Callable[[Message], Result]


def deliver_due(db: Session, *, post: Send = send) -> int:
    """One round. Returns how many messages arrived."""
    if not flags.is_on(db, Flag.ALERTS_TO_APPS):
        return 0  # ADR-67: they stay due and go out once it is on again
    groups = _claim(db)
    if not groups:
        return 0
    arrived = 0
    with ThreadPoolExecutor(min(AT_ONCE, len(groups)), thread_name_prefix="webhook") as pool:
        rounds = [pool.submit(_send_in_order, group, post) for group in groups]
        for done in as_completed(rounds):
            arrived += _write_down(db, done.result())
    return arrived


def _claim(db: Session) -> list[list[tuple[uuid.UUID, Message]]]:
    now = datetime.now(UTC)
    rows = db.execute(
        select(WebhookDelivery, Webhook)
        .join(Webhook, Webhook.id == WebhookDelivery.webhook_id)
        .where(
            WebhookDelivery.status == PENDING,
            WebhookDelivery.next_attempt_at <= now,
            Webhook.active,
        )
        .order_by(WebhookDelivery.next_attempt_at)
        .limit(BATCH)
        .with_for_update(of=WebhookDelivery, skip_locked=True)
        .execution_options(populate_existing=True)
    ).all()
    claimed = []
    for row, webhook in sorted(rows, key=lambda r: (r[1].id, r[0].created_at, r[0].id)):
        row.next_attempt_at = now + LEASE
        message = Message(
            webhook_id=webhook.id,
            secret_version=webhook.secret_version,
            kind=webhook.kind,
            url=secrets.unseal(webhook.sealed_url),
            event_id=row.event_id,
            body=row.body,
        )
        claimed.append((row.id, message))
    db.commit()
    return [list(group) for _, group in groupby(claimed, key=lambda item: item[1].webhook_id)]


def _send_in_order(
    group: list[tuple[uuid.UUID, Message]], post: Send
) -> list[tuple[uuid.UUID, Result | None]]:
    """``None`` for a message that was not tried: after a problem the rest waits its turn."""
    results: list[tuple[uuid.UUID, Result | None]] = []
    until = monotonic() + GROUP_SECONDS
    stopped = False
    for delivery_id, message in group:
        if stopped or monotonic() >= until:
            results.append((delivery_id, None))
            continue
        result = post(message)
        stopped = not result.ok
        results.append((delivery_id, result))
    return results


def _write_down(db: Session, results: Iterable[tuple[uuid.UUID, Result | None]]) -> int:
    """Keep what happened to one webhook's messages. Commits."""
    arrived = 0
    wait_until = datetime.now(UTC)
    for delivery_id, result in results:
        row = db.get(WebhookDelivery, delivery_id, with_for_update=True, populate_existing=True)
        if row is None or row.status != PENDING:
            continue  # the webhook was removed or switched off while the message was on its way
        if result is None:
            row.next_attempt_at = wait_until
            continue
        webhook = db.get(Webhook, row.webhook_id, with_for_update=True, populate_existing=True)
        if webhook is None:  # pragma: no cover — the row above would be gone too
            continue
        settle(db, webhook, row, result)
        arrived += result.ok
        if row.status == PENDING:
            wait_until = row.next_attempt_at
    db.commit()
    return arrived


def settle(db: Session, webhook: Webhook, row: WebhookDelivery, result: Result) -> None:
    """One attempt is over. No commit."""
    now = datetime.now(UTC)
    row.attempts += 1
    row.response_status, row.last_error = result.status, result.error
    if result.ok:
        row.status, row.finished_at = DELIVERED, now
        webhook.failures = 0
    elif result.retry and row.attempts < MAX_ATTEMPTS:
        row.next_attempt_at = now + wait_after(row.attempts, result.retry_after)
    else:
        row.status, row.finished_at = FAILED, now
        webhook.failures += 1
        if webhook.failures >= MAX_FAILURES and webhook.active:
            webhook.active = False
            webhook.paused_reason = SWITCHED_OFF.format(
                count=webhook.failures, error=result.error or ""
            )
            db.flush()
            drop_pending(db, webhook.id)
            logger.warning("Webhook %s was switched off: %s", webhook.id, result.error)


def drop_pending(db: Session, webhook_id: uuid.UUID) -> None:
    """Nothing old goes out by surprise when it is switched on again. No commit."""
    db.execute(
        update(WebhookDelivery)
        .where(WebhookDelivery.webhook_id == webhook_id, WebhookDelivery.status == PENDING)
        .values(status=FAILED, last_error=WAS_OFF, finished_at=datetime.now(UTC))
    )


def wait_after(attempts: int, asked_for: int | None = None) -> timedelta:
    """30 s, then four times longer each time, spread by ±20%. The receiver may ask for more."""
    wait = min(FIRST_WAIT * 4 ** max(0, attempts - 1), MAX_WAIT)
    wait *= random.uniform(0.8, 1.2)  # noqa: S311 — jitter, not crypto
    return max(wait, min(timedelta(seconds=asked_for or 0), MAX_WAIT))


def forget_old(db: Session) -> int:
    """Finished messages are a log for the people who set the alert up, not a record. Commits."""
    removed = db.execute(
        delete(WebhookDelivery).where(
            WebhookDelivery.status != PENDING,
            WebhookDelivery.finished_at < datetime.now(UTC) - KEEP,
        )
    )
    db.commit()
    return int(getattr(removed, "rowcount", 0) or 0)
