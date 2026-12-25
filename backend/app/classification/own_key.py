"""Calling Groq with a person's own key (Parth — ADR-57).

:class:`OwnKeyTransport` belongs to one person. It opens their key for each call, notes on it what
Groq says (``app.services.ai_keys``), and never asks again during a pause Groq asked for. The
Groq client it builds lives as long as the transport, which is one request or one task.

When Groq answers nobody, :func:`groq_breaker` stops the calls of everybody for a while (ADR-60).
"""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any

import redis

from app.classification.llm_client import (
    AIKeyError,
    GroqTransport,
    LLMError,
    LLMPausedError,
    LLMRateLimitedError,
    LLMTransport,
    LLMUnavailableError,
    _send,
    groq_error,
)
from app.core.breaker import CircuitBreaker
from app.core.config import get_settings
from app.services import ai_keys
from app.services.ai_keys import State

OUTAGE_FAILURES = 5
OUTAGE_PAUSE_SECONDS = 30


@lru_cache
def groq_breaker() -> CircuitBreaker:
    """One for all keys: it is about Groq. What Groq holds against one key is noted on the key."""
    settings = get_settings()
    client = redis.Redis.from_url(settings.redis_url, socket_connect_timeout=2, socket_timeout=2)
    return CircuitBreaker(
        client,
        "Groq",
        failures=OUTAGE_FAILURES,
        pause_seconds=OUTAGE_PAUSE_SECONDS,
        trial_seconds=int(2 * settings.llm_timeout_seconds) + 10,  # a call is tried twice
    )


def _groq(key: str) -> LLMTransport:
    settings = get_settings()
    # No waiting inside the SDK: it would hold a worker, which others need too, for up to a minute.
    return GroqTransport(
        api_key=key,
        model=settings.groq_model,
        timeout_seconds=settings.llm_timeout_seconds,
        max_retries=0,
    )


class OwnKeyTransport:
    def __init__(self, user_id: uuid.UUID, connect: Callable[[str], LLMTransport] = _groq) -> None:
        self._user_id = user_id
        self._connect = connect
        self._made: tuple[str, LLMTransport] | None = None
        self.label = f"groq/{get_settings().groq_model}"

    def __repr__(self) -> str:  # never the key
        return f"OwnKeyTransport(user_id={self._user_id})"

    def send(self, system: str, user: str) -> str:
        return self._call(system, user, json_output=False)

    def send_json(self, system: str, user: str) -> str:
        return self._call(system, user, json_output=True)

    def _call(self, system: str, user: str, *, json_output: bool) -> str:
        key, found = ai_keys.open_key(self._user_id)
        if found.limited_until is not None:
            left = (found.limited_until - datetime.now(UTC)).total_seconds()
            raise LLMRateLimitedError("Groq asked for a pause", retry_after=max(1.0, left))
        if key is None:
            raise AIKeyError(found.state.value)
        if not groq_breaker().allows():
            raise LLMPausedError("Groq does not answer; not asked")
        try:
            reply = self._ask(self._groq_for(key), system, user, json_output=json_output)
        except LLMRateLimitedError as error:
            error.retry_after = ai_keys.note_limited(self._user_id, found, error.retry_after)
            raise
        except AIKeyError as error:
            ai_keys.note_problem(self._user_id, found, State(error.state))
            raise
        ai_keys.note_used(self._user_id, found)
        return reply

    def _ask(self, groq: LLMTransport, system: str, user: str, *, json_output: bool) -> str:
        breaker = groq_breaker()
        try:
            try:
                reply = _send(groq, system, user, json_output=json_output)
            except LLMRateLimitedError:
                raise
            except LLMUnavailableError:  # a dropped connection or a passing 5xx: once more
                reply = _send(groq, system, user, json_output=json_output)
        except LLMUnavailableError as error:
            if isinstance(error, LLMRateLimitedError):  # it answers, only not this person now
                breaker.worked()
            else:
                breaker.failed()
            raise
        except LLMError:  # a refusal, a bad request, an unusable reply: also answers
            breaker.worked()
            raise
        breaker.worked()
        return reply

    def _groq_for(self, key: str) -> LLMTransport:
        if self._made is None or self._made[0] != key:
            self._made = (key, self._connect(key))
        return self._made[1]


# A minute's limit passes; a longer pause is a day's allowance, and waiting for it is no use.
LONG_PAUSE_SECONDS = 10 * 60
WAITS = 30


def come_back(task: Any, error: LLMRateLimitedError) -> None:
    """In a Celery task: run it again after the pause Groq asked for (raises), so that no worker
    waits meanwhile. Returns when that is no use any more: say so and finish."""
    if may_wait(task, error):
        pause = int(error.retry_after or 60) + 1
        raise task.retry(exc=error, countdown=pause, max_retries=WAITS)


def may_wait(task: Any, error: LLMRateLimitedError) -> bool:
    return (error.retry_after or 60) <= LONG_PAUSE_SECONDS and task.request.retries < WAITS


def check_groq_key(key: str) -> State:
    """Ask Groq about a key without spending a token: may it use our model? ``READY``, or what is
    wrong with it. Raises :class:`LLMUnavailableError` when Groq cannot be asked."""
    import groq

    settings = get_settings()
    # No retries: the SDK would sit out a rate limit (up to a minute) with a person waiting.
    client = groq.Groq(api_key=key, timeout=15, max_retries=0)
    try:
        client.models.retrieve(settings.groq_model)
    except groq.APIStatusError as exc:
        error = groq_error(exc)
        if isinstance(error, AIKeyError):
            return State(error.state)
        if isinstance(error, LLMRateLimitedError):  # it knows the key
            return State.READY
        raise LLMUnavailableError("Groq could not check the key") from exc
    except groq.APIConnectionError as exc:
        raise LLMUnavailableError("Groq is unavailable") from exc
    finally:
        client.close()
    return State.READY
