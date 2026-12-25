"""A circuit breaker for a service we call (Parth — NFR-07, ADR-60).

When a provider is down, every call to it waits for its timeout, and a worker that waits does
nothing else: an outage of the AI also held up uploads that need no AI. After ``failures`` failed
calls in a row the breaker opens, and for ``pause_seconds`` nobody calls. Then one call is let
through: if it works everybody may call again, if not the pause starts over.

All API processes and workers share one breaker, in Redis, so each of them need not find out for
itself. Without Redis the breaker lets everything through, as before it existed.
"""

import logging
from collections.abc import Callable
from typing import TypeVar

import redis

logger = logging.getLogger(__name__)

T = TypeVar("T")


class CircuitBreaker:
    def __init__(
        self,
        client: redis.Redis,
        name: str,
        *,
        failures: int,
        pause_seconds: int,
        trial_seconds: int,
    ) -> None:
        """``trial_seconds``: longer than one call may take. If the process that tries first dies,
        somebody else tries after this long."""
        self._client = client
        self._name = name
        self._failures = failures
        self._pause = pause_seconds
        self._trial = trial_seconds
        # How long failures count as "in a row", and an opened breaker as "not proven to work".
        self._memory = max(pause_seconds, trial_seconds) * 10
        self._count, self._open, self._tripped, self._trying = (
            f"breaker:{name}:{part}" for part in ("failures", "open", "tripped", "trying")
        )

    def allows(self) -> bool:
        """May this call go out? Every allowed call must end in :meth:`worked` or :meth:`failed`."""
        return self._ask(self._allows, unknown=True)

    def _allows(self) -> bool:
        is_open, tripped = self._client.mget(self._open, self._tripped)
        if is_open is not None:
            return False
        if tripped is None:
            return True
        return bool(self._client.set(self._trying, 1, nx=True, ex=self._trial))

    def worked(self) -> None:
        """The service answered, whatever it said."""
        self._ask(self._worked, unknown=None)

    def _worked(self) -> None:
        pipe = self._client.pipeline()
        pipe.get(self._tripped)
        pipe.delete(self._count, self._tripped, self._trying, self._open)
        if pipe.execute()[0] is not None:
            logger.info("%s answers again", self._name)

    def failed(self) -> None:
        """The service could not be reached, or broke."""
        self._ask(self._failed, unknown=None)

    def _failed(self) -> None:
        pipe = self._client.pipeline()
        pipe.incr(self._count)
        pipe.expire(self._count, self._memory)
        pipe.exists(self._tripped)
        count, _, tripped = pipe.execute()
        if count < self._failures and not tripped:
            return
        pipe = self._client.pipeline()
        pipe.set(self._open, 1, ex=self._pause)
        pipe.set(self._tripped, 1, ex=self._memory)
        pipe.delete(self._trying)
        pipe.execute()
        if not tripped:
            logger.warning("%s does not answer: no calls for %d seconds", self._name, self._pause)

    @staticmethod
    def _ask(step: Callable[[], T], unknown: T) -> T:
        try:
            return step()
        except redis.RedisError:
            return unknown


__all__ = ["CircuitBreaker"]
