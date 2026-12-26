"""The circuit breaker (Parth — NFR-07, ADR-60), on a real Redis: its states are Redis keys."""

import os
import time
import uuid
from collections.abc import Callable, Iterator

import pytest
import redis

from app.core.breaker import CircuitBreaker

pytestmark = pytest.mark.integration


@pytest.fixture
def client() -> Iterator[redis.Redis]:
    connection = redis.Redis.from_url(os.environ["REDIS_URL"], socket_connect_timeout=2)
    try:
        connection.ping()
    except redis.RedisError:
        if os.environ.get("REQUIRE_DB"):
            raise
        pytest.skip("Redis is not reachable")
    yield connection
    connection.close()


@pytest.fixture
def make(client: redis.Redis) -> Iterator[Callable[[], CircuitBreaker]]:
    name = f"test-{uuid.uuid4().hex}"
    yield lambda: CircuitBreaker(client, name, failures=3, pause_seconds=1, trial_seconds=30)
    for key in client.scan_iter(f"breaker:{name}:*"):
        client.delete(key)


def test_it_opens_after_failures_in_a_row_for_every_process(
    make: Callable[[], CircuitBreaker],
) -> None:
    api, worker = make(), make()
    for breaker in (api, worker):
        assert breaker.allows()
        breaker.failed()
    assert api.allows()  # two are not enough
    api.failed()
    assert not api.allows() and not worker.allows()


def test_a_success_in_between_starts_the_count_again(make: Callable[[], CircuitBreaker]) -> None:
    breaker = make()
    for step in (breaker.failed, breaker.failed, breaker.worked, breaker.failed, breaker.failed):
        step()
    assert breaker.allows()


def test_after_the_pause_one_call_tries_and_decides_for_all(
    make: Callable[[], CircuitBreaker],
) -> None:
    first, second = make(), make()
    for _ in range(3):
        first.failed()
    time.sleep(1.1)
    assert first.allows() and not second.allows()  # one goes, the others wait for its answer
    first.failed()
    assert not first.allows()  # still down: the pause starts over at the first failure

    time.sleep(1.1)
    assert second.allows()
    second.worked()
    assert first.allows() and second.allows()


def test_every_trace_of_it_ends(make: Callable[[], CircuitBreaker], client: redis.Redis) -> None:
    breaker = make()
    for _ in range(3):
        breaker.failed()
    keys = list(client.scan_iter(f"breaker:{breaker._name}:*"))
    assert keys and all(client.ttl(key) > 0 for key in keys)


def test_without_redis_nothing_is_held_back() -> None:
    gone = redis.Redis(port=1, socket_connect_timeout=1)
    breaker = CircuitBreaker(gone, "x", failures=1, pause_seconds=1, trial_seconds=1)
    breaker.failed()
    breaker.worked()
    assert breaker.allows()
