"""More requests than database connections wait in line instead of locking the API up (NFR-02)."""

import asyncio
import time

import httpx
import pytest
from fastapi import Depends, FastAPI
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.core import database
from app.core.errors import install_exception_handlers


@pytest.fixture
def tiny_pool(db_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> FastAPI:
    engine = create_engine(db_engine.url, pool_size=2, max_overflow=0, pool_timeout=3)
    monkeypatch.setattr(database, "get_sessionmaker", lambda: sessionmaker(bind=engine))
    monkeypatch.setattr(database, "REQUEST_SLOTS", 2)
    app = FastAPI()

    def signed_in(db: Session = Depends(database.get_db)) -> None:
        db.execute(text("SELECT 1"))  # takes the connection before the handler gets a thread

    @app.get("/", dependencies=[Depends(signed_in)])
    def read(db: Session = Depends(database.get_db)) -> int:
        return int(db.execute(text("SELECT 1 FROM pg_sleep(0.01)")).scalar_one())

    @app.get("/broken", dependencies=[Depends(signed_in)])
    def broken() -> None:
        raise RuntimeError("the slot must come back")

    return app


def test_a_crowd_is_served_through_two_connections(tiny_pool: FastAPI) -> None:
    async def crowd() -> list[int]:
        transport = httpx.ASGITransport(app=tiny_pool, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:
            paths = ["/broken" if i % 10 == 0 else "/" for i in range(150)]
            answers = await asyncio.gather(*(client.get(p, timeout=60) for p in paths))
        return [a.status_code for a in answers]

    started = time.perf_counter()
    codes = asyncio.run(crowd())

    assert codes.count(200) == 135 and codes.count(500) == 15
    assert time.perf_counter() - started < 15


def test_a_request_that_waits_too_long_is_told_to_come_back(
    tiny_pool: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(database, "SLOT_WAIT_SECONDS", 0.05)
    install_exception_handlers(tiny_pool)

    async def full_house() -> httpx.Response:
        transport = httpx.ASGITransport(app=tiny_pool)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:
            async with database.request_slot(), database.request_slot():
                busy = await client.get("/")
            assert (await client.get("/")).status_code == 200  # both turns came back
        return busy

    busy = asyncio.run(full_house())

    assert busy.status_code == 503
    assert busy.headers["Retry-After"] == "5"
    assert busy.json()["error"]["code"] == "server_busy"


def test_open_live_connections_leave_every_turn_free(
    db_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sixteen open tabs once held all sixteen turns, and the API answered nobody."""
    monkeypatch.setattr(database, "get_sessionmaker", lambda: sessionmaker(bind=db_engine))
    monkeypatch.setattr(database, "SLOT_WAIT_SECONDS", 0.05)

    async def many_tabs() -> None:
        tabs = [database.get_socket_db() for _ in range(database.REQUEST_SLOTS + 1)]
        for tab in tabs:
            await anext(tab)
        async with database.request_slot():
            pass
        for tab in tabs:
            await tab.aclose()

    asyncio.run(many_tabs())
