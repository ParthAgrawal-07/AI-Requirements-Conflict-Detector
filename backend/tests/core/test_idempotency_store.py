"""Claims in a real Redis (ADR-59): one of many at the same moment wins, and they end."""

import os
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor

import pytest
import redis

from app.core.idempotency import KEEP_SECONDS, RUNNING_SECONDS, RedisClaimStore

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


def test_one_of_many_claims_wins_and_every_claim_ends(client: redis.Redis) -> None:
    store, name = RedisClaimStore(client), f"idempotency:test:{uuid.uuid4().hex}"
    with ThreadPoolExecutor(8) as pool:
        held = list(pool.map(lambda n: store.claim(name, str(n)), range(8)))

    assert held.count(None) == 1  # the winner; all others see what it wrote
    assert {h for h in held if h is not None} == {str(held.index(None))}
    assert 0 < client.ttl(name) <= RUNNING_SECONDS

    store.keep(name, "answer")
    assert store.claim(name, "again") == "answer"
    assert RUNNING_SECONDS < client.ttl(name) <= KEEP_SECONDS

    store.release(name)
    assert store.claim(name, "free") is None
    store.release(name)
